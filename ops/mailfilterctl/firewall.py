"""Firewall (Security > Firewall): nftables for IPv4 and IPv6, plus automatic bans with fail2ban.

The desired state is /etc/mailfilter/firewall.json. The ports themselves are
found on the server, so nothing has to be entered twice:

* mail: 25 (inbound) and 587/465 (relay);
* extra relay listeners and the Mailtrap IMAP port, from what mailfilter-config
  wrote to /etc/mailfilter/nftables/relay_ports.nft (names from gateway.json);
* the web interface, from the web access settings in mailfilter.env, plus the
  setup wizard on 8080 while /etc/mailfilter/setup-wizard-pending exists;
* SSH, from ``sshd -T``;
* other modules (such as SNMP) register a drop-in in /etc/mailfilter/firewall.d/
  with ``mailfilterctl firewall register KEY --port 161/udp --label SNMP``.

Each service is open to everyone, only to the management networks, only to
its own list of addresses, or closed. ``reload`` renders /etc/nftables.conf
again (other components call it after a port change). ``apply`` is what the
web interface uses: it refuses a change that would lock out the admin's own
address, keeps a copy of the old rules and rolls back by itself after a few
minutes unless the change is confirmed.

Drop-in contract (/etc/mailfilter/firewall.d/<key>.json, written by root):
  {"key": "snmp", "label": "SNMP", "ports": ["161/udp"], "enabled": true,
   "default": "management"}
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
import re
import subprocess
from pathlib import Path

from . import paths
from .util import CtlError, have, iso, now, parse_iso, read_json, run, write_json

MODES = ("open", "management", "custom", "closed")
AUTO = "auto"
ROLLBACK_SECONDS = 180
ROLLBACK_UNIT = "mailfilter-firewall-rollback"
MAX_NETS = 200
MAX_CUSTOM = 100
IMAP_PORT = 993
WIZARD_PORT = 8080
# The Proxmox template's wizard starts with the known login admin / Mailfilter, so
# there it is only reachable from private networks (same list as install/lib/web.sh).
WIZARD_PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"]
_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
_PORT = re.compile(r"^(\d{1,5})(?:-(\d{1,5}))?(?:/(tcp|udp))?$")

JAILS = {
    # key: (fail2ban jail, filter)
    "web": ("mailfilter-web", "mailfilter-web"),
    "smtp_auth": ("mailfilter-smtp-auth", "mailfilter-smtp-auth"),
    "ssh": ("mailfilter-ssh", "mailfilter-sshd"),
}
JAIL_DEFAULT = {"enabled": True, "maxretry": 5, "findtime": 600, "bantime": 3600}

DEFAULT = {
    "version": 1,
    "management": [],
    "services": {},
    "custom": [],
    "blocked": [],
    "ping": True,
    "log_drops": True,
    "autoban": {
        "enabled": True,
        "increment": True,
        "maxtime": 604800,
        "ignore": [],
        "jails": {k: dict(JAIL_DEFAULT) for k in JAILS},
    },
}


# ---------------------------------------------------------------------------
# paths


def config_path() -> Path:
    return paths.etc() / "firewall.json"


def dropin_dir() -> Path:
    return paths.etc() / "firewall.d"


def nft_conf() -> Path:
    return Path(os.environ.get("MF_NFT_CONF", "/etc/nftables.conf"))


def f2b_dir() -> Path:
    return Path(os.environ.get("MF_FAIL2BAN_DIR", "/etc/fail2ban"))


def _state() -> Path:
    return paths.state() / "firewall"


def _managed_files() -> list[Path]:
    d = f2b_dir()
    return [nft_conf(), config_path(), d / "jail.d" / "mailfilter.local",
            *(d / "filter.d" / f"{f}.conf" for _, f in JAILS.values())]


# ---------------------------------------------------------------------------
# validation helpers


def _net(value) -> str:
    s = str(value).strip()
    try:
        if "/" in s:
            return str(ipaddress.ip_network(s, strict=False))
        return str(ipaddress.ip_address(s))
    except ValueError:
        raise CtlError(f"Not a valid IP address or network: {s}") from None


def _nets(values, what="addresses") -> list[str]:
    if isinstance(values, str):
        values = values.replace(",", " ").split()
    out = []
    for v in values or []:
        n = _net(v)
        if n not in out:
            out.append(n)
    if len(out) > MAX_NETS:
        raise CtlError(f"At most {MAX_NETS} {what}")
    return out


def _port(spec, default_proto="tcp") -> str:
    m = _PORT.match(str(spec).strip().lower())
    if not m:
        raise CtlError(f"Not a valid port: {spec} (use 8443, 8443/tcp, 161/udp or 5000-5010/tcp)")
    lo, hi, proto = int(m.group(1)), int(m.group(2) or m.group(1)), m.group(3) or default_proto
    if not (1 <= lo <= 65535 and 1 <= hi <= 65535 and lo <= hi):
        raise CtlError(f"Not a valid port: {spec}")
    return f"{lo}/{proto}" if lo == hi else f"{lo}-{hi}/{proto}"


def _text(value, limit=80) -> str:
    s = re.sub(r"[\x00-\x1f\"\\]", "", str(value or "")).strip()
    return s[:limit]


def _seconds(value, lo, hi, what) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise CtlError(f"{what} must be a number") from None
    if not lo <= n <= hi:
        raise CtlError(f"{what} must be between {lo} and {hi}")
    return n


def _mode(value, allow_auto: bool) -> str:
    if value == AUTO and allow_auto:
        return AUTO
    if value not in MODES:
        raise CtlError(f"Unknown mode: {value}")
    return value


def validate(data: dict) -> dict:
    """A complete, clean configuration from what the web interface sent."""
    if not isinstance(data, dict):
        raise CtlError("The firewall settings must be a JSON object")
    cfg = json.loads(json.dumps(DEFAULT))
    cfg["management"] = _nets(data.get("management"), "management networks")
    for key, s in (data.get("services") or {}).items():
        if not isinstance(key, str) or not _KEY.match(key) or not isinstance(s, dict):
            raise CtlError(f"Unknown service: {key}")
        mode = _mode(s.get("mode", AUTO), allow_auto=True)
        sources = _nets(s.get("sources"))
        if mode == "custom" and not sources:
            raise CtlError(f"Give at least one address for {key}, or choose another option")
        cfg["services"][key] = {"mode": mode, "sources": sources}
    custom = data.get("custom") or []
    if len(custom) > MAX_CUSTOM:
        raise CtlError(f"At most {MAX_CUSTOM} own rules")
    seen = set()
    for i, r in enumerate(custom):
        if not isinstance(r, dict):
            raise CtlError("Own rules must be objects")
        rid = str(r.get("id") or f"r{i + 1}")
        if not re.match(r"^[A-Za-z0-9_-]{1,40}$", rid) or rid in seen:
            rid = f"r{i + 1}"
        seen.add(rid)
        ports = [_port(p) for p in (r.get("ports") or [])]
        if not ports:
            raise CtlError(f"Own rule {_text(r.get('label')) or rid}: give at least one port")
        if len(ports) > 20:
            raise CtlError("At most 20 ports per rule")
        mode = _mode(r.get("mode", "open"), allow_auto=False)
        sources = _nets(r.get("sources"))
        if mode == "custom" and not sources:
            raise CtlError(f"Own rule {_text(r.get('label')) or rid}: give at least one address")
        cfg["custom"].append({"id": rid, "label": _text(r.get("label")) or rid, "ports": ports, "mode": mode,
                              "sources": sources, "enabled": bool(r.get("enabled", True))})
    blocked = []
    for b in data.get("blocked") or []:
        b = b if isinstance(b, dict) else {"net": b}
        n = _net(b.get("net"))
        if any(x["net"] == n for x in blocked):
            continue
        blocked.append({"net": n, "comment": _text(b.get("comment")), "added": _text(b.get("added"), 25) or iso(now())})
    if len(blocked) > 1000:
        raise CtlError("At most 1000 blocked addresses")
    cfg["blocked"] = blocked
    cfg["ping"] = bool(data.get("ping", True))
    cfg["log_drops"] = bool(data.get("log_drops", True))
    ab = data.get("autoban") or {}
    cfg["autoban"]["enabled"] = bool(ab.get("enabled", True))
    cfg["autoban"]["increment"] = bool(ab.get("increment", True))
    cfg["autoban"]["maxtime"] = _seconds(ab.get("maxtime", 604800), 3600, 31536000, "Longest ban")
    cfg["autoban"]["ignore"] = _nets(ab.get("ignore"))
    for k in JAILS:
        j = (ab.get("jails") or {}).get(k) or {}
        cfg["autoban"]["jails"][k] = {
            "enabled": bool(j.get("enabled", True)),
            "maxretry": _seconds(j.get("maxretry", 5), 1, 100, "Attempts"),
            "findtime": _seconds(j.get("findtime", 600), 60, 86400, "Time window"),
            "bantime": _seconds(j.get("bantime", 3600), 60, 31536000, "Ban time"),
        }
    return cfg


def load() -> dict:
    data = read_json(config_path(), None)
    if not isinstance(data, dict):
        return json.loads(json.dumps(DEFAULT))
    try:
        return validate(data)
    except CtlError:
        return json.loads(json.dumps(DEFAULT))


# ---------------------------------------------------------------------------
# what is on this server


def _env() -> dict:
    out = {}
    try:
        text = (paths.etc() / "mailfilter.env").read_text()
    except OSError:
        return out
    for line in text.splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _wizard_private() -> bool:
    """The setup wizard only for private networks: the Proxmox template (known first login
    admin / Mailfilter). Only the ISO (flavor=iso and wizard=open in /etc/mailfilter/appliance)
    opens it to everyone, because it starts with a random one-time password like a bare
    install (install/lib/web.sh wizard_private). An unreadable file counts as private."""
    try:
        text = (paths.etc() / "appliance").read_text()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    values = {k.strip(): v.strip() for k, v in (line.split("=", 1) for line in text.splitlines() if "=" in line)}
    return not (values.get("flavor") == "iso" and values.get("wizard") == "open")


def _ssh_ports() -> list[int] | None:
    """Ports sshd listens on, or None without an SSH server."""
    if os.environ.get("MF_SSH_PORTS") is not None:
        v = os.environ["MF_SSH_PORTS"].split()
        return [int(p) for p in v] or None
    if not (have("sshd") or os.path.exists("/usr/sbin/sshd")):
        return None
    try:
        p = subprocess.run(["/usr/sbin/sshd", "-T"], capture_output=True, text=True, timeout=10)
        ports = sorted({int(line.split()[1]) for line in p.stdout.splitlines() if line.startswith("port ")})
        return ports or [22]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return [22]


def _relay_ports() -> list[int]:
    try:
        text = (paths.etc() / "nftables" / "relay_ports.nft").read_text()
    except OSError:
        return []
    m = re.search(r"add element inet mailfilter relay_ports \{([^}]*)\}", text)
    return sorted({int(p) for p in re.findall(r"\d+", m.group(1))}) if m else []


def _gateway() -> dict:
    data = read_json(paths.etc() / "gateway.json", {})
    return data if isinstance(data, dict) else {}


def _dropins() -> list[dict]:
    out = []
    d = dropin_dir()
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.json")):
        try:
            data = json.loads(f.read_text())
            key = str(data.get("key") or f.stem)
            if not _KEY.match(key) or key in BUILTIN_KEYS:
                continue
            ports = [_port(p, "udp" if "udp" in str(p) else "tcp") for p in data.get("ports") or []]
            if not ports or not data.get("enabled", True):
                continue
            default = data.get("default", "management")
            out.append({"key": key, "label": _text(data.get("label")) or key, "ports": ports,
                        "default": default if default in MODES else "management"})
        except (OSError, ValueError, CtlError, AttributeError):
            continue
    return out


BUILTIN_KEYS = {"smtp", "submission", "web", "setup_wizard", "ssh", "mailtrap_imap"}


def context() -> dict:
    """Everything render() needs to know about the server, so render() itself is pure."""
    e = _env()
    mode = e.get("MF_WEB_MODE") or "public"
    port = int(e.get("MF_WEB_PORT") or {"proxy": 8080, "http": 80}.get(mode, 443))
    gw = _gateway()
    names = {int(p.get("port", 0)): _text(p.get("description")) for p in gw.get("relay_ports") or []
             if isinstance(p, dict)}
    gw_nets = [n.get("cidr") for n in gw.get("relay_networks") or [] if isinstance(n, dict) and n.get("enabled", True)]
    return {
        "web_mode": mode,
        "web_port": port,
        "web_from": _safe_nets(e.get("MF_WEB_FROM", "")),
        "trusted_proxies": _safe_nets(e.get("MF_TRUSTED_PROXIES", "")),
        "wizard": (paths.etc() / "setup-wizard-pending").exists(),
        "appliance": _wizard_private(),
        "ssh_ports": _ssh_ports(),
        "relay_ports": _relay_ports(),
        "relay_names": names,
        "relay_networks": _safe_nets(" ".join(str(n) for n in gw_nets if n)),
        "dropins": _dropins(),
    }


def _safe_nets(text: str) -> list[str]:
    out = []
    for n in text.replace(",", " ").split():
        try:
            out.append(_net(n))
        except CtlError:
            pass
    return out


# ---------------------------------------------------------------------------
# services


def services(cfg: dict, ctx: dict) -> list[dict]:
    """The services with their ports and who may reach them (auto mode resolved)."""
    out = []

    def add(key, kind, label, ports, default, *, locked=None, note=None, auto_sources=None, recommended=None):
        s = cfg["services"].get(key) or {}
        mode = s.get("mode", AUTO)
        allow_auto = auto_sources is not None
        if mode == AUTO and not allow_auto:
            mode = default
        if locked:
            mode = AUTO
        sources = list(s.get("sources") or [])
        if mode == AUTO:
            eff_mode, eff_sources = auto_sources
        elif mode == "custom":
            eff_mode, eff_sources = "custom", sources
        elif mode == "management":
            eff_mode, eff_sources = "management", list(cfg["management"])
        else:
            eff_mode, eff_sources = mode, []
        out.append({
            "key": key, "kind": kind, "label": label, "ports": ports, "mode": mode, "sources": sources,
            "default": "auto" if allow_auto else default, "auto": allow_auto, "locked": locked,
            "note": note, "recommended": recommended or default,
            "effective": {"mode": eff_mode, "sources": eff_sources},
        })

    add("smtp", "mail", "Inbound mail (SMTP)", ["25/tcp"], "open")
    add("submission", "mail", "Mail relay (submission)", ["587/tcp", "465/tcp"], "open")
    for p in ctx["relay_ports"]:
        if p == IMAP_PORT:
            add("mailtrap_imap", "mail", "Mailtrap IMAP", [f"{p}/tcp"], "open")
        else:
            add(f"relay-{p}", "relay", ctx["relay_names"].get(p) or f"Extra relay port {p}", [f"{p}/tcp"], "open")

    mode, port = ctx["web_mode"], ctx["web_port"]
    web_ports = {"public": ["80/tcp", "443/tcp"], "internal": ["80/tcp", f"{port}/tcp"]}.get(mode, [f"{port}/tcp"])
    wizard = ctx.get("wizard") and not (mode in ("http", "proxy") and port == WIZARD_PORT)
    if wizard and not ctx.get("appliance"):
        web_ports.append(f"{WIZARD_PORT}/tcp")
    if mode == "proxy":
        auto = ("custom", ctx["trusted_proxies"]) if ctx["trusted_proxies"] else ("open", [])
        add("web", "web", "Web interface", web_ports, "open", locked="proxy", auto_sources=auto)
    elif mode in ("internal", "http") and ctx["web_from"]:
        add("web", "web", "Web interface", web_ports, "open", auto_sources=("custom", ctx["web_from"]))
    else:
        add("web", "web", "Web interface", web_ports, "open", auto_sources=("open", []),
            note="public" if mode == "public" else None)

    if wizard and ctx.get("appliance"):
        add("setup_wizard", "web", "Setup wizard", [f"{WIZARD_PORT}/tcp"], "custom", locked="wizard",
            auto_sources=("custom", list(WIZARD_PRIVATE_NETS)))

    if ctx["ssh_ports"]:
        auto = ("management", list(cfg["management"])) if cfg["management"] else ("open", [])
        add("ssh", "admin", "SSH", [f"{p}/tcp" for p in ctx["ssh_ports"]], "management", auto_sources=auto,
            recommended="management")
    for d in ctx["dropins"]:
        add(d["key"], "module", d["label"], d["ports"], d["default"], recommended="management")
    return out


def _allows(svc: dict, ip: str, management: list[str]) -> bool:
    eff = svc["effective"]
    if eff["mode"] == "open":
        return True
    if eff["mode"] == "closed":
        return False
    addr = ipaddress.ip_address(ip)
    nets = management if eff["mode"] == "management" else eff["sources"]
    for n in nets:
        try:
            if addr in ipaddress.ip_network(n, strict=False):
                return True
        except ValueError:
            continue
    return False


def lockout_problems(cfg: dict, ctx: dict, client_ip: str | None) -> list[str]:
    """Why this configuration would shut out the admin who is saving it."""
    if not client_ip:
        return []
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return []
    if addr.is_loopback:
        return []
    problems = []
    for b in cfg["blocked"]:
        if addr in ipaddress.ip_network(b["net"], strict=False):
            problems.append(f"Your address {client_ip} is on the block list ({b['net']}).")
    web = next((s for s in services(cfg, ctx) if s["key"] == "web"), None)
    # Behind a reverse proxy the firewall sees the proxy, not the admin; that part is locked.
    if web and ctx["web_mode"] != "proxy" and not _allows(web, client_ip, cfg["management"]):
        problems.append(f"Your address {client_ip} would no longer reach the web interface.")
    return problems


# ---------------------------------------------------------------------------
# nftables


def _split(nets: list[str]) -> tuple[list[str], list[str]]:
    v4 = [n for n in nets if ":" not in n]
    v6 = [n for n in nets if ":" in n]
    return v4, v6


def _port_rules(ports: list[str]) -> list[tuple[str, str]]:
    """[(proto, "a, b-c")] grouped per protocol."""
    per: dict[str, list[str]] = {}
    for p in ports:
        num, proto = p.split("/")
        per.setdefault(proto, []).append(num)
    return [(proto, ", ".join(nums)) for proto, nums in sorted(per.items())]


def _accept(ports, mode, sources, comment) -> list[str]:
    lines = []
    c = _text(comment, 60)
    for proto, nums in _port_rules(ports):
        match = f"{proto} dport {{ {nums} }}"
        if mode == "open":
            lines.append(f'{match} accept comment "{c}"')
        elif mode == "management":
            lines.append(f'ip saddr @mgmt_v4 {match} accept comment "{c}"')
            lines.append(f'ip6 saddr @mgmt_v6 {match} accept comment "{c}"')
        elif mode == "custom":
            v4, v6 = _split(sources)
            if v4:
                lines.append(f'ip saddr {{ {", ".join(v4)} }} {match} accept comment "{c}"')
            if v6:
                lines.append(f'ip6 saddr {{ {", ".join(v6)} }} {match} accept comment "{c}"')
    return lines


def _elements(nets: list[str]) -> str:
    return f"elements = {{ {', '.join(nets)} }}" if nets else ""


def render(cfg: dict, ctx: dict) -> str:
    mv4, mv6 = _split(cfg["management"])
    bv4, bv6 = _split([b["net"] for b in cfg["blocked"]])
    rules = []
    for s in services(cfg, ctx):
        eff = s["effective"]
        rules += _accept(s["ports"], eff["mode"], eff["sources"], s["label"])
    for r in cfg["custom"]:
        if r["enabled"]:
            rules += _accept(r["ports"], r["mode"], r["sources"], f"Own rule: {r['label']}")
    ping = ("meta l4proto icmp icmp type { echo-request, destination-unreachable, time-exceeded, parameter-problem } "
            "limit rate 20/second accept") if cfg["ping"] else \
        "meta l4proto icmp icmp type { destination-unreachable, time-exceeded, parameter-problem } accept"
    icmp6 = [] if cfg["ping"] else ["icmpv6 type echo-request drop"]
    body = "\n".join(f"    {r}" for r in rules)
    log = '    limit rate 5/minute log prefix "mailfilter-drop: " level info\n' if cfg["log_drops"] else ""
    return f"""#!/usr/sbin/nft -f
# Managed by Mailfilter (Security > Firewall); written by mailfilterctl firewall.
# Changes here are overwritten: use the web interface or /etc/mailfilter/firewall.json.
# Only our own table is replaced, so tables of others (fail2ban, CrowdSec) survive a reload.
table inet mailfilter
delete table inet mailfilter

table inet mailfilter {{
  set mgmt_v4 {{ type ipv4_addr; flags interval; {_elements(mv4)} }}
  set mgmt_v6 {{ type ipv6_addr; flags interval; {_elements(mv6)} }}
  set blocked_v4 {{ type ipv4_addr; flags interval; auto-merge; {_elements(bv4)} }}
  set blocked_v6 {{ type ipv6_addr; flags interval; auto-merge; {_elements(bv6)} }}
  # Kept for mailfilter-config (relay_ports.nft); the ports get their own rules below.
  set relay_ports {{ type inet_service; }}

  chain input {{
    type filter hook input priority filter; policy drop;

    iif "lo" accept
    ip saddr @blocked_v4 drop
    ip6 saddr @blocked_v6 drop
    ct state established,related accept
    ct state invalid drop

    # ICMP and ICMPv6 (IPv6 does not work without neighbour discovery)
    {ping}
{"".join(f"    {x}{chr(10)}" for x in icmp6)}    meta l4proto ipv6-icmp accept

{body}

{log}  }}

  chain forward {{
    type filter hook forward priority filter; policy drop;
  }}

  chain output {{
    type filter hook output priority filter; policy accept;
  }}
}}

include "{paths.etc()}/nftables/relay_ports.nft"
"""


# ---------------------------------------------------------------------------
# fail2ban


def render_fail2ban(cfg: dict, ctx: dict) -> dict[Path, str]:
    d = f2b_dir()
    ab = cfg["autoban"]
    ignore = ["127.0.0.1/8", "::1", *cfg["management"], *ab["ignore"], *ctx["relay_networks"]]
    ignore = list(dict.fromkeys(ignore))
    head = "# Managed by Mailfilter (Security > Firewall). Changes here are overwritten.\n"
    jail = [head, "\n# Debian's own SSH jail: Mailfilter has its own (mailfilter-ssh).\n[sshd]\nenabled = false\n"]
    for key, (name, flt) in JAILS.items():
        j = ab["jails"][key]
        on = ab["enabled"] and j["enabled"] and (key != "ssh" or bool(ctx["ssh_ports"]))
        jail.append(
            f"\n[{name}]\n"
            f"enabled = {'true' if on else 'false'}\n"
            f"filter = {flt}\n"
            "backend = systemd\n"
            "banaction = nftables[type=allports]\n"
            f"maxretry = {j['maxretry']}\n"
            f"findtime = {j['findtime']}\n"
            f"bantime = {j['bantime']}\n"
            f"bantime.increment = {'true' if ab['increment'] else 'false'}\n"
            f"bantime.maxtime = {ab['maxtime']}\n"
            f"ignoreip = {' '.join(ignore)}\n"
        )
    return {
        d / "jail.d" / "mailfilter.local": "".join(jail),
        d / "filter.d" / "mailfilter-web.conf": head + (
            "# Failed logins of the web interface (logged by mailfilter-web).\n"
            "[INCLUDES]\nbefore = common.conf\n\n"
            "[Definition]\n_daemon = \\S+\n"
            "failregex = ^%(__prefix_line)smailfilter-auth: (?:login|2fa) failed from <HOST>\\s*$\n"
            "ignoreregex =\n\n[Init]\njournalmatch = _SYSTEMD_UNIT=mailfilter-web.service\n"),
        d / "filter.d" / "mailfilter-smtp-auth.conf": head + (
            "# Wrong SMTP AUTH passwords (Postfix with Dovecot SASL), also on the extra relay ports.\n"
            "[INCLUDES]\nbefore = common.conf\n\n"
            "[Definition]\n_daemon = \\S+\n"
            "failregex = ^%(__prefix_line)swarning: [-._\\w]+\\[<HOST>\\]: SASL [-\\w]+ authentication failed\n"
            "ignoreregex =\n\n[Init]\njournalmatch = _SYSTEMD_UNIT=postfix@-.service + _SYSTEMD_UNIT=postfix.service\n"),
        d / "filter.d" / "mailfilter-sshd.conf": head + (
            "# fail2ban's sshd filter, reading Debian's ssh.service from the journal.\n"
            "[INCLUDES]\nbefore = sshd.conf\n\n"
            "# Debian 13 (OpenSSH 10) logs the logins as sshd-session.\n"
            "[DEFAULT]\n_daemon = sshd(?:-session)?\n\n"
            "[Init]\njournalmatch = _SYSTEMD_UNIT=ssh.service + _SYSTEMD_UNIT=sshd.service + _COMM=sshd + _COMM=sshd-session\n"),
    }


# ---------------------------------------------------------------------------
# applying


def _cmd(*args, check=True, log=None, timeout=60):
    """Run a system command (tests replace this)."""
    if os.environ.get("MF_FIREWALL_DRYRUN") == "1":
        return subprocess.CompletedProcess(args, 0, "", "")
    return run(args, check=check, log=log, timeout=timeout)


def _write(path: Path, text: str, mode=0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.new")
    tmp.write_text(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _f2b_installed() -> bool:
    return os.environ.get("MF_FIREWALL_DRYRUN") == "1" or have("fail2ban-client")


def _f2b_running() -> bool:
    if os.environ.get("MF_FIREWALL_DRYRUN") == "1":
        return False
    return subprocess.run(["fail2ban-client", "ping"], capture_output=True).returncode == 0 if have("fail2ban-client") else False


def _write_all(cfg: dict, ctx: dict, log=None) -> None:
    text = render(cfg, ctx)
    tmp = nft_conf().with_name(".nftables.conf.check")
    _write(tmp, text, 0o755)
    try:
        _cmd("nft", "-c", "-f", str(tmp), log=log)
    finally:
        tmp.unlink(missing_ok=True)
    _write(nft_conf(), text, 0o755)
    write_json(config_path(), cfg)
    os.chmod(config_path(), 0o644)
    if _f2b_installed() and f2b_dir().is_dir():
        for p, t in render_fail2ban(cfg, ctx).items():
            _write(p, t)


def _load_live(log=None) -> list[str]:
    """Load the files into the kernel and fail2ban; returns warnings."""
    warnings = []
    _cmd("nft", "-f", str(nft_conf()), log=log)
    if have("fail2ban-client") and f2b_dir().is_dir() and os.environ.get("MF_FIREWALL_DRYRUN") != "1":
        t = _cmd("fail2ban-client", "-t", check=False, log=log)
        if t.returncode != 0:
            raise CtlError("fail2ban does not accept the new settings: "
                           + ((t.stderr or t.stdout or "").strip().splitlines() or ["?"])[-1])
        if _f2b_running():
            _cmd("fail2ban-client", "reload", log=log, timeout=120)
        else:
            r = _cmd("systemctl", "restart", "fail2ban", check=False, log=log)
            if r.returncode != 0:
                warnings.append("fail2ban did not start; automatic bans are not active")
    elif not have("fail2ban-client") and os.environ.get("MF_FIREWALL_DRYRUN") != "1":
        warnings.append("fail2ban is not installed; run the installer again to get automatic bans")
    return warnings


def _snapshot() -> None:
    d = _state() / "previous"
    d.mkdir(parents=True, exist_ok=True)
    index = {}
    for i, p in enumerate(_managed_files()):
        name = f"{i}.saved"
        if p.exists():
            (d / name).write_bytes(p.read_bytes())
            index[str(p)] = name
        else:
            (d / name).unlink(missing_ok=True)
            index[str(p)] = None
    write_json(d / "index.json", index)


def _restore_snapshot(log=None) -> bool:
    d = _state() / "previous"
    index = read_json(d / "index.json", None)
    if not index:
        return False
    for path, name in index.items():
        p = Path(path)
        if name is None:
            p.unlink(missing_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f".{p.name}.restore")
            tmp.write_bytes((d / name).read_bytes())
            os.chmod(tmp, 0o755 if p == nft_conf() else 0o644)
            os.replace(tmp, p)
    if log:
        log("Restored the previous firewall files")
    return True


def _clear_pending() -> None:
    (_state() / "pending.json").unlink(missing_ok=True)
    d = _state() / "previous"
    if d.is_dir():
        for f in d.iterdir():
            f.unlink(missing_ok=True)


def pending() -> dict | None:
    p = read_json(_state() / "pending.json", None)
    if not p:
        return None
    try:
        if parse_iso(p["deadline"]) < now() - dt.timedelta(minutes=10):
            return None  # the timer should have fired long ago; do not show a stale banner
    except (KeyError, ValueError):
        return None
    return p


def _schedule_rollback(seconds: int, log=None) -> None:
    if os.environ.get("MF_JOBS_INLINE") == "1" or not have("systemd-run"):
        return
    _cmd("systemctl", "stop", f"{ROLLBACK_UNIT}.timer", check=False)
    _cmd("systemctl", "reset-failed", f"{ROLLBACK_UNIT}.service", check=False)
    _cmd("systemd-run", f"--unit={ROLLBACK_UNIT}", f"--on-active={seconds}", "--collect", "--quiet",
         "--description=Mailfilter firewall: undo an unconfirmed change",
         *paths.ctl_command(), "firewall", "rollback", "--timer", log=log)


def _keep(client_ip: str | None, log=None) -> None:
    """Make sure the admin's own address is not banned by fail2ban."""
    if not client_ip or not have("fail2ban-client") or os.environ.get("MF_FIREWALL_DRYRUN") == "1":
        return
    _cmd("fail2ban-client", "unban", client_ip, check=False, log=log)


def apply(params: dict, log=print, step=None) -> dict:
    """Job: write and load a new configuration, with an automatic rollback."""
    cfg = validate(params["config"])
    ctx = context()
    problems = lockout_problems(cfg, ctx, params.get("client_ip"))
    if problems and not params.get("accept_lockout"):
        raise CtlError(" ".join(problems))
    if step:
        step("Checking the new firewall rules", "firewall_check")
    if not pending():
        _snapshot()  # keep the last confirmed state, not an unconfirmed one in between
    try:
        _write_all(cfg, ctx, log=log)
        if step:
            step("Loading the firewall rules", "firewall_load")
        warnings = _load_live(log=log)
    except CtlError:
        _restore_snapshot(log=log)
        try:
            _load_live(log=log)
        except CtlError:
            pass
        _clear_pending()
        raise
    _keep(params.get("client_ip"), log=log)
    seconds = int(params.get("rollback_seconds") or ROLLBACK_SECONDS)
    deadline = now() + dt.timedelta(seconds=seconds)
    write_json(_state() / "pending.json", {"deadline": iso(deadline), "client_ip": params.get("client_ip")})
    _schedule_rollback(seconds, log=log)
    return {"message": f"Firewall updated; confirm before {iso(deadline)} or it is undone",
            "deadline": iso(deadline), "warnings": warnings}


def confirm() -> dict:
    if not pending():
        return {"message": "Nothing to confirm"}
    _cmd("systemctl", "stop", f"{ROLLBACK_UNIT}.timer", check=False)
    _clear_pending()
    return {"message": "Firewall change kept"}


def rollback(log=print, step=None) -> dict:
    if not (_state() / "pending.json").exists():
        return {"message": "Nothing to undo"}
    if step:
        step("Restoring the previous firewall rules", "firewall_rollback")
    if not _restore_snapshot(log=log):
        _clear_pending()
        raise CtlError("No previous firewall rules were saved")
    warnings = _load_live(log=log)
    _cmd("systemctl", "stop", f"{ROLLBACK_UNIT}.timer", check=False)
    _clear_pending()
    return {"message": "Previous firewall rules restored", "warnings": warnings}


def reload(seed_management: list[str] | None = None, keep_ip: str | None = None, log=None) -> dict:
    """Render again from firewall.json and what is on the server (after a port change).

    On a first install the management networks come from the installer's --ssh-from;
    the address of the SSH session running the installer is added, so it is never shut out."""
    cfg = load()
    if not config_path().exists() and seed_management:
        cfg["management"] = _nets(seed_management, "management networks")
        if keep_ip:
            try:
                addr = ipaddress.ip_address(keep_ip)
                if not any(addr in ipaddress.ip_network(n, strict=False) for n in cfg["management"]):
                    cfg["management"].append(str(addr))
            except ValueError:
                pass
    ctx = context()
    _write_all(cfg, ctx, log=log)
    warnings = _load_live(log=log)
    return {"message": "Firewall reloaded", "warnings": warnings,
            "open": [p for s in services(cfg, ctx) if s["effective"]["mode"] != "closed" for p in s["ports"]]}


def reset(log=None) -> dict:
    """Rescue from the console: web interface and SSH open to everyone again."""
    cfg = load()
    for key in ("web", "ssh"):
        cfg["services"][key] = {"mode": "open", "sources": []}
    cfg["blocked"] = []
    _clear_pending()
    ctx = context()
    _write_all(cfg, ctx, log=log)
    warnings = _load_live(log=log)
    return {"message": "Web interface and SSH are open to everyone again; the block list is empty", "warnings": warnings}


def register(key: str, ports: list[str], label: str = "", default: str = "management") -> dict:
    if not _KEY.match(key or "") or key in BUILTIN_KEYS:
        raise CtlError(f"Not a valid service name: {key}")
    norm = [_port(p, "udp" if "udp" in p else "tcp") for p in ports]
    if not norm:
        raise CtlError("Give at least one --port")
    if default not in MODES:
        raise CtlError(f"Unknown default: {default}")
    d = dropin_dir()
    d.mkdir(parents=True, exist_ok=True)
    write_json(d / f"{key}.json", {"key": key, "label": _text(label) or key, "ports": norm, "enabled": True,
                                   "default": default})
    os.chmod(d / f"{key}.json", 0o644)
    return reload()


def unregister(key: str) -> dict:
    if not _KEY.match(key or ""):
        raise CtlError(f"Not a valid service name: {key}")
    (dropin_dir() / f"{key}.json").unlink(missing_ok=True)
    return reload()


# ---------------------------------------------------------------------------
# status and bans


def _active(unit: str) -> bool | None:
    if os.environ.get("MF_FIREWALL_DRYRUN") == "1" or not have("systemctl"):
        return None
    return subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0


def show() -> dict:
    cfg = load()
    ctx = context()
    return {
        "config": cfg,
        "services": services(cfg, ctx),
        "web_mode": ctx["web_mode"],
        "relay_networks": ctx["relay_networks"],
        "pending": pending(),
        "configured": config_path().exists(),
        "status": {
            "nftables": _active("nftables"),
            "fail2ban": _active("fail2ban") if have("fail2ban-client") else False,
            "fail2ban_installed": have("fail2ban-client"),
            "crowdsec": _active("crowdsec") if have("cscli") else False,
        },
    }


_BANLINE = re.compile(r"^(\S+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s*\+\s*(-?\d+)\s*=\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")


def _local_iso(s: str) -> str:
    try:
        return iso(dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").astimezone(dt.timezone.utc))
    except ValueError:
        return s


def parse_banlist(jail_key: str, text: str) -> list[dict]:
    out = []
    for line in text.replace("[", "\n").replace("]", "\n").replace("', '", "\n").splitlines():
        line = line.strip().strip("'\",")
        m = _BANLINE.match(line)
        if m:
            try:
                ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            secs = int(m.group(3))
            out.append({"ip": m.group(1), "source": "fail2ban", "reason": jail_key, "banned_at": _local_iso(m.group(2)),
                        "expires": None if secs < 0 else _local_iso(m.group(4))})
        elif line:
            try:
                ipaddress.ip_address(line)
                out.append({"ip": line, "source": "fail2ban", "reason": jail_key, "banned_at": None, "expires": None})
            except ValueError:
                continue
    return out


def _crowdsec_bans() -> list[dict]:
    try:
        p = subprocess.run(["cscli", "decisions", "list", "-o", "json"], capture_output=True, text=True, timeout=30)
        alerts = json.loads(p.stdout or "null") or []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    out = []
    for a in alerts if isinstance(alerts, list) else []:
        for d in a.get("decisions") or []:
            if str(d.get("scope", "")).lower() != "ip" or d.get("type") != "ban":
                continue
            out.append({"ip": d.get("value"), "source": "crowdsec", "reason": d.get("scenario") or a.get("scenario") or "",
                        "banned_at": a.get("created_at"), "expires": None, "duration": d.get("duration")})
            if len(out) >= 500:
                return out
    return out


def bans() -> dict:
    out = []
    if have("fail2ban-client") and _f2b_running():
        for key, (name, _) in JAILS.items():
            p = subprocess.run(["fail2ban-client", "get", name, "banip", "--with-time"], capture_output=True, text=True,
                               timeout=30)
            if p.returncode == 0:
                out += parse_banlist(key, p.stdout)
    if have("cscli"):
        out += _crowdsec_bans()
    return {"bans": out, "fail2ban": have("fail2ban-client"), "crowdsec": have("cscli")}


def unban(ip: str) -> dict:
    try:
        addr = str(ipaddress.ip_address(ip.strip()))
    except ValueError:
        raise CtlError(f"Not a valid IP address: {ip}") from None
    done = []
    if have("fail2ban-client"):
        if subprocess.run(["fail2ban-client", "unban", addr], capture_output=True, timeout=30).returncode == 0:
            done.append("fail2ban")
    if have("cscli"):
        if subprocess.run(["cscli", "decisions", "delete", "--ip", addr], capture_output=True, timeout=30).returncode == 0:
            done.append("crowdsec")
    return {"message": f"{addr} is no longer banned", "ip": addr, "unbanned_in": done}

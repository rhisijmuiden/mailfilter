"""SNMP monitoring (System > SNMP): writes snmpd's configuration and starts or
stops snmpd. SNMPv2c and SNMPv3 only; SNMPv1 is never answered.

``snmp set --stdin`` checks the new settings (with the secrets) and parks them
in the root-only state folder, then a background job applies them: the web
interface runs with a read-only /etc, so the job (started by systemd) writes
/etc/snmp/snmpd.conf and keeps the settings in /etc/mailfilter/snmp.json for
the installer (``snmp reapply``).

The port is opened through the firewall module (``firewall register snmp``)
when that exists; snmpd itself also only answers the allowed sources.
"""
from __future__ import annotations

import ipaddress
import os
import re
import subprocess
from pathlib import Path

from . import paths
from .util import CtlError, read_json, run, write_json

BASE_OID = ".1.3.6.1.4.1.8072.9999.9999.25"
AUTH = ("SHA", "SHA-224", "SHA-256", "SHA-384", "SHA-512")
PRIV = ("AES", "AES-192", "AES-256")
LEVELS = ("authPriv", "authNoPriv")
RESERVED_PORTS = {22, 25, 53, 80, 443, 465, 587, 993, 6060, 8180, 18000, 11332, 11333, 11334}
STANDARD_VIEWS = (
    (".1.3.6.1.2.1.1", "system"),
    (".1.3.6.1.2.1.2", "interfaces"),
    (".1.3.6.1.2.1.4", "ip"),
    (".1.3.6.1.2.1.25", "host resources (CPU, memory, storage)"),
    (".1.3.6.1.2.1.31", "interface counters (64-bit)"),
    (".1.3.6.1.4.1.2021", "UCD: load, memory, disks, disk I/O"),
)
COMMUNITY = re.compile(r"^[A-Za-z0-9._~!@%^*+=:,/-]{8,64}$")
USERNAME = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
PASSPHRASE = re.compile(r"^[\x21\x23-\x26\x28-\x5b\x5d-\x7e]{8,128}$")  # printable, no space, quote or backslash
TEXT = re.compile(r"^[^\x00-\x1f\"\\]{0,128}$")
WEAK = {"public", "private", "community", "password", "snmp", "monitor"}


def conf_path() -> Path:
    return Path(os.environ.get("MF_SNMPD_CONF", "/etc/snmp/snmpd.conf"))


def persist_path() -> Path:
    return Path(os.environ.get("MF_SNMPD_PERSIST", "/var/lib/snmp/snmpd.conf"))


def saved_path() -> Path:
    return paths.etc() / "snmp.json"


def pending_path() -> Path:
    return paths.state() / "snmp-pending.json"


def agent_command() -> str:
    return f"/usr/bin/python3 -I {paths.source() / 'backend' / 'bin' / 'mf-snmp-agent'}"


# --------------------------------------------------------------------------- validation

def _nets(items, what: str) -> list[str]:
    out = []
    for n in items or []:
        n = str(n).strip()
        if not n:
            continue
        try:
            out.append(str(ipaddress.ip_network(n, strict=False)))
        except ValueError:
            raise CtlError(f"{what}: not a valid IP address or network: {n}") from None
    if len(out) > 50:
        raise CtlError(f"{what}: at most 50 networks")
    return out


def validate(params: dict) -> dict:
    """Checks every field and returns a clean copy. Raises CtlError with a readable message."""
    if not isinstance(params, dict):
        raise CtlError("Settings must be a JSON object")
    enabled = bool(params.get("enabled"))
    try:
        port = int(params.get("port") or 161)
    except (TypeError, ValueError):
        raise CtlError("Not a valid port") from None
    if not 1 <= port <= 65535 or port in RESERVED_PORTS:
        raise CtlError(f"Port {port} cannot be used for SNMP")
    listen = []
    for a in params.get("listen") or []:
        a = str(a).strip()
        if not a:
            continue
        try:
            listen.append(str(ipaddress.ip_address(a)))
        except ValueError:
            raise CtlError(f"Listen address: not a valid IP address: {a}") from None
    for k in ("location", "contact"):
        if not TEXT.match(str(params.get(k) or "")):
            raise CtlError(f"{k.capitalize()}: at most 128 characters, no quotes or backslashes")
    sources = _nets(params.get("sources"), "Allowed sources")

    communities, seen = [], set()
    for c in params.get("communities") or []:
        name = str(c.get("community") or "")
        label = str(c.get("label") or "")[:64]
        if not COMMUNITY.match(name):
            raise CtlError("A community must be 8 to 64 characters: letters, digits and . _ ~ ! @ % ^ * + = : , / -")
        if name.lower() in WEAK:
            raise CtlError(f"The community '{name}' is too easy to guess")
        if name in seen:
            raise CtlError("Each community can only be used once")
        seen.add(name)
        own = _nets(c.get("sources"), f"Allowed sources of {label or 'a community'}")
        if not (own or sources):
            raise CtlError(f"Give the addresses that may use {label or 'the community'} (allowed sources)")
        communities.append({"label": TEXT.match(label) and label or "", "community": name, "sources": own})
    if len(communities) > 20:
        raise CtlError("At most 20 communities")

    users, seen = [], set()
    for u in params.get("users") or []:
        name = str(u.get("username") or "")
        if not USERNAME.match(name):
            raise CtlError("A user name has 1 to 32 letters, digits, dots, dashes or underscores")
        if name in seen:
            raise CtlError(f"User {name} is listed twice")
        seen.add(name)
        level = u.get("level") or "authPriv"
        auth = u.get("auth_protocol") or "SHA-256"
        priv = u.get("priv_protocol") or "AES"
        if level not in LEVELS:
            raise CtlError(f"Unknown security level for {name}: {level}")
        if auth not in AUTH:
            raise CtlError(f"Unknown authentication protocol for {name}: {auth}")
        if priv not in PRIV:
            raise CtlError(f"Unknown privacy protocol for {name}: {priv}")
        ap, pp = str(u.get("auth_pass") or ""), str(u.get("priv_pass") or "")
        if not PASSPHRASE.match(ap):
            raise CtlError(f"Authentication passphrase of {name}: 8 to 128 characters, no spaces, quotes or backslashes")
        if level == "authPriv" and not PASSPHRASE.match(pp):
            raise CtlError(f"Privacy passphrase of {name}: 8 to 128 characters, no spaces, quotes or backslashes")
        users.append({"username": name, "level": level, "auth_protocol": auth, "priv_protocol": priv,
                      "auth_pass": ap, "priv_pass": pp if level == "authPriv" else ""})
    if len(users) > 20:
        raise CtlError("At most 20 users")
    if enabled and not communities and not users:
        raise CtlError("Add a community (SNMPv2c) or a user (SNMPv3) before switching SNMP on")
    return {"enabled": enabled, "port": port, "listen": listen, "location": str(params.get("location") or ""),
            "contact": str(params.get("contact") or ""), "standard_mibs": bool(params.get("standard_mibs", True)),
            "sources": sources, "communities": communities, "users": users}


# --------------------------------------------------------------------------- snmpd.conf

def render(cfg: dict) -> str:
    port = cfg["port"]
    if cfg["listen"]:
        addrs = [f"udp6:[{a}]:{port}" if ":" in a else f"udp:{a}:{port}" for a in cfg["listen"]]
    else:
        addrs = [f"udp:0.0.0.0:{port}", f"udp6:[::]:{port}"]
    out = [
        "# Managed by Mailfilter (System > SNMP). Changes made here are overwritten.",
        "# SNMPv2c and SNMPv3 only: every access line below names v2c or usm, so SNMPv1 gets no answer.",
        f"agentaddress {','.join(addrs)}",
    ]
    if cfg["location"]:
        out.append(f"sysLocation {cfg['location']}")
    if cfg["contact"]:
        out.append(f"sysContact {cfg['contact']}")
    out += ["sysServices 76", f"sysObjectID {BASE_OID}", "", "# What may be read"]
    out.append(f"view mfview included {BASE_OID}")
    if cfg["standard_mibs"]:
        for oid, what in STANDARD_VIEWS:
            out += [f"# {what}", f"view mfview included {oid}"]
    out.append("")
    for i, c in enumerate(cfg["communities"], 1):
        out.append(f"# SNMPv2c community {i}{': ' + c['label'] if c['label'] else ''}")
        for n in c["sources"] or cfg["sources"]:
            word = "com2sec6" if ":" in n else "com2sec"
            out.append(f"{word} mfcom{i} {n} {c['community']}")
        out += [f"group mfgcom{i} v2c mfcom{i}", f'access mfgcom{i} "" v2c noauth exact mfview none none', ""]
    for i, u in enumerate(cfg["users"], 1):
        out.append(f"# SNMPv3 user {u['username']}")
        line = f'createUser {u["username"]} {u["auth_protocol"]} "{u["auth_pass"]}"'
        if u["level"] == "authPriv":
            line += f' {u["priv_protocol"]} "{u["priv_pass"]}"'
        level = "priv" if u["level"] == "authPriv" else "auth"
        out += [line, f"group mfgusr{i} usm {u['username']}",
                f'access mfgusr{i} "" usm {level} exact mfview none none', ""]
    out += [
        "# Mailfilter numbers (MAILFILTER-MIB), from the statistics snapshot of every minute",
        f"pass_persist {BASE_OID} {agent_command()}",
        "",
        "# Standard disk and load tables (UCD-SNMP-MIB)",
        "includeAllDisks 10%",
        "load 12 10 8",
        "dontLogTCPWrappersConnects yes",
        "",
    ]
    return "\n".join(out)


def public(cfg: dict) -> dict:
    """Settings without secrets."""
    return {**cfg, "communities": [{"label": c["label"], "sources": c["sources"]} for c in cfg.get("communities", [])],
            "users": [{k: u[k] for k in ("username", "level", "auth_protocol", "priv_protocol")} for u in cfg.get("users", [])]}


# --------------------------------------------------------------------------- status and apply

def _systemctl(*args: str, check: bool = False, log=None) -> subprocess.CompletedProcess:
    if os.environ.get("MF_SNMP_SYSTEMCTL"):
        return run([*os.environ["MF_SNMP_SYSTEMCTL"].split(), *args], check=check, log=log)
    return run(["systemctl", *args], check=check, log=log, timeout=60)


def installed() -> bool:
    return bool(os.environ.get("MF_SNMP_SYSTEMCTL")) or Path("/usr/sbin/snmpd").exists()


def status() -> dict:
    cfg = read_json(saved_path(), None)
    out = {"installed": installed(), "configured": cfg is not None, "active": False, "enabled": False,
           "listening": [], "settings": public(cfg) if cfg else None}
    if not out["installed"]:
        return out
    out["active"] = _systemctl("is-active", "-q", "snmpd").returncode == 0
    out["enabled"] = _systemctl("is-enabled", "-q", "snmpd").returncode == 0
    port = (cfg or {}).get("port", 161)
    try:
        p = run(["ss", "-Hlun", f"sport = :{port}"], check=False, timeout=10)
        out["listening"] = sorted({line.split()[3] for line in p.stdout.splitlines() if len(line.split()) > 3})
    except CtlError:
        pass
    return out


def stage(params: dict) -> dict:
    """Checks the settings and parks them (with secrets) for the apply job."""
    cfg = validate(params)
    write_json(pending_path(), cfg)
    os.chmod(pending_path(), 0o600)
    return cfg


def _forget_users(log) -> None:
    """snmpd stores SNMPv3 users (with keys from the old passphrases) in its own
    file; remove them so a changed passphrase or a removed user really applies."""
    p = persist_path()
    try:
        lines = p.read_text().splitlines(keepends=True)
    except OSError:
        return
    keep = [ln for ln in lines if not ln.startswith("usmUser ")]
    if len(keep) != len(lines):
        p.write_text("".join(keep))
        log(f"Removed {len(lines) - len(keep)} stored SNMPv3 user(s) from {p}")


def _firewall(cfg: dict, log) -> str:
    """Opens or closes the port in the firewall module. Older versions without
    that module simply skip this (their firewall has no SNMP rule)."""
    if os.environ.get("MF_SNMP_NO_FIREWALL"):
        return "skipped"
    cmd = paths.ctl_command() + ["firewall"]
    cmd += (["register", "snmp", "--port", f"{cfg['port']}/udp", "--label", "SNMP"] if cfg["enabled"]
            else ["unregister", "snmp"])
    try:
        p = run(cmd, check=False, log=log, timeout=120)
    except CtlError as e:
        log(f"Firewall not updated: {e}")
        return "failed"
    if p.returncode != 0:
        log("Firewall module not available or it refused; the SNMP port was not added to the firewall")
        return "unavailable"
    return "ok"


def apply_config(cfg: dict, log=print, step=None) -> dict:
    if not installed():
        raise CtlError("snmpd is not installed; run the installer again (install.sh --reconfigure)")
    if step:
        step("Writing the SNMP configuration", "snmp_config")
    conf = conf_path()
    conf.parent.mkdir(parents=True, exist_ok=True)
    if cfg["enabled"]:
        _systemctl("stop", "snmpd", log=log)
        _forget_users(log)
        tmp = conf.with_name(f".{conf.name}.tmp")
        tmp.write_text(render(cfg))
        os.chmod(tmp, 0o600)
        os.replace(tmp, conf)
        if step:
            step("Starting snmpd", "snmp_start")
        _systemctl("enable", "snmpd", log=log)
        p = _systemctl("restart", "snmpd", log=log)
        if p.returncode != 0:
            raise CtlError("snmpd did not start; see journalctl -u snmpd")
    else:
        if step:
            step("Stopping snmpd", "snmp_stop")
        _systemctl("disable", "--now", "snmpd", log=log)
    write_json(saved_path(), cfg)
    os.chmod(saved_path(), 0o600)
    fw = _firewall(cfg, log)
    state = "on" if cfg["enabled"] else "off"
    return {"message": f"SNMP is {state}", "firewall": fw, **status()}


def apply(log=print, step=None) -> dict:
    """The background job: apply what ``stage`` parked."""
    cfg = read_json(pending_path(), None)
    if cfg is None:
        raise CtlError("No SNMP settings waiting to be applied")
    try:
        return apply_config(validate(cfg), log=log, step=step)
    finally:
        pending_path().unlink(missing_ok=True)


def reapply(log=print) -> dict:
    """Installer: write the configuration again from the saved settings (after an
    update, or to make sure a fresh snmpd stays off until it is configured)."""
    cfg = read_json(saved_path(), None)
    if cfg is None:
        cfg = validate({"enabled": False})
    return apply_config(validate(cfg), log=log)

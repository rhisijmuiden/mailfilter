"""mailfilterctl firewall: services, rendering, lockout guard, rollback, drop-ins."""
import json
import shutil
import subprocess

import pytest

from mailfilterctl import cli, firewall
from mailfilterctl.util import CtlError


@pytest.fixture
def fw(env, tmp_path, monkeypatch):
    etc = env / "etc/mailfilter"
    (etc / "nftables").mkdir()
    (etc / "nftables/relay_ports.nft").write_text(
        "flush set inet mailfilter relay_ports\nadd element inet mailfilter relay_ports { 2525, 993 }\n")
    (etc / "mailfilter.env").write_text("MF_HOSTNAME=mf.example.nl\nMF_WEB_MODE=public\n")
    (etc / "gateway.json").write_text(json.dumps({
        "relay_ports": [{"port": 2525, "description": "Web servers"}],
        "relay_networks": [{"cidr": "192.0.2.10/32", "enabled": True}, {"cidr": "192.0.2.99/32", "enabled": False}],
    }))
    monkeypatch.setenv("MF_NFT_CONF", str(tmp_path / "nftables.conf"))
    monkeypatch.setenv("MF_FAIL2BAN_DIR", str(tmp_path / "fail2ban"))
    (tmp_path / "fail2ban").mkdir()
    monkeypatch.setenv("MF_SSH_PORTS", "22")
    monkeypatch.setenv("MF_FIREWALL_DRYRUN", "1")
    return etc


def keys(cfg=None):
    cfg = cfg or firewall.load()
    return {s["key"]: s for s in firewall.services(cfg, firewall.context())}


def test_services_found_on_the_server(fw):
    s = keys()
    assert s["smtp"]["ports"] == ["25/tcp"] and s["submission"]["ports"] == ["587/tcp", "465/tcp"]
    assert s["relay-2525"]["label"] == "Web servers" and s["relay-2525"]["kind"] == "relay"
    assert s["mailtrap_imap"]["ports"] == ["993/tcp"]
    assert s["web"]["ports"] == ["80/tcp", "443/tcp"] and s["web"]["effective"]["mode"] == "open"
    assert s["ssh"]["effective"]["mode"] == "open"  # no management networks yet
    ctx = firewall.context()
    assert ctx["relay_networks"] == ["192.0.2.10/32"]


def test_web_follows_web_access(fw):
    (fw / "mailfilter.env").write_text("MF_WEB_MODE=internal\nMF_WEB_PORT=8443\nMF_WEB_FROM=10.0.0.0/8\n")
    w = keys()["web"]
    assert w["ports"] == ["80/tcp", "8443/tcp"] and w["effective"] == {"mode": "custom", "sources": ["10.0.0.0/8"]}
    (fw / "mailfilter.env").write_text("MF_WEB_MODE=proxy\nMF_WEB_PORT=8080\nMF_TRUSTED_PROXIES=10.0.0.5\n")
    cfg = firewall.validate({"services": {"web": {"mode": "open"}}})
    w = keys(cfg)["web"]
    assert w["locked"] == "proxy" and w["effective"] == {"mode": "custom", "sources": ["10.0.0.5"]}
    # The setup wizard's own port while it is open, unless the web interface already is on 8080
    (fw / "setup-wizard-pending").touch()
    assert keys()["web"]["ports"] == ["8080/tcp"]
    (fw / "mailfilter.env").write_text("MF_WEB_MODE=internal\nMF_WEB_PORT=8443\n")
    assert keys()["web"]["ports"] == ["80/tcp", "8443/tcp", "8080/tcp"]
    # Proxmox template (known first login): the wizard is a locked rule for private networks only
    (fw / "appliance").write_text("branch=test\n")
    k = keys(firewall.validate({"services": {"setup_wizard": {"mode": "open"}}}))
    assert k["web"]["ports"] == ["80/tcp", "8443/tcp"]
    assert k["setup_wizard"]["ports"] == ["8080/tcp"] and k["setup_wizard"]["locked"] == "wizard"
    assert k["setup_wizard"]["effective"] == {"mode": "custom", "sources": firewall.WIZARD_PRIVATE_NETS}
    nft = firewall.render(firewall.validate({}), firewall.context())
    assert "8080" in nft and "10.0.0.0/8" in nft and "fc00::/7" in nft
    # Installer ISO (random one-time password): the wizard is open like on a bare install
    (fw / "appliance").write_text("flavor=iso\nwizard=open\nbranch=test\n")
    k = keys()
    assert k["web"]["ports"] == ["80/tcp", "8443/tcp", "8080/tcp"] and "setup_wizard" not in k
    # wizard=open without flavor=iso (a template) stays private
    (fw / "appliance").write_text("wizard=open\nbranch=test\n")
    assert "setup_wizard" in keys()
    (fw / "appliance").write_text("flavor=iso\r\nwizard=open \r\n")
    assert "setup_wizard" not in keys()
    (fw / "setup-wizard-pending").unlink()
    assert "setup_wizard" not in keys()


def test_validate():
    cfg = firewall.validate({
        "management": "198.51.100.7, 2001:db8::/48",
        "services": {"ssh": {"mode": "management"}, "relay-2525": {"mode": "custom", "sources": ["192.0.2.0/255.255.255.0"]}},
        "custom": [{"label": "Node exporter", "ports": ["9100", "161/UDP", "5000-5010/tcp"], "mode": "open"}],
        "blocked": ["203.0.113.7", {"net": "203.0.113.7"}, {"net": "2001:db8:bad::/48", "comment": "spam\x00"}],
    })
    assert cfg["management"] == ["198.51.100.7", "2001:db8::/48"]
    assert cfg["services"]["relay-2525"]["sources"] == ["192.0.2.0/24"]
    assert cfg["custom"][0]["ports"] == ["9100/tcp", "161/udp", "5000-5010/tcp"]
    assert [b["net"] for b in cfg["blocked"]] == ["203.0.113.7", "2001:db8:bad::/48"] and cfg["blocked"][1]["comment"] == "spam"
    for bad in ({"management": ["nope"]}, {"services": {"Bad Key": {}}}, {"services": {"ssh": {"mode": "custom"}}},
                {"services": {"ssh": {"mode": "wide-open"}}}, {"custom": [{"ports": ["70000"]}]}, {"custom": [{"ports": []}]},
                {"custom": [{"ports": ["80"], "label": 'x" accept'}], "blocked": ["1.2.3"]},
                {"autoban": {"jails": {"ssh": {"maxretry": 0}}}}):
        with pytest.raises(CtlError):
            firewall.validate(bad)
    # quotes cannot reach the nft comment
    assert firewall.validate({"custom": [{"ports": ["80"], "label": 'x" accept'}]})["custom"][0]["label"] == "x accept"


def test_render(fw):
    cfg = firewall.validate({
        "management": ["198.51.100.0/24", "2001:db8:1::/48"],
        "services": {"ssh": {"mode": "management"}, "relay-2525": {"mode": "custom", "sources": ["192.0.2.10", "2001:db8::10"]},
                     "mailtrap_imap": {"mode": "closed"}},
        "custom": [{"label": "Agent", "ports": ["9100/tcp", "161/udp"], "mode": "management"},
                   {"label": "Off", "ports": ["7000"], "enabled": False}],
        "blocked": ["203.0.113.7"], "ping": False,
    })
    text = firewall.render(cfg, firewall.context())
    assert 'tcp dport { 25 } accept comment "Inbound mail (SMTP)"' in text
    assert 'ip saddr { 192.0.2.10 } tcp dport { 2525 } accept' in text
    assert 'ip6 saddr { 2001:db8::10 } tcp dport { 2525 } accept' in text
    assert "993" not in text.split("chain input")[1].split("chain forward")[0]
    assert 'ip saddr @mgmt_v4 tcp dport { 22 } accept comment "SSH"' in text
    assert 'ip6 saddr @mgmt_v6 udp dport { 161 } accept comment "Own rule: Agent"' in text
    assert "7000" not in text
    assert "elements = { 203.0.113.7 }" in text and "icmpv6 type echo-request drop" in text
    assert text.index("@blocked_v4 drop") < text.index("ct state established")


@pytest.mark.skipif(shutil.which("nft") is None, reason="nft not installed")
def test_render_passes_nft_check(fw, tmp_path):
    cfg = firewall.validate({"management": ["198.51.100.0/24"], "services": {"ssh": {"mode": "management"}},
                             "custom": [{"label": "A", "ports": ["161/udp", "5000-5010"], "mode": "custom", "sources": ["2001:db8::1"]}],
                             "blocked": ["203.0.113.0/24", "2001:db8:bad::/48"]})
    p = tmp_path / "check.nft"
    p.write_text(firewall.render(cfg, firewall.context()))
    r = subprocess.run(["nft", "-c", "-f", str(p)], capture_output=True, text=True)
    if "Operation not permitted" in r.stderr:
        pytest.skip("nft -c needs CAP_NET_ADMIN here")
    assert r.returncode == 0, r.stderr


def test_lockout_guard(fw):
    (fw / "mailfilter.env").write_text("MF_WEB_MODE=internal\nMF_WEB_PORT=8443\n")
    ctx = firewall.context()
    cfg = firewall.validate({"services": {"web": {"mode": "custom", "sources": ["10.0.0.0/8"]}}})
    assert firewall.lockout_problems(cfg, ctx, "10.1.2.3") == []
    assert firewall.lockout_problems(cfg, ctx, "8.8.8.8")
    assert firewall.lockout_problems(cfg, ctx, "127.0.0.1") == []
    cfg = firewall.validate({"management": ["8.8.8.0/24"], "services": {"web": {"mode": "management"}}})
    assert firewall.lockout_problems(cfg, ctx, "8.8.8.8") == []
    cfg = firewall.validate({"blocked": ["8.8.8.0/24"]})
    assert "block list" in firewall.lockout_problems(cfg, ctx, "8.8.8.8")[0]


def test_apply_refuses_lockout_then_rolls_back(fw, capsys):
    (fw / "mailfilter.env").write_text("MF_WEB_MODE=internal\nMF_WEB_PORT=8443\n")
    firewall.reload()
    before = firewall.nft_conf().read_text()
    closed = {"services": {"web": {"mode": "closed"}}}
    payload = json.dumps({"config": closed, "client_ip": "192.0.2.50"})
    import io
    import sys
    sys.stdin = io.StringIO(payload)
    try:
        assert cli.main(["--json", "firewall", "apply", "--stdin"]) == 1
        assert "would no longer reach" in capsys.readouterr().out
        sys.stdin = io.StringIO(json.dumps({"config": {"custom": [{"label": "x", "ports": ["9100"]}]}, "client_ip": "192.0.2.50"}))
        assert cli.main(["--json", "firewall", "apply", "--stdin"]) == 0
    finally:
        sys.stdin = sys.__stdin__
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "done", out
    assert "9100" in firewall.nft_conf().read_text()
    assert firewall.pending() is not None
    assert firewall.show()["pending"]["deadline"]
    firewall.rollback(log=lambda *_: None)
    assert firewall.nft_conf().read_text() == before and firewall.pending() is None
    assert "9100" not in json.dumps(firewall.load())


def test_confirm_keeps_the_change(fw):
    firewall.apply({"config": {"ping": False}, "client_ip": "192.0.2.50"}, log=lambda *_: None)
    assert firewall.confirm()["message"] == "Firewall change kept"
    assert firewall.pending() is None and firewall.load()["ping"] is False
    assert firewall.rollback(log=lambda *_: None)["message"] == "Nothing to undo"


def test_second_change_rolls_back_to_last_confirmed(fw):
    firewall.reload()
    first = firewall.nft_conf().read_text()
    firewall.apply({"config": {"ping": False}}, log=lambda *_: None)
    firewall.apply({"config": {"ping": False, "log_drops": False}}, log=lambda *_: None)
    firewall.rollback(log=lambda *_: None)
    assert firewall.nft_conf().read_text() == first


def test_reload_seeds_management_once(fw):
    out = firewall.reload(seed_management=["198.51.100.7"], keep_ip="203.0.113.9")
    assert firewall.load()["management"] == ["198.51.100.7", "203.0.113.9"]
    assert "22/tcp" in out["open"]
    assert keys()["ssh"]["effective"]["mode"] == "management"
    firewall.reload(seed_management=["10.9.9.9"])
    assert firewall.load()["management"] == ["198.51.100.7", "203.0.113.9"]


def test_register_module(fw):
    firewall.register("snmp", ["161/udp"], "SNMP")
    s = keys()["snmp"]
    assert s["ports"] == ["161/udp"] and s["kind"] == "module" and s["effective"]["mode"] == "management"
    text = firewall.nft_conf().read_text()
    assert 'ip saddr @mgmt_v4 udp dport { 161 } accept comment "SNMP"' in text
    firewall.unregister("snmp")
    assert "snmp" not in keys() and "161" not in firewall.nft_conf().read_text()
    for bad in ("web", "Bad", "../x"):
        with pytest.raises(CtlError):
            firewall.register(bad, ["161/udp"])


def test_fail2ban_config(fw, tmp_path):
    cfg = firewall.validate({"management": ["198.51.100.0/24"], "autoban": {"ignore": ["203.0.113.1"],
                             "jails": {"smtp_auth": {"enabled": False, "maxretry": 3}}}})
    files = firewall.render_fail2ban(cfg, firewall.context())
    jail = files[tmp_path / "fail2ban/jail.d/mailfilter.local"]
    assert "[sshd]\nenabled = false" in jail
    assert "[mailfilter-web]\nenabled = true" in jail and "[mailfilter-smtp-auth]\nenabled = false" in jail
    assert "ignoreip = 127.0.0.1/8 ::1 198.51.100.0/24 203.0.113.1 192.0.2.10/32" in jail
    assert "banaction = nftables[type=allports]" in jail
    assert "mailfilter-auth: (?:login|2fa) failed from <HOST>" in files[tmp_path / "fail2ban/filter.d/mailfilter-web.conf"]
    off = firewall.validate({"autoban": {"enabled": False}})
    assert "enabled = true" not in firewall.render_fail2ban(off, firewall.context())[tmp_path / "fail2ban/jail.d/mailfilter.local"]


def test_parse_banlist():
    text = ("['203.0.113.5 \\t2026-11-28 12:00:00 + 3600 = 2026-11-28 13:00:00', "
            "'2001:db8::5 \\t2026-11-28 12:00:00 + -1 = 9999-12-31 23:59:59']")
    rows = firewall.parse_banlist("ssh", text.replace("\\t", "\t"))
    assert [r["ip"] for r in rows] == ["203.0.113.5", "2001:db8::5"]
    assert rows[0]["expires"] and rows[1]["expires"] is None and rows[0]["reason"] == "ssh"
    assert firewall.parse_banlist("web", "198.51.100.1\n198.51.100.2\nnot-an-ip")[1]["ip"] == "198.51.100.2"


def test_reset_opens_web_and_ssh(fw):
    firewall.reload()
    firewall.apply({"config": {"management": ["198.51.100.0/24"], "services": {"ssh": {"mode": "management"}},
                               "blocked": ["203.0.113.7"]}}, log=lambda *_: None)
    firewall.reset()
    cfg = firewall.load()
    assert cfg["services"]["ssh"]["mode"] == "open" and cfg["blocked"] == [] and firewall.pending() is None

"""SNMP: validation, the snmpd.conf we write (v2c and v3 only), and the apply job."""
import json

import pytest

from mailfilterctl import cli, snmp
from mailfilterctl.util import CtlError

GOOD = {
    "enabled": True, "port": 161, "listen": [], "location": "Rack 4", "contact": "noc@example.org",
    "sources": ["192.0.2.0/24", "2001:db8::/32"],
    "communities": [{"label": "Zabbix", "community": "Zabb1x-Secret-1"},
                    {"label": "PRTG", "community": "Prtg-Secret-22", "sources": ["198.51.100.7"]}],
    "users": [{"username": "monitor", "level": "authPriv", "auth_protocol": "SHA-512", "priv_protocol": "AES-256",
               "auth_pass": "auth-pass-1", "priv_pass": "priv-pass-1"},
              {"username": "ro", "level": "authNoPriv", "auth_protocol": "SHA-256", "auth_pass": "auth-pass-2",
               "priv_pass": "ignored-pass"}],
}


@pytest.fixture
def snmpenv(env, tmp_path, monkeypatch):
    calls = tmp_path / "systemctl.log"
    fake = tmp_path / "systemctl"
    fake.write_text(f"#!/bin/sh\necho \"$@\" >> {calls}\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("MF_SNMP_SYSTEMCTL", str(fake))
    monkeypatch.setenv("MF_SNMPD_CONF", str(tmp_path / "snmp/snmpd.conf"))
    persist = tmp_path / "persist.conf"
    persist.write_text("usmUser 1 3 0x80 0x6d 0x6d 0x00 0x00 0x01 0x02\noldEngineID 0x80001f88\n")
    monkeypatch.setenv("MF_SNMPD_PERSIST", str(persist))
    monkeypatch.setenv("MF_SNMP_NO_FIREWALL", "1")
    return {"calls": calls, "persist": persist, "conf": tmp_path / "snmp/snmpd.conf"}


def test_render_has_no_snmpv1_and_restricts_sources():
    conf = snmp.render(snmp.validate(GOOD))
    assert "agentaddress udp:0.0.0.0:161,udp6:[::]:161" in conf
    assert "com2sec mfcom1 192.0.2.0/24 Zabb1x-Secret-1" in conf
    assert "com2sec6 mfcom1 2001:db8::/32 Zabb1x-Secret-1" in conf
    # Own sources replace the global ones
    assert "com2sec mfcom2 198.51.100.7/32 Prtg-Secret-22" in conf and "mfcom2 192.0.2.0/24" not in conf
    assert 'createUser monitor SHA-512 "auth-pass-1" AES-256 "priv-pass-1"' in conf
    assert 'createUser ro SHA-256 "auth-pass-2"\n' in conf
    assert 'access mfgusr1 "" usm priv exact mfview none none' in conf
    assert 'access mfgusr2 "" usm auth exact mfview none none' in conf
    for line in conf.splitlines():
        if line.startswith(("access", "group")):
            assert " v1 " not in line and " any " not in line
        assert not line.startswith(("rocommunity", "rwcommunity", "rwuser"))
    assert "pass_persist .1.3.6.1.4.1.8072.9999.9999.25 /usr/bin/python3 -I" in conf


def test_listen_addresses_and_standard_mibs():
    conf = snmp.render(snmp.validate({**GOOD, "listen": ["10.0.0.5", "2001:db8::5"], "port": 1161, "standard_mibs": False}))
    assert "agentaddress udp:10.0.0.5:1161,udp6:[2001:db8::5]:1161" in conf
    assert ".1.3.6.1.2.1.25" not in conf


@pytest.mark.parametrize("change,msg", [
    ({"port": 25}, "Port 25"),
    ({"listen": ["nope"]}, "Listen address"),
    ({"sources": ["300.1.1.1"]}, "Allowed sources"),
    ({"communities": [{"community": "public"}]}, "8 to 64"),
    ({"communities": [{"community": "community"}]}, "too easy"),
    ({"communities": [{"community": "with space here"}]}, "8 to 64"),
    ({"communities": [{"community": "Zabb1x-Secret-1"}], "sources": []}, "allowed sources"),
    ({"users": [{"username": "x", "auth_protocol": "MD5", "auth_pass": "12345678", "priv_pass": "12345678"}]}, "authentication protocol"),
    ({"users": [{"username": "x", "priv_protocol": "DES", "auth_pass": "12345678", "priv_pass": "12345678"}]}, "privacy protocol"),
    ({"users": [{"username": "x", "auth_pass": "short", "priv_pass": "12345678"}]}, "Authentication passphrase"),
    ({"users": [{"username": "x", "auth_pass": 'has"quote1', "priv_pass": "12345678"}]}, "Authentication passphrase"),
    ({"users": [{"username": "x y", "auth_pass": "12345678", "priv_pass": "12345678"}]}, "user name"),
    ({"location": 'evil"\nrwcommunity x'}, "Location"),
    ({"communities": [], "users": []}, "before switching SNMP on"),
])
def test_validation(change, msg):
    with pytest.raises(CtlError, match=msg):
        snmp.validate({**GOOD, **change})


def test_off_needs_nothing():
    assert snmp.validate({"enabled": False})["enabled"] is False


def test_set_applies_via_job_and_hides_secrets(snmpenv, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(GOOD)))
    assert cli.main(["--json", "snmp", "set", "--stdin"]) == 0
    job = json.loads(capsys.readouterr().out)
    assert job["state"] == "done", job
    assert "Zabb1x" not in json.dumps(job)  # no secrets in the job's parameters or result
    conf = snmpenv["conf"].read_text()
    assert "Zabb1x-Secret-1" in conf and (snmpenv["conf"].stat().st_mode & 0o777) == 0o600
    # Stored SNMPv3 users are forgotten so changed passphrases apply; the engine id stays
    assert snmpenv["persist"].read_text() == "oldEngineID 0x80001f88\n"
    calls = snmpenv["calls"].read_text()
    assert "stop snmpd" in calls and "enable snmpd" in calls and "restart snmpd" in calls
    assert not snmp.pending_path().exists()
    saved = snmp.saved_path()
    assert (saved.stat().st_mode & 0o777) == 0o600 and json.loads(saved.read_text())["port"] == 161

    assert cli.main(["--json", "snmp", "status"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["configured"] and st["settings"]["communities"][0] == {"label": "Zabbix", "sources": []}
    assert "Zabb1x" not in json.dumps(st) and "auth-pass" not in json.dumps(st)


def test_switch_off_and_reapply(snmpenv, capsys):
    snmp.apply_config(snmp.validate(GOOD), log=lambda *_: None)
    snmp.apply_config(snmp.validate({"enabled": False}), log=lambda *_: None)
    assert "disable --now snmpd" in snmpenv["calls"].read_text()
    assert cli.main(["--json", "snmp", "reapply"]) == 0
    assert json.loads(capsys.readouterr().out)["message"] == "SNMP is off"


def test_bad_settings_never_reach_the_job(snmpenv, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps({**GOOD, "port": 22})))
    assert cli.main(["--json", "snmp", "set", "--stdin"]) != 0
    assert "Port 22" in capsys.readouterr().out
    assert not snmp.pending_path().exists()


def test_firewall_registration(snmpenv, monkeypatch, tmp_path):
    monkeypatch.delenv("MF_SNMP_NO_FIREWALL")
    log = tmp_path / "ctl.log"
    fake = tmp_path / "ctl"
    fake.write_text(f"#!/bin/sh\necho \"$@\" >> {log}\n[ \"$2\" = unregister ] && exit 2\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("MF_CTL", str(fake))
    r = snmp.apply_config(snmp.validate({**GOOD, "port": 1161}), log=lambda *_: None)
    assert r["firewall"] == "ok"
    assert "firewall register snmp --port 1161/udp --label SNMP" in log.read_text()
    # An older version without the firewall module: SNMP still switches off fine
    assert snmp.apply_config(snmp.validate({"enabled": False}), log=lambda *_: None)["firewall"] == "unavailable"

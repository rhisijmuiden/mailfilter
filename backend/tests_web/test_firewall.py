"""Security > Firewall through the API, with the real mailfilterctl against a fake server."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    etc = tmp_path / "root/etc/mailfilter"
    (etc / "nftables").mkdir(parents=True)
    (etc / "mailfilter.env").write_text("MF_WEB_MODE=internal\nMF_WEB_PORT=8443\n")
    (etc / "nftables/relay_ports.nft").write_text("add element inet mailfilter relay_ports { 2525 }\n")
    (tmp_path / "fail2ban").mkdir()
    monkeypatch.setenv("MF_CTL_COMMAND", f"{sys.executable} {REPO}/ops/bin/mailfilterctl")
    monkeypatch.setenv("MF_ETC", str(etc))
    monkeypatch.setenv("MF_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("MF_NFT_CONF", str(tmp_path / "nftables.conf"))
    monkeypatch.setenv("MF_FAIL2BAN_DIR", str(tmp_path / "fail2ban"))
    monkeypatch.setenv("MF_SSH_PORTS", "22")
    monkeypatch.setenv("MF_FIREWALL_DRYRUN", "1")
    monkeypatch.setenv("MF_JOBS_INLINE", "1")
    # The test client has no IP address; pretend the admin comes from 203.0.113.5.
    monkeypatch.setattr("mailfilter.api.firewall.client_ip", lambda request: "203.0.113.5")
    return tmp_path


def test_admin_only(customer, ctl):
    assert customer.get("/api/firewall").status_code == 403
    assert customer.put("/api/firewall", json={"config": {}}).status_code == 403
    assert customer.get("/api/firewall/bans").status_code == 403


def test_show_save_confirm(admin, ctl):
    r = admin.get("/api/firewall")
    assert r.status_code == 200, r.text
    d = r.json()
    keys = [s["key"] for s in d["services"]]
    assert keys[:3] == ["smtp", "submission", "relay-2525"] and "web" in keys and "ssh" in keys
    assert d["client_ip"] == "203.0.113.5" and d["configured"] is False

    cfg = d["config"] | {"custom": [{"label": "Agent", "ports": ["9100"], "mode": "open"}]}
    r = admin.put("/api/firewall", json={"config": cfg})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "done", r.json()
    assert "9100" in (ctl / "nftables.conf").read_text()
    assert admin.get("/api/firewall").json()["pending"]
    assert admin.post("/api/firewall/confirm").json()["message"] == "Firewall change kept"
    assert admin.get("/api/firewall").json()["pending"] is None
    audit = admin.get("/api/audit").json()
    actions = [e["action"] for e in (audit["items"] if isinstance(audit, dict) else audit)]
    assert "firewall.change" in actions and "firewall.confirm" in actions


def test_lockout_needs_consent(admin, ctl):
    cfg = admin.get("/api/firewall").json()["config"]
    cfg["services"]["web"] = {"mode": "custom", "sources": ["198.51.100.0/24"]}
    r = admin.put("/api/firewall", json={"config": cfg})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "firewall_lockout"
    r = admin.put("/api/firewall", json={"config": cfg, "accept_lockout": True})
    assert r.status_code == 200 and r.json()["state"] == "done"
    # and the change can be undone: back to the state before (no firewall.json yet)
    r = admin.post("/api/firewall/rollback")
    assert r.status_code == 200 and r.json()["state"] == "done", r.json()
    assert not (ctl / "root/etc/mailfilter/firewall.json").exists()
    assert admin.get("/api/firewall").json()["pending"] is None


def test_bad_input(admin, ctl):
    r = admin.put("/api/firewall", json={"config": {"management": ["not-an-ip"]}})
    assert r.status_code == 400 and "ctl_error" in r.json()["detail"]
    assert admin.delete("/api/firewall/bans/nope").status_code == 400


def test_failed_login_is_logged_for_fail2ban(client, users, capsys, monkeypatch):
    monkeypatch.setattr("mailfilter.api.auth.client_ip", lambda request: "203.0.113.5")
    r = client.post("/api/auth/login", json={"email": users["admin"], "password": "wrong"})
    assert r.status_code == 401
    err = capsys.readouterr().err
    assert "mailfilter-auth: login failed from 203.0.113.5\n" in err
    assert users["admin"] not in err  # only the address, nothing the visitor typed

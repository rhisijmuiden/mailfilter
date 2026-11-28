"""Statistics > System and System > SNMP."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mailfilter import snmp_oids, snmp_templates, sysstats
from mailfilter.db import session
from mailfilter.models import SystemSample, TraceMessage

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def stats_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(sysstats, "STATS_DIR", tmp_path / "stats")
    monkeypatch.setattr(sysstats, "queue", lambda: {"active": 1, "deferred": 7, "hold": 2})
    monkeypatch.setattr(sysstats, "services", lambda: {"total": 10, "down": []})
    return tmp_path / "stats"


def _mail(db, now):
    rows = [("a1", 2, "inbound", "delivered", {}), ("a2", 2, "inbound", "quarantined", {}),
            ("a3", 30, "inbound", "rejected", {"CLAM_VIRUS": {}}), ("a4", 120, "outbound", "deferred", {}),
            ("a5", 60 * 20, "inbound", "delivered", {})]
    for qid, mins, d, st, sym in rows:
        t = now - timedelta(minutes=mins)
        db.add(TraceMessage(queue_id=qid, first_seen=t, last_seen=t, direction=d, status=st, symbols=sym))
    db.commit()


def test_sample_stores_history_and_snmp_snapshot(stats_dir):
    now = datetime.now(timezone.utc)
    with session() as db:
        _mail(db, now)
        sysstats.sample(db, now - timedelta(minutes=2))
        snap = sysstats.sample(db, now)
        db.commit()
        assert db.query(SystemSample).count() == 2
    assert snap.system["mem_total"] > 0 and snap.system["cpu"] is not None
    assert snap.queue == {"active": 1, "deferred": 7, "hold": 2}
    assert snap.stuck == 1  # a4: deferred for two hours
    m = snap.mail
    assert m["5m"]["total"] == 2 and m["5m"]["delivered"] == 1 and m["5m"]["spam"] == 1
    assert m["1h"]["virus"] == 1 and m["1h"]["total"] == 3
    assert m["24h"]["total"] == 5 and m["24h"]["outbound"] == 1 and m["24h"]["delayed"] == 1
    data = json.loads((stats_dir / "snmp.json").read_text())
    assert data["queue"]["deferred"] == 7 and data["database"]["size"] > 0
    assert (stats_dir / "snmp.json").stat().st_mode & 0o004  # snmpd (another user) reads it


def test_old_samples_are_removed(stats_dir):
    now = datetime.now(timezone.utc)
    with session() as db:
        db.add(SystemSample(ts=now - timedelta(days=40), cpu=1))
        db.commit()
        sysstats.sample(db, now)
        db.commit()
        assert db.query(SystemSample).count() == 1


def test_live_and_history_admin_only(admin, customer, stats_dir):
    assert customer.get("/api/system/stats/live").status_code == 403
    assert customer.get("/api/system/stats/history").status_code == 403
    now = datetime.now(timezone.utc)
    with session() as db:
        for i in range(30):
            db.add(SystemSample(ts=now - timedelta(minutes=i), cpu=float(i), load1=0.5, mem_used=100, mem_total=1000,
                                db_size=5000, disks=[{"mount": "/", "used": 1, "total": 4, "percent": 25.0}]))
        db.commit()
    live = admin.get("/api/system/stats/live").json()
    assert live["mem_total"] > 0 and live["disks"] and live["database"]["size"] > 0 and live["last_sample"]
    assert {"cpu", "load1", "uptime", "queue", "stuck", "services"} <= set(live)
    h = admin.get("/api/system/stats/history?range=1h").json()
    assert h["step"] == 60 and len(h["points"]) == 30 and h["mounts"] == ["/"]
    assert h["points"][-1]["cpu"] == 0 and h["disk_points"][0]["/"] == 25.0
    h = admin.get("/api/system/stats/history?range=7d").json()
    assert len(h["points"]) in (1, 2) and h["points"][0]["cpu_max"] >= 0
    assert admin.get("/api/system/stats/history?range=2y").status_code == 422


# --------------------------------------------------------------------------- SNMP

@pytest.fixture
def ctl(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "etc/mailfilter").mkdir(parents=True)
    fake = tmp_path / "systemctl"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("MF_CTL_COMMAND", f"{sys.executable} {REPO}/ops/bin/mailfilterctl")
    monkeypatch.setenv("MF_ROOT", str(root))
    monkeypatch.setenv("MF_ETC", str(root / "etc/mailfilter"))
    monkeypatch.setenv("MF_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("MF_JOBS_INLINE", "1")
    monkeypatch.setenv("MF_SNMP_SYSTEMCTL", str(fake))
    monkeypatch.setenv("MF_SNMPD_CONF", str(tmp_path / "snmpd.conf"))
    monkeypatch.setenv("MF_SNMPD_PERSIST", str(tmp_path / "persist.conf"))
    monkeypatch.setenv("MF_SNMP_NO_FIREWALL", "1")
    return tmp_path


BODY = {"enabled": True, "port": 161, "sources": ["192.0.2.0/24"],
        "communities": [{"label": "Zabbix", "community": "Zabb1x-Secret-1", "sources": []}],
        "users": [{"username": "monitor", "level": "authPriv", "auth_protocol": "SHA-256", "priv_protocol": "AES",
                   "auth_pass": "auth-pass-1", "priv_pass": "priv-pass-1"}]}


def test_snmp_settings_keep_secrets(admin, customer, ctl):
    assert customer.get("/api/settings/snmp").status_code == 403
    r = admin.put("/api/settings/snmp", json=BODY)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["job"]["state"] == "done", d["job"]
    assert "Zabb1x" not in r.text and "auth-pass" not in r.text
    c = d["settings"]["communities"][0]
    assert c["has_community"] and c["label"] == "Zabbix"
    assert d["settings"]["users"][0]["has_auth_pass"] and d["settings"]["users"][0]["has_priv_pass"]
    conf = (ctl / "snmpd.conf").read_text()
    assert "com2sec mfcom1 192.0.2.0/24 Zabb1x-Secret-1" in conf and 'createUser monitor SHA-256 "auth-pass-1" AES "priv-pass-1"' in conf

    # Saving again without the secrets keeps them
    again = {**BODY, "port": 1161, "communities": [{"id": c["id"], "label": "Zabbix", "sources": []}],
             "users": [{**BODY["users"][0], "auth_pass": None, "priv_pass": None}]}
    r = admin.put("/api/settings/snmp", json=again)
    assert r.status_code == 200, r.text
    conf = (ctl / "snmpd.conf").read_text()
    assert "udp:0.0.0.0:1161" in conf and "Zabb1x-Secret-1" in conf and '"priv-pass-1"' in conf

    r = admin.post("/api/settings/snmp/reveal", json={"kind": "community", "id": c["id"]})
    assert r.json() == {"value": "Zabb1x-Secret-1"}
    assert admin.post("/api/settings/snmp/reveal", json={"kind": "priv", "id": "monitor"}).json()["value"] == "priv-pass-1"
    assert customer.post("/api/settings/snmp/reveal", json={"kind": "priv", "id": "monitor"}).status_code == 403


def test_snmp_rejects_bad_settings(admin, ctl):
    r = admin.put("/api/settings/snmp", json={**BODY, "communities": [{"label": "x", "community": "public"}]})
    assert r.status_code == 400 and r.json()["detail"].startswith("ctl_error:")
    r = admin.put("/api/settings/snmp", json={**BODY, "communities": [{"label": "x", "id": "deadbeef"}]})
    assert r.status_code == 400 and r.json()["detail"] == "snmp_community_missing"
    r = admin.put("/api/settings/snmp", json={**BODY, "users": [{**BODY["users"][0], "auth_protocol": "MD5"}]})
    assert r.status_code == 422  # MD5 is not offered at all
    # Nothing was stored
    assert admin.get("/api/settings/snmp").json()["settings"]["enabled"] is False


@pytest.mark.parametrize("name", list(snmp_templates.FILES))
def test_downloads(admin, name):
    r = admin.get(f"/api/settings/snmp/download/{name}")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    if r.headers["content-type"].startswith("application/zip"):
        names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        assert "README.md" in names and any("MAILFILTER-MIB" in n for n in names)
    assert admin.get("/api/settings/snmp/download/nope").status_code == 404


def test_mib_lists_every_object():
    mib = snmp_templates.mib()
    for o in snmp_oids.SCALARS:
        assert f"{o.name} OBJECT-TYPE" in mib
    assert mib.count("BEGIN") == 1 and mib.rstrip().endswith("END")
    z = snmp_templates.zabbix()
    assert z.count("type: SNMP_AGENT") == len(snmp_oids.SCALARS) + 1 + 3  # items, discovery, prototypes


def test_agent_answers_get_and_getnext(tmp_path):
    snap = {"time": datetime.now(timezone.utc).isoformat(), "version": "1.2.0", "hostname": "mf.example",
            "queue": {"active": 1, "deferred": 7}, "stuck": 3, "system": {"cpu": 12.34, "load1": 0.5, "mem_total": 2**30},
            "mail": {"1h": {"spam": 9}}, "disks": [{"mount": "/", "total": 2**31, "used": 2**30, "percent": 50.0}],
            "database": {"size": 50 * 2**20}, "services": {"total": 10, "down": ["rspamd"]}}
    (tmp_path / "snmp.json").write_text(json.dumps(snap))
    b = snmp_oids.BASE
    cmds = f"PING\nget\n.{b}.2.2.0\nget\n.{b}.4.1.0\nget\n.{b}.3.2.5.0\ngetnext\n.{b}.5\nget\n.{b}.99.0\nset\n.{b}.1.1.0\nstring x\n"
    p = subprocess.run([sys.executable, "-I", str(REPO / "backend/bin/mf-snmp-agent")], input=cmds, text=True,
                       capture_output=True, env={"MF_STATS_DIR": str(tmp_path)}, timeout=20)
    out = p.stdout.splitlines()
    assert out[0] == "PONG"
    assert out[1:4] == [f".{b}.2.2.0", "gauge", "7"]
    assert out[4:7] == [f".{b}.4.1.0", "gauge", "1234"]
    assert out[7:10] == [f".{b}.3.2.5.0", "gauge", "9"]
    assert out[10:13] == [f".{b}.5.1.1.1.1", "integer", "1"]
    assert out[13] == "NONE" and out[14] == "not-writable"

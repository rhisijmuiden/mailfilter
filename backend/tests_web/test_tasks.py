"""Scheduled tasks: the API (against the real mailfilterctl with a fake apt-get) and the status mails."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from mailfilter import mailer, tasks_report
from mailfilter.db import session

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "etc/mailfilter").mkdir(parents=True)
    apt = tmp_path / "apt-get"
    apt.write_text("#!/bin/sh\ncase \"$*\" in *-s*) echo 'Inst openssl [3.5.0-1] (3.5.1-1 Debian-Security:13 [amd64])' ;; esac\n")
    apt.chmod(apt.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("MF_CTL_COMMAND", f"{sys.executable} {REPO}/ops/bin/mailfilterctl")
    monkeypatch.setenv("MF_ROOT", str(root))
    monkeypatch.setenv("MF_ETC", str(root / "etc/mailfilter"))
    monkeypatch.setenv("MF_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("MF_JOBS_INLINE", "1")
    monkeypatch.setenv("MF_APT_CMD", str(apt))
    return root


@pytest.fixture
def sent(monkeypatch):
    out: list = []
    monkeypatch.setattr(mailer, "send", lambda db, to, subject, text, html=None: out.append((to, subject, text)))
    return out


def test_admin_only(customer, ctl):
    assert customer.get("/api/system/tasks").status_code == 403
    assert customer.post("/api/system/tasks/os_update/run").status_code == 403
    assert customer.put("/api/system/tasks/mail", json={"to": []}).status_code == 403


def test_list_configure_run(admin, ctl):
    r = admin.get("/api/system/tasks")
    assert r.status_code == 200, r.text
    data = r.json()
    assert [t["name"] for t in data["tasks"]] == ["full_update", "app_update", "os_update", "os_dist_upgrade"]
    assert data["runs"] == [] and data["mail"] == {"to": []}

    body = {"enabled": True, "frequency": "weekly", "time": "02:15", "weekday": 0, "notify": "failure",
            "autoremove": False, "reboot": "if_required"}
    r = admin.put("/api/system/tasks/os_dist_upgrade", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["config"]["weekday"] == 0 and r.json()["next_run"]
    # An option the task does not have is refused by the helper
    r = admin.put("/api/system/tasks/app_update", json={**body, "frequency": "daily"})
    assert r.status_code == 400 and "Unknown setting" in r.json()["detail"]
    assert admin.put("/api/system/tasks/os_update", json={**body, "time": "25:00"}).status_code == 422
    assert admin.put("/api/system/tasks/rm", json=body).status_code == 422

    job = admin.post("/api/system/tasks/os_update/run").json()
    assert job["state"] == "done" and job["kind"] == "task", job
    assert job["result"]["count"] == 1 and "Installing 1" in admin.get(f"/api/system/jobs/{job['id']}/log").json()["log"]
    runs = admin.get("/api/system/tasks").json()["runs"]
    assert runs[0]["job"] == job["id"] and runs[0]["by"] == "admin@rhis.nl" and runs[0]["ok"]


def test_mail_recipients(admin, ctl):
    assert admin.put("/api/system/tasks/mail", json={"to": ["nope"]}).status_code == 422
    r = admin.put("/api/system/tasks/mail", json={"to": [" Ops@RHIS.nl ", "ops@rhis.nl"]})
    assert r.json() == {"to": ["ops@rhis.nl"]}
    assert admin.get("/api/system/tasks").json()["mail"] == {"to": ["ops@rhis.nl"]}


def ev(job, ok=True, notify="always", **kw):
    return {"event": f"task.{'succeeded' if ok else 'failed'}", "at": f"2026-11-28T03:3{job[-1]}:00Z", "job": job,
            "ok": ok, "message": kw.pop("message", "2 package(s) updated"), "notify": notify,
            "params": {"task": "os_update", "trigger": "schedule"}, "started": "2026-11-28T03:30:00Z",
            "finished": "2026-11-28T03:31:05Z", **kw}


def test_status_mails_once_per_run_and_by_mode(users, sent):
    with session() as db:
        # First round after installing marks what is there as done
        assert tasks_report.send_reports(db, [ev("20261127T033000Z-aaaaa1")]) == []
        events = [ev("20261127T033000Z-aaaaa1"),
                  ev("20261128T033000Z-bbbbb2", result={"count": 2, "packages": [
                      {"name": "openssl", "from": "3.5.0-1", "to": "3.5.1-1"}], "reboot_required": True}),
                  ev("20261128T033000Z-ccccc3", notify="failure"),
                  ev("20261128T033000Z-ddddd4", ok=False, notify="failure", message="E: lock",
                     log_tail="E: Could not get lock")]
        handled = tasks_report.send_reports(db, events)
        db.commit()
    assert set(handled) == {"20261128T033000Z-bbbbb2", "20261128T033000Z-ccccc3", "20261128T033000Z-ddddd4"}
    assert len(sent) == 2
    to, subject, body = sent[0]
    assert to == ["admin@rhis.nl"] and "succeeded" in subject
    assert "openssl  3.5.0-1 -> 3.5.1-1" in body and "needs a restart" in body and "1m 05s" in body
    assert "[!]" in sent[1][1] and "FAILED" in sent[1][1] and "Could not get lock" in sent[1][2]
    with session() as db:
        assert tasks_report.send_reports(db, events) == []  # nothing twice
        assert tasks_report.reported(db)["20261128T033000Z-ccccc3"] == "skipped"


def test_status_mail_dutch_and_own_recipients(users, sent):
    from mailfilter import notify

    with session() as db:
        notify.save_settings(db, notify.NotifySettings(language="nl"))
        tasks_report.save_mail_settings(db, ["beheer@rhis.nl"])
        tasks_report.send_reports(db, [])
        tasks_report.send_reports(db, [ev("20261128T033000Z-eeeee5")])
        db.commit()
    assert sent[0][0] == ["beheer@rhis.nl"]
    assert "geslaagd" in sent[0][1] and "volgens schema" in sent[0][2]


def test_os_packages_and_refresh(admin, customer, ctl):
    assert customer.get("/api/system/tasks/os").status_code == 403
    assert customer.post("/api/system/tasks/os/refresh").status_code == 403
    st = admin.get("/api/system/tasks/os").json()
    assert st["upgradable"] == 1 and st["security"] == 1
    assert st["packages"][0]["name"] == "openssl" and st["packages"][0]["security"]
    job = admin.post("/api/system/tasks/os/refresh").json()
    assert job["kind"] == "os_refresh" and job["state"] == "done", job


def test_full_update_settings(admin, ctl):
    body = {"enabled": True, "frequency": "weekly", "time": "04:00", "weekday": 6, "notify": "always",
            "backup": True, "autoremove": True, "reboot": "if_required", "os_mode": "dist-upgrade"}
    r = admin.put("/api/system/tasks/full_update", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["config"]["os_mode"] == "dist-upgrade"
    assert admin.put("/api/system/tasks/full_update", json={**body, "os_mode": "full"}).status_code == 422

"""Scheduled tasks: schedule maths, the minute tick, apt runs and their history and events."""
import datetime as dt
import json
import os
import stat

import pytest

from mailfilterctl import cli, events, jobs, tasks
from mailfilterctl.util import CtlError

TZ = dt.timezone(dt.timedelta(hours=1))


def at(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=TZ)


@pytest.fixture
def apt(env, tmp_path, monkeypatch):
    """A fake apt-get that records its calls and pretends two packages can be upgraded."""
    calls = tmp_path / "apt-calls"
    script = tmp_path / "apt-get"
    script.write_text(f"""#!/bin/sh
echo "$*" >> {calls}
case "$*" in
  *-s*dist-upgrade*) printf 'Inst libc6 [2.41-1] (2.41-2 Debian:13.1/stable [amd64])\\nInst openssl [3.5.0-1] (3.5.1-1 Debian-Security:13/stable-security [amd64])\\nInst linux-image-amd64 (6.12.40-1 Debian:13.1/stable [amd64])\\n' ;;
  *-s*upgrade*) printf 'Inst libc6 [2.41-1] (2.41-2 Debian:13.1/stable [amd64])\\nInst openssl [3.5.0-1] (3.5.1-1 Debian-Security:13/stable-security [amd64])\\nConf libc6\\n' ;;
  *autoremove*) echo "Removing old-kernel (1)" ;;
esac
exit 0
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("MF_APT_CMD", str(script))
    return calls


def test_defaults_os_update_nightly_others_off(env):
    cfg = tasks.config()
    assert cfg["os_update"]["enabled"] and cfg["os_update"]["frequency"] == "daily"
    assert not cfg["app_update"]["enabled"] and not cfg["os_dist_upgrade"]["enabled"]


def test_slots():
    daily = {**tasks.DEFAULTS["os_update"], "time": "03:30"}
    assert tasks.last_slot(daily, at(2026, 11, 28, 3, 29)) == at(2026, 11, 27, 3, 30)
    assert tasks.last_slot(daily, at(2026, 11, 28, 3, 30)) == at(2026, 11, 28, 3, 30)
    assert tasks.next_slot(daily, at(2026, 11, 28, 3, 30)) == at(2026, 11, 29, 3, 30)
    weekly = {**daily, "frequency": "weekly", "weekday": 6}  # Sunday
    assert tasks.next_slot(weekly, at(2026, 11, 28, 12, 0)) == at(2026, 11, 29, 3, 30)
    monthly = {**daily, "frequency": "monthly", "day": 1}
    assert tasks.next_slot(monthly, at(2026, 11, 28, 12, 0)) == at(2026, 12, 1, 3, 30)
    assert tasks.last_slot(monthly, at(2026, 11, 28, 12, 0)) == at(2026, 11, 1, 3, 30)


def test_validation(env):
    with pytest.raises(CtlError, match="03:30"):
        tasks.set_task("os_update", {"time": "3:30"})
    with pytest.raises(CtlError, match="daily"):
        tasks.set_task("os_update", {"frequency": "hourly"})
    with pytest.raises(CtlError, match="Unknown setting"):
        tasks.set_task("os_update", {"command": "rm -rf /"})
    with pytest.raises(CtlError, match="Unknown task"):
        tasks.set_task("shell", {})
    with pytest.raises(CtlError, match="Day of the month"):
        tasks.set_task("os_update", {"day": 31})
    out = tasks.set_task("app_update", {"enabled": "true", "time": "05:00", "notify": "failure"})
    assert out["config"]["enabled"] is True and out["config"]["notify"] == "failure" and out["next_run"]


def test_tick_runs_due_task_once_and_records_history(env, apt, monkeypatch):
    # First tick only starts counting: a time that already passed is not run after installing.
    assert tasks.tick(at(2026, 11, 28, 3, 0)) == {"started": [], "waiting": []}
    assert tasks.tick(at(2026, 11, 28, 3, 29))["started"] == []
    res = tasks.tick(at(2026, 11, 28, 3, 31))
    assert [s["task"] for s in res["started"]] == ["os_update"]
    assert tasks.tick(at(2026, 11, 28, 3, 45))["started"] == []  # not twice for the same time
    calls = apt.read_text().splitlines()
    assert calls[0].startswith("update") and any(c.endswith("--force-confold upgrade") for c in calls)
    assert not any(c.endswith("--force-confold dist-upgrade") for c in calls)
    run = tasks.history()[0]
    assert run["task"] == "os_update" and run["ok"] and run["count"] == 2 and run["trigger"] == "schedule"
    job = jobs.get(run["job"])
    assert job["state"] == "done" and job["result"]["removed"] == 1
    assert {p["name"] for p in job["result"]["packages"]} == {"libc6", "openssl"}
    ev = events.recent(1)[0]
    assert ev["event"] == "task.succeeded" and ev["params"]["task"] == "os_update"
    assert ev["result"]["count"] == 2 and ev["notify"] == "always" and "log_tail" not in ev


def test_missed_run_is_caught_up_but_not_after_six_hours(env, apt):
    tasks.tick(at(2026, 11, 27, 12, 0))
    assert tasks.tick(at(2026, 11, 28, 8, 0))["started"]  # 03:30 missed, 4.5 h late: still run
    tasks.tick(at(2026, 11, 28, 12, 0))
    assert tasks.tick(at(2026, 11, 29, 10, 0))["started"] == []  # 6.5 h late: skipped
    assert next(t for t in tasks.list_tasks()["tasks"] if t["name"] == "os_update")["missed"]


def test_tick_waits_while_another_job_runs(env, apt):
    tasks.tick(at(2026, 11, 28, 3, 0))
    busy = jobs.create("backup", {})
    res = tasks.tick(at(2026, 11, 28, 3, 31))
    assert res == {"started": [], "waiting": ["os_update"]}
    os.remove(jobs._status_path(busy["id"]))
    assert tasks.tick(at(2026, 11, 28, 3, 32))["started"]


def test_disabled_task_does_not_run(env, apt):
    tasks.set_task("os_update", {"enabled": False})
    tasks.tick(at(2026, 11, 28, 3, 0))
    assert tasks.tick(at(2026, 11, 28, 3, 31))["started"] == []


def test_dist_upgrade_reboots_only_when_needed_and_allowed(env, apt, tmp_path, monkeypatch):
    flag = tmp_path / "reboot-required"
    monkeypatch.setattr(tasks, "REBOOT_FLAG", flag)
    marker = tmp_path / "rebooted"
    monkeypatch.setenv("MF_REBOOT_CMD", f"touch {marker} {marker}")
    job = tasks.run_now("os_dist_upgrade", by="admin@example.org")
    job = jobs.get(job["id"])
    assert job["result"]["count"] == 3 and not job["result"]["reboot"] and not marker.exists()
    flag.write_text("")
    job = jobs.get(tasks.run_now("os_dist_upgrade")["id"])
    assert job["result"]["reboot"] and marker.exists() and "restarting" in job["message"]
    marker.unlink()
    job = jobs.get(tasks.run_now("os_update")["id"])  # reboot "never" by default for nightly updates
    assert job["result"]["reboot_required"] and not job["result"]["reboot"] and not marker.exists()
    assert "restart is needed" in job["message"]
    assert any(c.endswith("--force-confold dist-upgrade") for c in apt.read_text().splitlines())


def test_failed_run_has_log_tail_in_event(env, tmp_path, monkeypatch):
    script = tmp_path / "apt-fail"
    script.write_text("#!/bin/sh\necho 'E: Could not get lock /var/lib/dpkg/lock-frontend' >&2\nexit 100\n")
    script.chmod(0o755)
    monkeypatch.setenv("MF_APT_CMD", str(script))
    job = jobs.get(tasks.run_now("os_update")["id"])
    assert job["state"] == "failed"
    run = tasks.history()[0]
    assert run["ok"] is False and "Could not get lock" in run["message"]
    ev = events.recent(1)[0]
    assert ev["event"] == "task.failed" and "Could not get lock" in ev["log_tail"]


def test_app_update_task_up_to_date(env, monkeypatch):
    monkeypatch.setattr(tasks.system, "check", lambda log=None: {"update_available": False,
                                                                 "current": {"label": "1.1.0"}})
    called = []
    monkeypatch.setattr(tasks.system, "apply", lambda *a, **k: called.append(1))
    job = jobs.get(tasks.run_now("app_update")["id"])
    assert job["state"] == "done" and "Already up to date" in job["message"] and not called


def test_app_update_task_installs_with_backup_setting(env, monkeypatch):
    monkeypatch.setattr(tasks.system, "check", lambda log=None: {"update_available": True, "current": {},
                                                                 "commits": [{"subject": "x"}]})
    seen = {}

    def apply(branch, backup=True, log=None, step=None):
        seen.update(branch=branch, backup=backup)
        return {"message": "Updated to 1.2.0", "changed": True}

    monkeypatch.setattr(tasks.system, "apply", apply)
    tasks.set_task("app_update", {"backup": False})
    job = jobs.get(tasks.run_now("app_update")["id"])
    assert job["message"] == "Updated to 1.2.0" and seen == {"branch": None, "backup": False}
    assert job["result"]["commits"] == [{"subject": "x"}]


def test_cli(env, apt, capsys):
    assert cli.main(["--json", "task", "set", "os_dist_upgrade", "enabled=true", "frequency=monthly", "day=2"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["config"]["frequency"] == "monthly" and out["config"]["day"] == 2
    assert cli.main(["--json", "task", "list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [t["name"] for t in data["tasks"]] == list(tasks.TASKS)
    assert cli.main(["--json", "task", "run", "os_update", "--by", "a@b.nl"]) == 0
    capsys.readouterr()
    assert cli.main(["--json", "task", "history", "--task", "os_update"]) == 0
    runs = json.loads(capsys.readouterr().out)["runs"]
    assert runs[0]["by"] == "a@b.nl" and runs[0]["trigger"] == "manual"


def test_os_status_lists_packages_with_security_and_held_back(env, apt, tmp_path, monkeypatch):
    stamp = tmp_path / "pkgcache.bin"
    stamp.write_text("")
    monkeypatch.setenv("MF_APT_STAMP", str(stamp))
    st = tasks.os_status(packages=True)
    assert (st["upgradable"], st["dist_upgradable"], st["security"]) == (2, 3, 1)
    assert st["refreshed"].endswith("Z")
    first, *_, last = st["packages"]
    assert first["name"] == "openssl" and first["security"] and not first["held_back"]
    assert last["name"] == "linux-image-amd64" and last["held_back"] and last["from"] == ""
    assert "packages" not in tasks.os_status()


def test_refresh_job(env, apt, capsys):
    assert cli.main(["--json", "os", "refresh", "--wait"]) == 0
    job = json.loads(capsys.readouterr().out)
    assert job["kind"] == "os_refresh" and job["state"] == "done"
    assert job["result"]["dist_upgradable"] == 3 and "3 package update(s)" in job["message"]
    assert apt.read_text().splitlines()[0].startswith("update")


def test_full_update_runs_app_then_os(env, apt, monkeypatch):
    order = []
    monkeypatch.setattr(tasks.system, "check", lambda log=None: order.append("check") or {
        "update_available": True, "current": {}, "commits": [{"subject": "Fix"}]})
    monkeypatch.setattr(tasks.system, "apply", lambda branch, backup=True, log=None, step=None: order.append(
        ("apply", backup)) or {"message": "Updated to 1.3.0", "changed": True})
    tasks.set_task("full_update", {"os_mode": "dist-upgrade", "backup": False})
    job = jobs.get(tasks.run_now("full_update")["id"])
    assert job["state"] == "done", job["message"]
    assert order == ["check", ("apply", False)]
    assert job["result"]["count"] == 3 and job["result"]["app"]["changed"] and job["result"]["commits"]
    assert job["message"] == "Updated to 1.3.0; 3 package(s) updated"
    assert any(c.endswith("--force-confold dist-upgrade") for c in apt.read_text().splitlines())
    with pytest.raises(CtlError, match="upgrade or dist-upgrade"):
        tasks.set_task("full_update", {"os_mode": "full"})


def test_full_update_still_updates_os_when_app_fails(env, apt, monkeypatch):
    def boom(log=None):
        raise CtlError("GitHub unreachable")
    monkeypatch.setattr(tasks.system, "check", boom)
    job = jobs.get(tasks.run_now("full_update")["id"])
    assert job["state"] == "failed" and "GitHub unreachable" in job["message"] and "2 package(s) updated" in job["message"]
    assert any(c.endswith("--force-confold upgrade") for c in apt.read_text().splitlines())
    assert tasks.history()[0]["ok"] is False

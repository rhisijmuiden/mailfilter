"""Scheduled tasks: application update, operating system updates (apt upgrade) and a
full system upgrade (apt dist-upgrade).

Settings and state live in /var/lib/mailfilterctl (root only), not in /etc: the web
interface runs with a read-only /etc, and nothing else needs to read them. One timer
(mailfilter-tasks.timer, every minute) runs ``mailfilterctl task tick``, which starts
every task whose time has come as a normal background job (kind ``task``), so a run
shows up like any other job and waits for a running backup or update to finish.

Every run ends with a ``task.succeeded`` or ``task.failed`` event; the web app's
notification timer turns those into a status mail (see backend/mailfilter/tasks_report.py).
"""
from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path

from . import jobs, paths, system
from .util import CtlError, iso, now, read_json, run, write_json

TASKS = ("full_update", "app_update", "os_update", "os_dist_upgrade")
OS_MODES = ("upgrade", "dist-upgrade")
FREQUENCIES = ("daily", "weekly", "monthly")
NOTIFY = ("always", "failure", "never")
REBOOT = ("never", "if_required")
# A run that was missed (server off, another task busy) is still started this long after its time.
CATCH_UP = dt.timedelta(hours=6)
HISTORY_KEEP = 200
REBOOT_FLAG = Path("/run/reboot-required")

DEFAULTS: dict[str, dict] = {
    # Everything in one run: Mailfilter first, then the operating system, one status mail.
    # Off by default: the separate nightly package update below already runs.
    "full_update": {"enabled": False, "frequency": "weekly", "time": "04:00", "weekday": 6, "day": 1,
                    "notify": "always", "backup": True, "os_mode": "upgrade", "autoremove": True,
                    "reboot": "if_required"},
    # Off until the admin switches it on: it can restart every service on the server.
    "app_update": {"enabled": False, "frequency": "daily", "time": "04:30", "weekday": 6, "day": 1,
                   "notify": "always", "backup": True},
    # The user asked for this every night: only packages, never a new Debian release.
    "os_update": {"enabled": True, "frequency": "daily", "time": "03:30", "weekday": 6, "day": 1,
                  "notify": "always", "autoremove": True, "reboot": "never"},
    "os_dist_upgrade": {"enabled": False, "frequency": "weekly", "time": "04:00", "weekday": 6, "day": 1,
                        "notify": "always", "autoremove": True, "reboot": "if_required"},
}
OPTIONS = {"backup": bool, "autoremove": bool, "reboot": str}
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none", "NEEDRESTART_MODE": "a"}
APT_OPTS = ["-y", "-q", "-o", "DPkg::Lock::Timeout=900", "-o", "Dpkg::Options::=--force-confdef",
            "-o", "Dpkg::Options::=--force-confold"]
_TIME = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
_INST = re.compile(r"^Inst (\S+) (?:\[(\S+)\] )?\((\S+)(?: ([^\[)]*))?")
APT_STAMP = Path("/var/cache/apt/pkgcache.bin")  # rewritten by every apt-get update


def _config_path() -> Path:
    return paths.state() / "tasks.json"


def _state_path() -> Path:
    return paths.state() / "tasks-state.json"


def _history_path() -> Path:
    return paths.state() / "tasks-history.json"


def local_now() -> dt.datetime:
    """Schedules are in the server's own time zone, like the backup time."""
    return dt.datetime.now().astimezone().replace(second=0, microsecond=0)


# ---------------------------------------------------------------- settings

def config() -> dict:
    saved = read_json(_config_path(), {}) or {}
    return {name: {**DEFAULTS[name], **(saved.get(name) or {})} for name in TASKS}


def _validate(name: str, cfg: dict) -> dict:
    out = dict(DEFAULTS[name])
    for key, value in cfg.items():
        if key not in out:
            raise CtlError(f"Unknown setting for {name}: {key}")
        if key in ("enabled", "backup", "autoremove"):
            if isinstance(value, str):
                value = value.lower() in ("1", "true", "yes", "on")
            value = bool(value)
        elif key in ("weekday", "day"):
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise CtlError(f"Invalid value for {key}: {value}") from None
        else:
            value = str(value)
        out[key] = value
    if out["frequency"] not in FREQUENCIES:
        raise CtlError("Choose daily, weekly or monthly")
    if not _TIME.match(out["time"]):
        raise CtlError("The time must look like 03:30")
    if not 0 <= out["weekday"] <= 6:
        raise CtlError("Weekday must be 0 (Monday) to 6 (Sunday)")
    if not 1 <= out["day"] <= 28:
        raise CtlError("Day of the month must be 1 to 28")
    if out["notify"] not in NOTIFY:
        raise CtlError("Status mail must be always, failure or never")
    if "os_mode" in out and out["os_mode"] not in OS_MODES:
        raise CtlError("OS mode must be upgrade or dist-upgrade")
    if "reboot" in out and out["reboot"] not in REBOOT:
        raise CtlError("Reboot must be never or if_required")
    return out


def set_task(name: str, changes: dict) -> dict:
    if name not in TASKS:
        raise CtlError(f"Unknown task: {name}")
    saved = read_json(_config_path(), {}) or {}
    cfg = _validate(name, {**config()[name], **changes})
    saved[name] = cfg
    write_json(_config_path(), saved)
    # The next run is the next time on the new schedule, not one that already passed today.
    state = read_json(_state_path(), {}) or {}
    state.setdefault(name, {})["last_slot"] = iso_local(last_slot(cfg, local_now()))
    write_json(_state_path(), state)
    return describe(name, cfg, state.get(name) or {})


# ---------------------------------------------------------------- schedule

def iso_local(t: dt.datetime | None) -> str | None:
    return t.isoformat() if t else None


def _at(day: dt.date, hhmm: str, tz) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=tz)


def last_slot(cfg: dict, at: dt.datetime) -> dt.datetime:
    """The most recent scheduled time at or before ``at``."""
    tz = at.tzinfo
    day = at.date()
    for _ in range(400):
        if _matches(cfg, day):
            t = _at(day, cfg["time"], tz)
            if t <= at:
                return t
        day -= dt.timedelta(days=1)
    raise CtlError("No scheduled time found")  # cannot happen with a valid schedule


def next_slot(cfg: dict, at: dt.datetime) -> dt.datetime:
    tz = at.tzinfo
    day = at.date()
    for _ in range(400):
        if _matches(cfg, day):
            t = _at(day, cfg["time"], tz)
            if t > at:
                return t
        day += dt.timedelta(days=1)
    raise CtlError("No scheduled time found")


def _matches(cfg: dict, day: dt.date) -> bool:
    if cfg["frequency"] == "weekly":
        return day.weekday() == cfg["weekday"]
    if cfg["frequency"] == "monthly":
        return day.day == cfg["day"]
    return True


def tick(at: dt.datetime | None = None) -> dict:
    """Run by the timer every minute: start the tasks that are due."""
    at = at or local_now()
    cfg = config()
    state = read_json(_state_path(), {}) or {}
    started, waiting = [], []
    for name in TASKS:
        c = cfg[name]
        st = state.setdefault(name, {})
        slot = last_slot(c, at)
        if not st.get("last_slot"):
            # First tick after installing: start counting from now, do not run a time that already passed.
            st["last_slot"] = iso_local(slot)
            continue
        if not c["enabled"]:
            continue
        done = dt.datetime.fromisoformat(st["last_slot"])
        if slot <= done:
            continue
        if at - slot > CATCH_UP:
            st["last_slot"] = iso_local(slot)
            st["missed"] = iso_local(slot)
            continue
        try:
            job = jobs.start("task", {"task": name, "trigger": "schedule", "slot": iso_local(slot)})
        except CtlError:
            waiting.append(name)  # another job is running; try again next minute
            continue
        st["last_slot"] = iso_local(slot)
        started.append({"task": name, "job": job["id"]})
        # One task per tick: the next one sees this job as running and waits for it.
        break
    write_json(_state_path(), state)
    return {"started": started, "waiting": waiting}


def run_now(name: str, by: str = "") -> dict:
    if name not in TASKS:
        raise CtlError(f"Unknown task: {name}")
    return jobs.start("task", {"task": name, "trigger": "manual", "by": by[:200]})


# ---------------------------------------------------------------- listing

def describe(name: str, cfg: dict, st: dict) -> dict:
    at = local_now()
    hist = [h for h in history(50) if h["task"] == name]
    return {"name": name, "config": cfg, "next_run": iso_local(next_slot(cfg, at)) if cfg["enabled"] else None,
            "last_run": hist[0] if hist else None, "missed": st.get("missed")}


def list_tasks() -> dict:
    cfg = config()
    state = read_json(_state_path(), {}) or {}
    running = jobs.running()
    return {
        "tasks": [describe(n, cfg[n], state.get(n) or {}) for n in TASKS],
        "running": running if running and running.get("kind") == "task" else None,
        "timezone": local_now().strftime("%Z %z"),
        "os": os_status(),
    }


def _apt_available() -> bool:
    return bool(os.environ.get("MF_APT_CMD")) or Path("/usr/bin/apt-get").exists()


def _lists_refreshed() -> str | None:
    stamp = Path(os.environ.get("MF_APT_STAMP", str(APT_STAMP)))
    try:
        return iso(dt.datetime.fromtimestamp(stamp.stat().st_mtime, dt.timezone.utc).replace(microsecond=0))
    except OSError:
        return None


def os_status(packages: bool = False) -> dict:
    """Packages waiting for an upgrade, from apt's last package list (no download).

    With ``packages`` also the list itself: every package a full upgrade would touch,
    marked when it is a security update and when a plain upgrade leaves it out."""
    out = {"reboot_required": REBOOT_FLAG.exists(), "upgradable": None, "dist_upgradable": None,
           "security": None, "refreshed": _lists_refreshed()}
    if not _apt_available():
        return out
    try:
        up = _simulate("upgrade")
        dist = _simulate("dist-upgrade")
    except CtlError:
        return out
    names = {p["name"] for p in up}
    for p in dist:
        p["held_back"] = p["name"] not in names
    out.update(upgradable=len(up), dist_upgradable=len(dist), security=sum(1 for p in dist if p["security"]))
    if packages:
        out["packages"] = sorted(dist, key=lambda p: (not p["security"], p["held_back"], p["name"]))[:500]
    return out


def refresh(log=print, step=None) -> dict:
    """apt-get update, so the next look at the packages shows what is new (job kind os_refresh)."""
    step = step or (lambda text, *_, **__: log(text))
    step("Refreshing the package lists", "task_apt_update")
    _apt(["update", "-q", "-o", "DPkg::Lock::Timeout=900"], log, timeout=900)
    st = os_status()
    msg = (f"{st['dist_upgradable']} package update(s) available" if st["dist_upgradable"] else "Everything is up to date")
    return {"message": msg, **st}


def history(limit: int = 50, task: str | None = None) -> list[dict]:
    hist = read_json(_history_path(), []) or []
    if task:
        hist = [h for h in hist if h.get("task") == task]
    return list(reversed(hist))[:limit]


def _record(entry: dict) -> None:
    hist = read_json(_history_path(), []) or []
    hist.append(entry)
    write_json(_history_path(), hist[-HISTORY_KEEP:])


# ---------------------------------------------------------------- running a task

def _apt(args: list[str], log, timeout=3600):
    cmd = os.environ.get("MF_APT_CMD", "apt-get").split()
    return run([*cmd, *args], timeout=timeout, log=log, env={**os.environ, **APT_ENV})


def _simulate(action: str, log=None) -> list[dict]:
    cmd = os.environ.get("MF_APT_CMD", "apt-get").split()
    p = run([*cmd, "-s", "-q", "-o", "Debug::NoLocking=1", action], timeout=300, log=None,
            env={**os.environ, **APT_ENV})
    pkgs = []
    for line in p.stdout.splitlines():
        m = _INST.match(line)
        if m:
            origin = (m.group(4) or "").strip()
            pkgs.append({"name": m.group(1), "from": m.group(2) or "", "to": m.group(3), "origin": origin,
                         "security": "security" in origin.lower()})
    return pkgs


def _os_upgrade(action: str, cfg: dict, log, step) -> dict:
    step("Refreshing the package lists", "task_apt_update")
    _apt(["update", "-q", "-o", "DPkg::Lock::Timeout=900"], log, timeout=900)
    pkgs = _simulate(action, log)
    if pkgs:
        step(f"Installing {len(pkgs)} package update(s)", "task_apt_upgrade", count=len(pkgs))
        _apt([*APT_OPTS, action], log)
    else:
        step("Everything is up to date", "task_apt_none")
    removed = 0
    if cfg.get("autoremove"):
        p = _apt([*APT_OPTS, "--purge", "autoremove"], log, timeout=900)
        removed = sum(1 for line in p.stdout.splitlines() if line.startswith("Removing "))
        _apt(["-q", "autoclean"], log, timeout=300)
    reboot_required = REBOOT_FLAG.exists()
    result = {"packages": pkgs[:300], "count": len(pkgs), "removed": removed, "reboot_required": reboot_required,
              "reboot": False}
    if pkgs:
        result["message"] = f"{len(pkgs)} package(s) updated"
    else:
        result["message"] = "No package updates"
    if reboot_required and cfg.get("reboot") == "if_required":
        # Two minutes, so the job can finish and report; the status mail goes out after the restart.
        step("Restarting the server in 2 minutes (needed for the updates)", "task_reboot")
        cmd = (os.environ["MF_REBOOT_CMD"].split() if os.environ.get("MF_REBOOT_CMD")
               else ["shutdown", "-r", "+2", "Mailfilter: restart after package updates"])
        run(cmd, check=False, log=log)
        result["reboot"] = True
        result["message"] += "; restarting the server"
    elif reboot_required:
        result["message"] += "; a restart is needed"
    return result


def _app_update(cfg: dict, log, step) -> dict:
    step("Checking for a new version", "task_app_check")
    check = system.check(log=log)
    if not check.get("update_available"):
        current = check["current"]
        return {"message": f"Already up to date ({current.get('label')})", "changed": False,
                "version": current.get("label")}
    res = system.apply(None, backup=cfg.get("backup", True), log=log, step=step)
    res["commits"] = check.get("commits", [])[:30]
    return res


def _full_update(cfg: dict, log, step) -> dict:
    """Mailfilter first (with its own backup and rollback), then the operating system.
    A failing application update does not stop the OS updates; the run still counts as failed."""
    app: dict
    try:
        app = _app_update(cfg, log, step)
    except CtlError as e:
        log(f"Application update failed: {e}")
        app = {"ok": False, "message": f"Application update failed: {e}"}
    os_res = _os_upgrade(cfg.get("os_mode", "upgrade"), cfg, log, step)
    result = {**os_res, "app": app, "commits": app.get("commits", []),
              "message": f"{app.get('message', '')}; {os_res['message']}"}
    if app.get("ok") is False:
        raise CtlError(result["message"])
    return result


def handle(job: jobs.Job) -> dict:
    p = job.params
    name = p.get("task")
    if name not in TASKS:
        raise CtlError(f"Unknown task: {name}")
    cfg = config()[name]
    entry = {"task": name, "job": job.id, "trigger": p.get("trigger", "manual"), "by": p.get("by", ""),
             "started": iso(now()), "finished": None, "ok": None, "message": ""}
    try:
        if name == "app_update":
            result = _app_update(cfg, job.log, job.step)
        elif name == "full_update":
            result = _full_update(cfg, job.log, job.step)
        else:
            result = _os_upgrade("upgrade" if name == "os_update" else "dist-upgrade", cfg, job.log, job.step)
    except Exception as e:  # noqa: BLE001 - every failed run belongs in the history; run_job reports it
        entry.update(finished=iso(now()), ok=False, message=str(e) if isinstance(e, CtlError) else f"Unexpected error: {e}")
        _record(entry)
        raise
    entry.update(finished=iso(now()), ok=True, message=result.get("message", "Done"),
                 count=result.get("count"), reboot_required=result.get("reboot_required"))
    _record(entry)
    result.update(task=name, notify=cfg["notify"])
    return result

"""Status mail after each scheduled task (System > Scheduled tasks).

mailfilterctl runs the tasks as root and ends each run with a ``task.succeeded``
or ``task.failed`` event (ops/mailfilterctl/tasks.py). The notification timer
(``mailfilter-admin notify-check``, every two minutes) calls ``send_reports``,
which mails each new event once. That also works after a reboot that the task
itself started: the event is on disk and is mailed when the server is back.

Each task decides when it mails (always, only on failure, never). Recipients are
the addresses on the Scheduled tasks page, or else the notification recipients
(every active admin by default). The language is the notification language.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from .settings import get_settings
from .settings_store import get_setting, set_setting

log = logging.getLogger("mailfilter.tasks")

MAIL_KEY = "tasks.mail"          # {"to": [...]}
REPORTED_KEY = "tasks.reported"  # {"jobs": {job_id: "ok" | "skipped" | error code}}
KEEP = 200

NAMES = {
    "full_update": {"en": "Update everything (Mailfilter and system)", "nl": "Alles bijwerken (Mailfilter en systeem)"},
    "app_update": {"en": "Application update", "nl": "Applicatie-update"},
    "os_update": {"en": "System package updates (apt upgrade)", "nl": "Systeempakketten bijwerken (apt upgrade)"},
    "os_dist_upgrade": {"en": "Full system upgrade (apt dist-upgrade)", "nl": "Volledige systeemupgrade (apt dist-upgrade)"},
}
WORDS = {
    "en": {"ok": "succeeded", "failed": "FAILED", "task": "Task", "server": "Server", "status": "Status",
           "trigger": "Started", "schedule": "on schedule", "manual": "by hand", "started": "Start",
           "finished": "End", "duration": "Duration", "result": "Result", "packages": "Updated packages",
           "removed": "Removed packages (no longer needed)", "reboot_needed": "The server needs a restart to finish the updates.",
           "reboot_done": "The server was restarted to finish the updates.", "commits": "Changes",
           "log": "Last lines of the log", "open": "Details and full log"},
    "nl": {"ok": "geslaagd", "failed": "MISLUKT", "task": "Taak", "server": "Server", "status": "Status",
           "trigger": "Gestart", "schedule": "volgens schema", "manual": "met de hand", "started": "Start",
           "finished": "Einde", "duration": "Duur", "result": "Resultaat", "packages": "Bijgewerkte pakketten",
           "removed": "Verwijderde pakketten (niet meer nodig)", "reboot_needed": "De server moet herstarten om de updates af te ronden.",
           "reboot_done": "De server is herstart om de updates af te ronden.", "commits": "Wijzigingen",
           "log": "Laatste regels van het logboek", "open": "Details en volledig logboek"},
}


def mail_settings(db: Session) -> dict:
    data = get_setting(db, MAIL_KEY) or {}
    return {"to": [a for a in data.get("to") or [] if isinstance(a, str)]}


def save_mail_settings(db: Session, to: list[str]) -> dict:
    clean = sorted({a.strip().lower() for a in to if a.strip()})
    set_setting(db, MAIL_KEY, {"to": clean})
    return {"to": clean}


def reported(db: Session) -> dict[str, str]:
    return dict((get_setting(db, REPORTED_KEY) or {}).get("jobs") or {})


def _when(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _local(iso: str | None) -> str:
    t = _when(iso)
    if not t:
        return "?"
    try:
        from zoneinfo import ZoneInfo

        t = t.astimezone(ZoneInfo(get_settings().timezone))
    except Exception:  # noqa: BLE001 - unknown zone: show UTC
        pass
    return t.strftime("%Y-%m-%d %H:%M:%S %Z").strip()


def _duration(ev: dict) -> str:
    a, b = _when(ev.get("started")), _when(ev.get("finished"))
    if not a or not b:
        return "?"
    s = int((b - a).total_seconds())
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


def render(ev: dict, lang: str) -> tuple[str, str]:
    """(subject, body) of the status mail for one task event."""
    w = WORDS.get(lang, WORDS["en"])
    task = (ev.get("params") or {}).get("task", "?")
    name = NAMES.get(task, {}).get(lang) or NAMES.get(task, {}).get("en") or task
    ok = bool(ev.get("ok"))
    host = get_settings().hostname
    result = ev.get("result") or {}
    trigger = (ev.get("params") or {}).get("trigger", "manual")
    by = (ev.get("params") or {}).get("by")
    subject = f"Mailfilter: {'' if ok else '[!] '}{name} {w['ok'] if ok else w['failed']} ({host})"
    lines = [
        f"{w['task']}: {name}",
        f"{w['server']}: {host}",
        f"{w['status']}: {w['ok'] if ok else w['failed']}",
        f"{w['trigger']}: {w.get(trigger, trigger)}{f' ({by})' if by else ''}",
        f"{w['started']}: {_local(ev.get('started'))}",
        f"{w['finished']}: {_local(ev.get('finished') or ev.get('at'))}",
        f"{w['duration']}: {_duration(ev)}",
        "",
        f"{w['result']}: {ev.get('message') or '-'}",
    ]
    pkgs = result.get("packages") or []
    if pkgs:
        lines += ["", f"{w['packages']} ({result.get('count', len(pkgs))}):"]
        lines += [f"  {p.get('name')}  {p.get('from') or '-'} -> {p.get('to')}" for p in pkgs]
        if result.get("count", 0) > len(pkgs):
            lines.append(f"  ... +{result['count'] - len(pkgs)}")
    if result.get("removed"):
        lines += ["", f"{w['removed']}: {result['removed']}"]
    commits = result.get("commits") or []
    if commits:
        lines += ["", f"{w['commits']}:"] + [f"  - {c.get('subject', '')}" for c in commits]
    if result.get("reboot"):
        lines += ["", w["reboot_done"]]
    elif result.get("reboot_required"):
        lines += ["", w["reboot_needed"]]
    if ev.get("log_tail"):
        lines += ["", f"{w['log']}:", *[f"  {x}" for x in str(ev["log_tail"]).splitlines()[-40:]]]
    lines += ["", f"{w['open']}: {get_settings().web_url}/system/tasks"]
    return subject, "\n".join(lines) + "\n"


def _task_events() -> list[dict] | None:
    from .notify import _ctl_events

    events = _ctl_events()
    if events is None:
        return None
    return [e for e in events if str(e.get("event", "")).startswith("task.") and e.get("job")]


def send_reports(db: Session, events: list[dict] | None = None) -> list[str]:
    """Mail every task event that was not mailed yet. Returns the job ids that were handled."""
    from .mailer import MailError, send
    from .notify import email_recipients, load_settings

    events = _task_events() if events is None else events
    if events is None:
        return []
    state = get_setting(db, REPORTED_KEY)
    done: dict[str, str] = dict((state or {}).get("jobs") or {})
    if state is None:
        # First run after installing: do not mail runs from before this feature was there.
        set_setting(db, REPORTED_KEY, {"jobs": {e["job"]: "skipped" for e in events}})
        return []
    s = load_settings(db)
    handled: list[str] = []
    for ev in sorted(events, key=lambda e: e.get("at") or ""):
        job = ev["job"]
        if job in done:
            continue
        mode = ev.get("notify") or "always"
        if mode == "never" or (mode == "failure" and ev.get("ok")):
            done[job] = "skipped"
            handled.append(job)
            continue
        to = mail_settings(db)["to"] or email_recipients(db, s)
        if not to:
            done[job] = "notify_no_recipients"
            handled.append(job)
            continue
        subject, body = render(ev, s.language)
        try:
            send(db, to, subject, body)
            done[job] = "ok"
        except MailError as e:
            # Not retried: a broken mail setup would otherwise send a pile of old reports later.
            done[job] = e.code
            log.error("status mail for task job %s failed: %s", job, e)
        handled.append(job)
    if handled:
        keep = sorted(done.items(), key=lambda kv: kv[0])[-KEEP:]
        set_setting(db, REPORTED_KEY, {"jobs": dict(keep)})
    return handled


def status_for(db: Session, job_ids: list[str]) -> dict[str, Any]:
    done = reported(db)
    return {j: done.get(j) for j in job_ids if j in done}

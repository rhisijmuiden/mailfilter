"""System > Scheduled tasks: application update, OS package updates and dist-upgrade.

mailfilterctl keeps the schedules and runs the tasks as root (ops/mailfilterctl/tasks.py);
this module checks who may do what, records it in the audit log, and keeps the
status mail recipients (backend/mailfilter/tasks_report.py sends the mails).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import ctl
from ..audit import audit
from ..deps import DB, AdminUser
from ..tasks_report import mail_settings, save_mail_settings, status_for

router = APIRouter(prefix="/system/tasks", tags=["tasks"])

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TaskName = Literal["full_update", "app_update", "os_update", "os_dist_upgrade"]


@router.get("")
def overview(db: DB, _: AdminUser) -> dict[str, Any]:
    data = ctl.call("task", "list", timeout=120)
    runs = ctl.call("task", "history", "--limit", "100").get("runs", [])
    mails = status_for(db, [r["job"] for r in runs if r.get("job")])
    for r in runs:
        r["mail"] = mails.get(r.get("job"))
    return {**data, "runs": runs, "mail": mail_settings(db)}


@router.get("/os")
def os_packages(_: AdminUser) -> dict[str, Any]:
    """Debian package updates waiting, with the list (security updates first)."""
    return ctl.call("os", "status", "--packages", timeout=120)


@router.post("/os/refresh")
def os_refresh(request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    """Download the newest package lists (apt-get update) as a background job."""
    job = ctl.call("os", "refresh")
    audit(db, request, user, "system.os_refresh", "", job=job.get("id"))
    db.commit()
    return job


class MailIn(BaseModel):
    to: list[str] = Field(default_factory=list, max_length=20)


@router.put("/mail")
def save_mail(body: MailIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    bad = [a for a in body.to if not EMAIL.match(a.strip())]
    if bad:
        raise HTTPException(422, "invalid_email")
    out = save_mail_settings(db, body.to)
    audit(db, request, user, "system.task_mail", "", to=out["to"])
    db.commit()
    return out


class TaskIn(BaseModel):
    enabled: bool
    frequency: Literal["daily", "weekly", "monthly"]
    time: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    weekday: int = Field(default=6, ge=0, le=6)  # 0 = Monday
    day: int = Field(default=1, ge=1, le=28)
    notify: Literal["always", "failure", "never"] = "always"
    # Only for some tasks; the helper refuses an option a task does not have.
    backup: bool | None = None
    autoremove: bool | None = None
    reboot: Literal["never", "if_required"] | None = None
    os_mode: Literal["upgrade", "dist-upgrade"] | None = None  # update everything: which OS upgrade


@router.put("/{name}")
def save(name: TaskName, body: TaskIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    out = ctl.call("task", "set", name, "--stdin", input=body.model_dump_json(exclude_none=True))
    audit(db, request, user, "system.task_config", name, **body.model_dump(exclude_none=True))
    db.commit()
    return out


@router.post("/{name}/run")
def run_now(name: TaskName, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    job = ctl.call("task", "run", name, f"--by={user.email}")
    audit(db, request, user, "system.task_run", name, job=job.get("id"))
    db.commit()
    return job



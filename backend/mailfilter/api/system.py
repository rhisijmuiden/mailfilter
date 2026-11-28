"""Info button, update check, update and switching between production and test.

The work is done by mailfilterctl (see backend/mailfilter/ctl.py); this module
only checks who may do what and records it in the audit log.
"""

from __future__ import annotations

import os
import time
from pathlib import Path as PathType
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from .. import __version__, ctl
from ..audit import audit
from ..deps import COOKIE, DB, AdminUser, CurrentUser
from ..models import AuthSession, User
from ..security import MIN_PASSWORD_LENGTH, hash_password, token_hash, verify_password
from ..settings import ETC, get_settings
from ..settings_store import get_setting, set_setting

router = APIRouter(prefix="/system", tags=["system"])


class InfoOut(BaseModel):
    version: str
    app_version: str
    branch: str
    hostname: str
    label: str = ""
    channel: str = ""
    commit: str = ""
    commit_date: str = ""
    web_mode: str = "public"  # System > Web access; pages warn when features need public HTTPS
    setup_pending: bool = False  # first-time setup wizard not finished yet (Proxmox template)


def _read(name: str, default: str) -> str:
    try:
        return (ETC / name).read_text().strip() or default
    except OSError:
        return default


@router.get("/info", response_model=InfoOut)
def info(_: CurrentUser) -> InfoOut:
    """Cheap version info for everyone who is logged in (no root helper needed)."""
    version = _read("version", __version__)
    branch = _read("branch", "test")
    return InfoOut(
        version=version,
        app_version=__version__,
        branch=branch,
        hostname=get_settings().hostname,
        label=version,
        channel={"main": "production", "test": "test"}.get(branch, "custom"),
        web_mode=get_settings().web_mode,
        setup_pending=_setup_marker().exists(),
    )


def _setup_marker() -> PathType:
    # Read at every call (not the import-time ETC), so tests and a finished wizard show up right away.
    return PathType(os.environ.get("MF_ETC", str(ETC))) / "setup-wizard-pending"


@router.get("/details")
def details(_: AdminUser) -> dict[str, Any]:
    """Everything mailfilterctl knows: commit, OS, component versions, last check and update."""
    return ctl.call("info")


@router.post("/update/check")
def check(_: AdminUser) -> dict[str, Any]:
    return ctl.call("update", "check", timeout=180)


class UpdateIn(BaseModel):
    branch: Literal["main", "test"] | None = None
    backup: bool = True


@router.post("/update")
def update(body: UpdateIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    args = ["update", "apply"]
    if body.branch:
        args += ["--branch", body.branch]
    if not body.backup:
        args.append("--no-backup")
    job = ctl.call(*args)
    audit(db, request, user, "system.update", body.branch or "", job=job.get("id"), backup=body.backup)
    db.commit()
    return job


@router.get("/jobs")
def jobs(_: AdminUser) -> dict[str, Any]:
    return ctl.call("job", "list")


@router.get("/events")
def system_events(_: AdminUser, limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    """Recent system events (backups, remote copies, restores, updates), newest first."""
    return ctl.call("events", "--limit", str(limit))


JobId = Annotated[str, Path(pattern=r"^[0-9]{8}T[0-9]{6}Z-[a-z0-9]{6}$")]


@router.get("/jobs/{job_id}")
def job(job_id: JobId, _: AdminUser) -> dict[str, Any]:
    return ctl.call("job", "status", job_id)


@router.get("/jobs/{job_id}/log")
def job_log(job_id: JobId, _: AdminUser) -> dict[str, Any]:
    return ctl.call("job", "log", job_id)


# ---- web access: how the web interface is reached (System > Web access) ---------------
class WebAccessIn(BaseModel):
    mode: Literal["public", "internal", "proxy", "http"]
    port: int | None = None
    url: str = ""
    trusted_proxies: list[str] = []
    web_from: list[str] = []
    # Listen addresses: "" = every address of that IP version, "none" = not at all
    listen_v4: str = Field(default="", max_length=64)
    listen_v6: str = Field(default="", max_length=64)


@router.get("/web")
def web_access(_: AdminUser) -> dict[str, Any]:
    return ctl.call("web", "show")


@router.put("/web")
def set_web_access(body: WebAccessIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    """Starts install/web-access.sh as a job: Caddy and the web app restart, maybe on another address."""
    job = ctl.call("web", "set", "--stdin", input=body.model_dump_json())
    audit(db, request, user, "system.web_access", body.mode, job=job.get("id"), port=body.port,
          trusted_proxies=body.trusted_proxies, web_from=body.web_from, url=body.url)
    db.commit()
    return job


# ---- first-time setup wizard (on port 8080 after a fresh install or the Proxmox template) ----
DEFAULT_PASSWORD = "Mailfilter"  # the Proxmox template's first login is admin / Mailfilter
FIRST_PASSWORD_KEY = "setup.first_password_hash"  # the installer's random one-time password


def _first_password(db, user: User) -> bool:
    """The admin still logs in with the first password (the template's admin / Mailfilter, or
    the one-time password the installer printed): the wizard's first step replaces it."""
    if verify_password(user.password_hash, DEFAULT_PASSWORD):
        return True
    first = get_setting(db, FIRST_PASSWORD_KEY)
    return bool(first) and user.password_hash == first


class SetupAccountIn(BaseModel):
    # A plain user name (admin) or an e-mail address
    username: str = Field(min_length=2, max_length=320, pattern=r"^[A-Za-z0-9._+@-]+$")
    # Where password reset links and alerts go
    contact_email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=500)


class SetupWebIn(BaseModel):
    mode: Literal["public", "internal", "proxy", "http"]
    port: int | None = Field(default=None, ge=1, le=65535)
    listen_v4: str = Field(default="", max_length=64)
    listen_v6: str = Field(default="", max_length=64)
    trusted_proxies: list[str] = Field(default_factory=list, max_length=50)
    url: str = Field(default="", max_length=500)
    web_from: list[str] = Field(default_factory=list, max_length=50)


class SetupInstallIn(BaseModel):
    hostname: str = Field(min_length=4, max_length=253)
    admin_email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    web: SetupWebIn


@router.get("/setup")
def setup_state(db: DB, user: AdminUser) -> dict[str, Any]:
    out = ctl.call("setup", "show")
    # The first password is still in use: the wizard's first step replaces it.
    out["default_password"] = _first_password(db, user)
    return out


@router.put("/setup/account")
def setup_account(body: SetupAccountIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    """The admin's own login name, e-mail address (password resets) and password."""
    if body.new_password == DEFAULT_PASSWORD or (_first_password(db, user) and verify_password(user.password_hash, body.new_password)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "choose_new_password")
    login = body.username.strip().lower()
    taken = db.execute(select(User).where(func.lower(User.email) == login, User.id != user.id)).scalar_one_or_none()
    if taken:
        raise HTTPException(status.HTTP_409_CONFLICT, "email_exists")
    if user.email != login:
        audit(db, request, user, "user_updated", login, previous=user.email, via="setup")
        user.email = login
    user.contact_email = body.contact_email.strip().lower()
    user.password_hash = hash_password(body.new_password)
    if get_setting(db, FIRST_PASSWORD_KEY) is not None:
        set_setting(db, FIRST_PASSWORD_KEY, None)
    keep = token_hash(request.cookies.get(COOKIE, ""))
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.token_hash != keep))
    audit(db, request, user, "password_changed", login, via="setup")
    db.commit()
    return {"username": user.email, "contact_email": user.contact_email}


@router.put("/setup/install")
def setup_install(body: SetupInstallIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    """Installs the mail services with the chosen server name and web access, as a job
    with live steps and log. Port 8080 keeps answering until the wizard is finished."""
    if _first_password(db, user):
        raise HTTPException(status.HTTP_409_CONFLICT, "change_password_first")
    job = ctl.call("setup", "install", "--stdin", input=body.model_dump_json(), timeout=60)
    audit(db, request, user, "system.setup_install", body.hostname, job=job.get("id"), web_mode=body.web.mode)
    db.commit()
    return job


@router.post("/setup/finish")
def setup_finish(request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    # Runs as a job outside this service's sandbox (it changes /etc); it takes a second or two.
    job = ctl.call("setup", "finish")
    for _ in range(60):
        if job.get("state") not in ("queued", "running"):
            break
        time.sleep(0.5)
        job = ctl.call("job", "status", job["id"])
    if job.get("state") != "done":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, job.get("message") or "setup finish failed")
    out = ctl.call("setup", "show")
    audit(db, request, user, "system.setup_finished", "")
    db.commit()
    return out

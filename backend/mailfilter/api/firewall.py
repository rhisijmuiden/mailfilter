"""Security > Firewall: services open or closed, who may reach them, and automatic bans.

Everything runs through ``mailfilterctl firewall`` (root). A change is a job:
the web app runs with a read-only /etc. The helper refuses a change that would
shut out the admin's own address, and undoes the change after a few minutes
unless the admin confirms it from the page.
"""

from __future__ import annotations

import ipaddress
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from .. import ctl
from ..audit import audit
from ..deps import DB, AdminUser, client_ip

router = APIRouter(prefix="/firewall", tags=["firewall"])


class FirewallIn(BaseModel):
    config: dict[str, Any]
    # The admin saw the warning that their own address loses access and wants it anyway.
    accept_lockout: bool = False


@router.get("")
def show(request: Request, _: AdminUser) -> dict[str, Any]:
    out = ctl.call("firewall", "show")
    out["client_ip"] = client_ip(request)
    return out


@router.put("")
def save(body: FirewallIn, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    ip = client_ip(request)
    payload = {"config": body.config, "client_ip": ip, "accept_lockout": body.accept_lockout}
    try:
        job = ctl.call("firewall", "apply", "--stdin", input=json.dumps(payload))
    except HTTPException as e:
        # The helper refuses a change that shuts out the admin's own address; the page asks again.
        if isinstance(e.detail, str) and e.detail.startswith("ctl_error:Your address"):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                {"code": "firewall_lockout", "ip": ip, "message": e.detail[len("ctl_error:"):]}) from None
        raise
    audit(db, request, user, "firewall.change", job.get("id") or "", accept_lockout=body.accept_lockout)
    db.commit()
    return job


@router.post("/confirm")
def confirm(request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    out = ctl.call("firewall", "confirm")
    audit(db, request, user, "firewall.confirm")
    db.commit()
    return out


@router.post("/rollback")
def rollback(request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    job = ctl.call("firewall", "rollback")
    audit(db, request, user, "firewall.rollback", job.get("id") or "")
    db.commit()
    return job


@router.get("/bans")
def bans(_: AdminUser) -> dict[str, Any]:
    return ctl.call("firewall", "bans", timeout=60)


@router.delete("/bans/{ip}")
def unban(ip: str, request: Request, db: DB, user: AdminUser) -> dict[str, Any]:
    try:
        addr = str(ipaddress.ip_address(ip))
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_ip") from None
    out = ctl.call("firewall", "unban", addr)
    audit(db, request, user, "firewall.unban", addr)
    db.commit()
    return out


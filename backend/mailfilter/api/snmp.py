"""System > SNMP: settings for snmpd (v2c communities, v3 users, sources,
address and port), its status, and the MIB and templates to download.

Secrets (communities and passphrases) are kept encrypted in the database and
never sent back unless an admin asks to see one (logged). Applying goes through
the root helper as a background job (mailfilterctl snmp set)."""

from __future__ import annotations

import json
import secrets
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from .. import ctl, snmp_oids, snmp_templates
from ..audit import audit
from ..deps import DB, AdminUser
from ..settings_store import get_secret, get_setting, set_secret, set_setting

router = APIRouter(prefix="/settings/snmp", tags=["settings"])

KEY, SECRET_KEY = "snmp", "snmp.secrets"
Auth = Literal["SHA", "SHA-224", "SHA-256", "SHA-384", "SHA-512"]
Priv = Literal["AES", "AES-192", "AES-256"]


class CommunityIn(BaseModel):
    id: str | None = Field(default=None, max_length=16, pattern=r"^[a-z0-9]{1,16}$")
    label: str = Field(default="", max_length=64)
    community: str | None = Field(default=None, max_length=64)  # None = keep the stored one
    sources: list[str] = Field(default=[], max_length=50)


class UserIn(BaseModel):
    username: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    level: Literal["authPriv", "authNoPriv"] = "authPriv"
    auth_protocol: Auth = "SHA-256"
    priv_protocol: Priv = "AES"
    auth_pass: str | None = Field(default=None, max_length=128)
    priv_pass: str | None = Field(default=None, max_length=128)


class SnmpIn(BaseModel):
    enabled: bool = False
    port: int = Field(default=161, ge=1, le=65535)
    listen: list[str] = Field(default=[], max_length=20)
    location: str = Field(default="", max_length=128)
    contact: str = Field(default="", max_length=128)
    standard_mibs: bool = True
    sources: list[str] = Field(default=[], max_length=50)
    communities: list[CommunityIn] = Field(default=[], max_length=20)
    users: list[UserIn] = Field(default=[], max_length=20)


DEFAULT = {"enabled": False, "port": 161, "listen": [], "location": "", "contact": "", "standard_mibs": True,
           "sources": [], "communities": [], "users": []}


def _secrets(db) -> dict:
    raw = get_secret(db, SECRET_KEY)
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return {"communities": data.get("communities", {}), "users": data.get("users", {})}


def _status() -> dict | None:
    try:
        return ctl.call("snmp", "status", timeout=30)
    except HTTPException:
        return None


def _objects() -> list[dict]:
    """Which values the MAILFILTER-MIB has, for the overview on the page."""
    return [{"oid": f"{snmp_oids.BASE}.{o.oid}.0", "name": o.name, "group": o.group, "descr": o.descr}
            for o in snmp_oids.SCALARS]


def _out(db) -> dict:
    cfg = {**DEFAULT, **(get_setting(db, KEY) or {})}
    sec = _secrets(db)
    for c in cfg["communities"]:
        c["has_community"] = bool(sec["communities"].get(c["id"]))
    for u in cfg["users"]:
        s = sec["users"].get(u["username"], {})
        u["has_auth_pass"], u["has_priv_pass"] = bool(s.get("auth")), bool(s.get("priv"))
    return {"settings": cfg, "status": _status(), "base_oid": snmp_oids.BASE, "mib": snmp_oids.MIB_NAME,
            "objects": _objects(), "downloads": [{"key": k, "file": v[0]} for k, v in snmp_templates.FILES.items()]}


@router.get("")
def get_snmp(_: AdminUser, db: DB) -> dict:
    return _out(db)


@router.put("")
def put_snmp(body: SnmpIn, request: Request, db: DB, user: AdminUser) -> dict:
    sec = _secrets(db)
    old = {**DEFAULT, **(get_setting(db, KEY) or {})}
    old_users = {u["username"]: u for u in old["users"]}

    communities, full_comm, new_sec = [], [], {"communities": {}, "users": {}}
    for c in body.communities:
        cid = c.id if c.id and c.id in sec["communities"] else secrets.token_hex(4)
        value = c.community if c.community else sec["communities"].get(c.id or "", "")
        if not value:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "snmp_community_missing")
        new_sec["communities"][cid] = value
        communities.append({"id": cid, "label": c.label.strip(), "sources": c.sources})
        full_comm.append({"label": c.label.strip(), "community": value, "sources": c.sources})

    users, full_users = [], []
    for u in body.users:
        prev = sec["users"].get(u.username, {})
        ap = u.auth_pass or prev.get("auth", "")
        pp = (u.priv_pass or prev.get("priv", "")) if u.level == "authPriv" else ""
        if not ap:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"snmp_auth_pass_missing:{u.username}")
        if u.level == "authPriv" and not pp:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"snmp_priv_pass_missing:{u.username}")
        new_sec["users"][u.username] = {"auth": ap, "priv": pp}
        meta = {"username": u.username, "level": u.level, "auth_protocol": u.auth_protocol, "priv_protocol": u.priv_protocol}
        users.append(meta)
        full_users.append({**meta, "auth_pass": ap, "priv_pass": pp})

    public = {**body.model_dump(exclude={"communities", "users"}), "communities": communities, "users": users}
    full = {**public, "communities": full_comm, "users": full_users}
    job = ctl.call("snmp", "set", "--stdin", input=json.dumps(full))  # checks everything; 400 ctl_error:<why>
    set_setting(db, KEY, public)
    set_secret(db, SECRET_KEY, json.dumps(new_sec))
    audit(db, request, user, "system.snmp", "on" if body.enabled else "off", job=job.get("id"), port=body.port,
          listen=body.listen, sources=body.sources, communities=[c["label"] or c["id"] for c in communities],
          users=[u["username"] for u in users],
          removed_users=sorted(set(old_users) - {u["username"] for u in users}))
    db.commit()
    return {**_out(db), "job": job}


class RevealIn(BaseModel):
    kind: Literal["community", "auth", "priv"]
    id: str = Field(max_length=32)


@router.post("/reveal")
def reveal(body: RevealIn, request: Request, db: DB, user: AdminUser) -> dict:
    """Shows one stored community or passphrase, to copy it into the monitoring tool."""
    sec = _secrets(db)
    value = sec["communities"].get(body.id) if body.kind == "community" else sec["users"].get(body.id, {}).get(body.kind)
    if not value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    audit(db, request, user, "system.snmp_reveal", body.id, kind=body.kind)
    db.commit()
    return {"value": value}


@router.get("/download/{name}")
def download(name: str, _: AdminUser) -> Response:
    if name not in snmp_templates.FILES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    filename, media, make = snmp_templates.FILES[name]
    return Response(make(), media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

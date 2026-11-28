"""Statistics > System: how the server is doing right now and over time."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from .. import sysstats
from ..deps import DB, AdminUser
from ..models import SystemSample

router = APIRouter(prefix="/system/stats", tags=["system"])


@router.get("/live")
def live(_: AdminUser, db: DB) -> dict:
    """Current values for the tiles (refreshed every few seconds by the page)."""
    now = datetime.now(timezone.utc)
    last = db.execute(select(SystemSample.ts).order_by(SystemSample.ts.desc()).limit(1)).scalar()
    up = sysstats.uptime()
    return {
        "time": now.isoformat(),
        "hostname": sysstats.socket.getfqdn(),
        "version": sysstats.version(),
        "uptime": up,
        "boot": datetime.fromtimestamp(now.timestamp() - up, timezone.utc).isoformat() if up else None,
        "cpus": sysstats.cpu_count(),
        **sysstats.live_rates(),
        **sysstats.memory(),
        **sysstats.load(),
        "disks": sysstats.disks(),
        "database": sysstats.database(db),
        "queue": sysstats.queue(),
        "stuck": sysstats.stuck(db, now),
        "services": sysstats.services(),
        # The graphs need the per-minute timer; an old or missing sample means it is not running.
        "last_sample": last.isoformat() if last else None,
    }


@router.get("/history")
def history(_: AdminUser, db: DB, range_: Literal["1h", "6h", "24h", "7d", "30d"] = Query("24h", alias="range")) -> dict:
    return sysstats.history(db, range_)

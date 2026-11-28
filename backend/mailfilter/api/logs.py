"""Log viewer: the application's own logs and those of the services it runs on.

Everything comes from the systemd journal (``journalctl -o json``). The web app
runs with the ``systemd-journal`` group (see mailfilter-web.service), so no
root helper is needed. Admins only: the journal holds every service's messages.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from typing import Annotated, Any, Iterator

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from ..deps import AdminUser

router = APIRouter(prefix="/logs", tags=["logs"])

# Sources shown in the filter. Each maps to one or more journalctl unit patterns.
SOURCES: dict[str, list[str]] = {
    "app": ["mailfilter-*.service"],  # all Mailfilter units: web app, tracer and the timer jobs
    "web": ["mailfilter-web.service"],
    "tracer": ["mailfilter-tracer.service"],
    "postfix": ["postfix.service", "postfix@*.service"],
    "rspamd": ["rspamd.service"],
    "clamav": ["clamav-daemon.service", "clamav-freshclam.service"],
    "dovecot": ["dovecot.service"],
    "caddy": ["caddy.service"],
    "postgresql": ["postgresql.service", "postgresql@*.service"],
    "redis": ["redis-server.service"],
    "unbound": ["unbound.service"],
    "firewall": ["nftables.service", "crowdsec.service", "crowdsec-firewall-bouncer.service"],
}

# syslog priorities: 0 emerg .. 7 debug. "warning" shows 0-4 (errors and warnings).
LEVELS = {"error": 3, "warning": 4, "notice": 5, "info": 6, "debug": 7}
LEVEL_NAMES = {0: "emerg", 1: "alert", 2: "crit", 3: "error", 4: "warning", 5: "notice", 6: "info", 7: "debug"}
SINCE = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}

MAX_LINES = 1000
MAX_DOWNLOAD = 50_000
_CURSOR = re.compile(r"^[A-Za-z0-9=;_\-]{1,512}$")


def _journalctl() -> str:
    return os.environ.get("MF_JOURNALCTL", "journalctl")


def _units(sources: list[str]) -> list[str]:
    picked = sources or list(SOURCES)
    out: list[str] = []
    for s in picked:
        if s not in SOURCES:
            raise HTTPException(422, f"Unknown source: {s}")
        out += SOURCES[s]
    return out


def build_args(*, sources: list[str], level: str, since: str, q: str, lines: int,
               after_cursor: str = "", before_usec: int = 0) -> list[str]:
    if level not in LEVELS:
        raise HTTPException(422, "Unknown level")
    args = [_journalctl(), "--no-pager", "-o", "json", "--output-fields",
            "MESSAGE,PRIORITY,_SYSTEMD_UNIT,SYSLOG_IDENTIFIER,_PID,__REALTIME_TIMESTAMP,__CURSOR",
            "-p", f"0..{LEVELS[level]}"]
    for u in _units(sources):
        args += ["-u", u]
    if after_cursor:
        if not _CURSOR.match(after_cursor):
            raise HTTPException(422, "Bad cursor")
        args += ["--after-cursor", after_cursor]
    else:
        if since not in SINCE:
            raise HTTPException(422, "Unknown period")
        args += ["--since", f"@{int(time.time()) - SINCE[since]}"]
    if before_usec:
        # Older page: everything up to just before the oldest line shown.
        args += ["--until", f"@{(before_usec - 1) / 1_000_000:.6f}"]
    if q:
        # Plain text search, case-insensitive; journalctl does the matching.
        args += ["--grep", re.escape(q), "--case-sensitive=no"]
    if lines:
        args += ["-n", str(lines)]
    return args


def _message(raw: Any) -> str:
    if isinstance(raw, list):  # binary messages come as a list of bytes
        try:
            return bytes(raw).decode("utf-8", "replace")
        except (TypeError, ValueError):
            return ""
    return str(raw or "")


def _source_of(unit: str) -> str:
    for name, patterns in SOURCES.items():
        if name == "app":
            continue
        for p in patterns:
            if re.fullmatch(re.escape(p).replace(r"\*", ".*"), unit):
                return name
    return "app" if unit.startswith("mailfilter-") else unit.removesuffix(".service")


def parse(line: str) -> dict[str, Any] | None:
    try:
        e = json.loads(line)
    except ValueError:
        return None
    try:
        usec = int(e.get("__REALTIME_TIMESTAMP", 0))
    except (TypeError, ValueError):
        usec = 0
    try:
        prio = int(e.get("PRIORITY", 6))
    except (TypeError, ValueError):
        prio = 6
    unit = str(e.get("_SYSTEMD_UNIT") or "")
    return {
        "cursor": e.get("__CURSOR", ""),
        "usec": usec,
        "at": datetime.fromtimestamp(usec / 1_000_000, timezone.utc).isoformat() if usec else None,
        "level": LEVEL_NAMES.get(prio, "info"),
        "priority": prio,
        "unit": unit,
        "source": _source_of(unit) if unit else "",
        "ident": str(e.get("SYSLOG_IDENTIFIER") or ""),
        "pid": str(e.get("_PID") or ""),
        "message": _message(e.get("MESSAGE")),
    }


def _run(args: list[str]) -> tuple[list[dict[str, Any]], bool]:
    """Lines plus whether the journal hid other services' messages (missing group)."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise HTTPException(503, "journalctl is not available on this server")
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Reading the journal took too long; narrow the filter")
    limited = "not seeing messages from other users" in p.stderr
    items = [e for e in (parse(l) for l in p.stdout.splitlines() if l.strip()) if e]
    # journalctl exits 1 when --grep matches nothing or there is no journal yet: no lines, not an error.
    if p.returncode != 0 and not items:
        err = p.stderr.strip()
        if p.returncode == 1 and (not err or "--grep" in " ".join(args) or "No journal files" in err or "No entries" in err):
            return [], limited
        raise HTTPException(502, (err.splitlines() or ["journalctl failed"])[-1][:300])
    return items, limited


@router.get("/sources")
def sources(_: AdminUser) -> dict[str, Any]:
    return {"sources": list(SOURCES), "levels": list(LEVELS), "periods": list(SINCE)}


@router.get("")
def read(
    _: AdminUser,
    source: Annotated[list[str], Query()] = [],
    level: str = "warning",
    since: str = "24h",
    q: str = "",
    lines: int = 300,
    after: str = "",
    before: int = 0,
) -> dict[str, Any]:
    """Newest lines (oldest first, like a log file). ``after`` = live tail from a cursor,
    ``before`` = older page ending before that timestamp (microseconds)."""
    lines = max(1, min(lines, MAX_LINES))
    items, limited = _run(build_args(sources=source, level=level, since=since, q=q.strip()[:200],
                                     lines=lines, after_cursor=after, before_usec=before))
    return {"items": items, "more": len(items) >= lines and not after, "limited": limited,
            "cursor": items[-1]["cursor"] if items else after}


@router.get("/download")
def download(
    _: AdminUser,
    source: Annotated[list[str], Query()] = [],
    level: str = "warning",
    since: str = "24h",
    q: str = "",
) -> StreamingResponse:
    """The same filter as a plain text log file (newest MAX_DOWNLOAD lines)."""
    args = build_args(sources=source, level=level, since=since, q=q.strip()[:200], lines=MAX_DOWNLOAD)
    items, _limited = _run(args)

    def body() -> Iterator[str]:
        for e in items:
            name = e["ident"] or e["unit"]
            pid = f"[{e['pid']}]" if e["pid"] else ""
            yield f"{e['at']} {e['level'].upper():7} {name}{pid}: {e['message']}\n"

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    return StreamingResponse(body(), media_type="text/plain; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="mailfilter-logs-{stamp}.log"'})

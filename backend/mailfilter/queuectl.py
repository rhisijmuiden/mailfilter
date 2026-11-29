"""Talks to Postfix's queue through the small root helper backend/bin/mf-queuectl
(allowed via sudoers), and to Rspamd's controller for learning spam/ham."""

from __future__ import annotations

import json
import re
import subprocess

import httpx

from .settings import get_settings

QUEUE_ID = re.compile(r"^[0-9A-Za-z]{5,20}$")
MAX_MESSAGE = 30 * 1024 * 1024


class QueueError(RuntimeError):
    pass


def _helper(*args: str, timeout: int = 30, stdin: bytes | None = None) -> bytes:
    cmd = [*get_settings().queue_helper, *args]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False, input=stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise QueueError(f"helper_failed:{e}") from e
    if res.returncode != 0:
        raise QueueError(res.stderr.decode(errors="replace").strip() or "helper_failed")
    return res.stdout


def check_id(queue_id: str) -> str:
    if not QUEUE_ID.match(queue_id):
        raise QueueError("bad_queue_id")
    return queue_id


def held_ids() -> set[str]:
    """Queue IDs currently in the hold queue (= quarantine)."""
    out = _helper("list-hold")
    ids = set()
    for line in out.decode().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ids.add(json.loads(line)["queue_id"])
        except (ValueError, KeyError):
            continue
    return ids


def summary() -> dict[str, int]:
    """Messages per Postfix queue, e.g. {"active": 2, "deferred": 14, "hold": 3}."""
    data = json.loads(_helper("summary").decode() or "{}")
    return {str(k): int(v) for k, v in data.items()}


def raw_message(queue_id: str) -> bytes:
    data = _helper("show", check_id(queue_id), timeout=60)
    return data[:MAX_MESSAGE]


def release(queue_id: str) -> None:
    _helper("release", check_id(queue_id))


def delete(queue_id: str) -> None:
    _helper("delete", check_id(queue_id))


def queued() -> list[dict]:
    """Messages waiting in Postfix's incoming, active and deferred queues (not
    the hold queue, which is the quarantine). Each: queue_name, queue_id,
    arrival_time (unix), message_size, sender, recipients [{address, delay_reason}]."""
    out = _helper("list-queue", timeout=120)
    items = []
    for line in out.decode(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict) and QUEUE_ID.match(str(m.get("queue_id", ""))):
            items.append(m)
    return items


def _count(out: bytes, key: str) -> int:
    try:
        return int(json.loads(out.decode() or "{}").get(key, 0))
    except (ValueError, TypeError, AttributeError):
        return 0


def _ids(queue_ids) -> bytes:
    return "".join(f"{check_id(q)}\n" for q in queue_ids).encode()


def delete_queued(queue_ids) -> int:
    """Delete these messages from the mail queue (never from quarantine). Returns how many were deleted."""
    ids = list(dict.fromkeys(queue_ids))
    if not ids:
        return 0
    return _count(_helper("delete-queued", stdin=_ids(ids), timeout=300), "deleted")


def delete_all_deferred() -> int:
    return _count(_helper("delete-all-deferred", timeout=300), "deleted")


def retry_queued(queue_ids) -> int:
    """Try these deferred messages again right away. Returns how many were rescheduled."""
    ids = list(dict.fromkeys(queue_ids))
    if not ids:
        return 0
    return _count(_helper("retry", stdin=_ids(ids), timeout=300), "retried")


def flush() -> int:
    """Try every deferred message again right away."""
    return _count(_helper("flush", timeout=120), "retried")


def learn(kind: str, message: bytes) -> bool:
    """Teach Rspamd's Bayes filter. kind is "spam" or "ham". Returns False when
    Rspamd already learned this message or is not reachable (non-fatal)."""
    s = get_settings()
    try:
        r = httpx.post(
            f"{s.rspamd_controller}/learn{kind}",
            content=message,
            headers={"Password": s.rspamd_password},
            timeout=30,
        )
    except httpx.HTTPError:
        return False
    return r.status_code == 200

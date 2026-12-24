"""Mail queue: messages Postfix still has to deliver (incoming, active and
delayed/"deferred"). Admins see everything; customers only the messages of
their own domains (same rules as the mail trace). Bulk actions: delete or retry
the selected messages, everything matching a filter, or the whole delayed
queue at once. The quarantine (hold queue) is never touched from here."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..audit import audit, domain_of
from ..deps import DB, CurrentUser, address_in_domains, visible_domains
from ..models import TraceMessage
from ..queuectl import QueueError, delete_all_deferred, delete_queued, flush, queued, retry_queued
from .trace import scope

router = APIRouter(prefix="/queue", tags=["queue"])

QueueName = Literal["all", "deferred", "active", "incoming"]
MAX_LIST = 2000
MAX_IDS = 20000


class QueueRecipient(BaseModel):
    address: str
    delay_reason: str | None = None


class QueueItem(BaseModel):
    queue_id: str
    queue: str
    arrival: datetime | None
    size: int | None
    sender: str
    recipients: list[QueueRecipient]
    direction: str | None = None
    # Not sent: False when a customer sees only part of the message (other
    # recipients are elsewhere), so they may retry it but not delete it.
    owned: bool = Field(True, exclude=True)


class QueueList(BaseModel):
    items: list[QueueItem]
    total: int
    truncated: bool
    counts: dict[str, int]
    domains: list[str]
    queue_available: bool


class Filter(BaseModel):
    queue: QueueName = "all"
    domain: str = Field("", max_length=253)
    sender: str = Field("", max_length=320)
    recipient: str = Field("", max_length=320)
    q: str = Field("", max_length=320)


class BulkIn(Filter):
    # Either the selected queue IDs, or all_matching=true for everything that matches the filter.
    ids: list[str] | None = Field(None, max_length=MAX_IDS)
    all_matching: bool = False


class BulkOut(BaseModel):
    action: str
    requested: int
    done: int


def _item(m: dict) -> QueueItem:
    ts = m.get("arrival_time")
    try:
        arrival = datetime.fromtimestamp(int(ts), timezone.utc) if ts is not None else None
    except (TypeError, ValueError, OverflowError):
        arrival = None
    rcpts = [
        QueueRecipient(address=str(r.get("address") or ""), delay_reason=r.get("delay_reason") or None)
        for r in (m.get("recipients") or []) if isinstance(r, dict)
    ]
    size = m.get("message_size")
    return QueueItem(queue_id=str(m["queue_id"]), queue=str(m.get("queue_name") or ""), arrival=arrival,
                     size=size if isinstance(size, int) else None, sender=str(m.get("sender") or ""), recipients=rcpts)


def _domains(it: QueueItem) -> set[str]:
    out = {domain_of(it.sender)} | {domain_of(r.address) for r in it.recipients}
    return {d for d in out if d}


def _visible(db, user, items: list[QueueItem]) -> list[QueueItem]:
    """Customers: only messages the mail trace shows them. Admins: everything,
    with the direction from the trace where it is known."""
    ids = [it.queue_id for it in items]
    known: dict[str, str | None] = {}
    for i in range(0, len(ids), 5000):
        stmt = select(TraceMessage.queue_id, TraceMessage.direction).where(TraceMessage.queue_id.in_(ids[i:i + 5000]))
        known.update((qid, d) for qid, d in db.execute(scope(stmt, user)).all())
    mine = visible_domains(user)
    out = []
    for it in items:
        if it.queue_id in known:
            it.direction = known[it.queue_id]
        elif mine is not None:
            continue
        if mine is not None and not address_in_domains(it.sender, mine):
            # Mail they receive: only their own recipients (and delay reasons),
            # like the mail trace; a message also for others is not theirs to delete.
            own = [r for r in it.recipients if address_in_domains(r.address, mine)]
            it.owned = len(own) == len(it.recipients)
            it.recipients = own
        out.append(it)
    return out


def _matches(it: QueueItem, f: Filter) -> bool:
    if f.queue != "all" and it.queue != f.queue:
        return False
    if f.domain and f.domain.strip().lower() not in _domains(it):
        return False
    if f.sender and f.sender.strip().lower() not in it.sender.lower():
        return False
    if f.recipient and not any(f.recipient.strip().lower() in r.address.lower() for r in it.recipients):
        return False
    q = f.q.strip().lower()
    if q:
        hay = " ".join([it.queue_id.lower(), it.sender.lower(), *(r.address.lower() for r in it.recipients),
                        *((r.delay_reason or "").lower() for r in it.recipients)])
        if q not in hay:
            return False
    return True


def _load(db, user) -> list[QueueItem]:
    try:
        raw = queued()
    except QueueError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "queue_unavailable") from e
    return _visible(db, user, [_item(m) for m in raw])


@router.get("", response_model=QueueList)
def list_queue(
    user: CurrentUser, db: DB,
    queue: QueueName = "all", domain: str = Query("", max_length=253), sender: str = Query("", max_length=320),
    recipient: str = Query("", max_length=320), q: str = Query("", max_length=320),
    limit: int = Query(500, ge=1, le=MAX_LIST),
) -> QueueList:
    try:
        items = _load(db, user)
    except HTTPException:
        return QueueList(items=[], total=0, truncated=False, counts={}, domains=[], queue_available=False)
    counts: dict[str, int] = {}
    for it in items:
        counts[it.queue] = counts.get(it.queue, 0) + 1
    mine = visible_domains(user)
    mine_l = None if mine is None else {d.lower() for d in mine}
    doms = sorted({d for it in items for d in _domains(it) if mine_l is None or d in mine_l})
    f = Filter(queue=queue, domain=domain, sender=sender, recipient=recipient, q=q)
    hits = sorted((it for it in items if _matches(it, f)), key=lambda it: it.arrival or datetime.min.replace(tzinfo=timezone.utc))
    return QueueList(items=hits[:limit], total=len(hits), truncated=len(hits) > limit, counts=counts, domains=doms,
                     queue_available=True)


def _no_filter(body: BulkIn) -> bool:
    return not (body.domain.strip() or body.sender.strip() or body.recipient.strip() or body.q.strip())


def _targets(db, user, body: BulkIn, action: str) -> list[str]:
    """The queue IDs this request may act on: always re-checked against the
    live queue and the user's scope, so a customer cannot pass foreign IDs or
    delete a message that also goes to another customer."""
    if body.ids is None and not body.all_matching:
        raise HTTPException(422, "nothing_selected")
    items = [it for it in _load(db, user) if _matches(it, body)]
    if body.ids is not None and not body.all_matching:
        wanted = set(body.ids)
        items = [it for it in items if it.queue_id in wanted]
    return [it.queue_id for it in items if it.owned or action != "deleted"]


def _audit_domain(user, body: BulkIn) -> str | None:
    if body.domain.strip():
        return body.domain.strip().lower()
    mine = visible_domains(user)
    return mine[0] if mine and len(mine) == 1 else None


def _filter_detail(body: BulkIn) -> dict:
    return {k: v for k, v in {"queue": body.queue, "filter_domain": body.domain, "sender": body.sender,
                              "recipient": body.recipient, "search": body.q}.items() if v and v != "all"}


def _bulk(action: str, body: BulkIn, request: Request, user, db) -> BulkOut:
    whole_deferred = user.is_admin and body.all_matching and _no_filter(body)
    try:
        if action == "deleted" and whole_deferred and body.queue == "deferred":
            ids, done = None, delete_all_deferred()
        elif action == "retried" and whole_deferred and body.queue in ("all", "deferred"):
            ids, done = None, flush()
        else:
            ids = _targets(db, user, body, action)
            done = (delete_queued if action == "deleted" else retry_queued)(ids)
    except QueueError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "queue_unavailable") from e
    requested = done if ids is None else len(ids)
    target = "all deferred" if ids is None else (ids[0] if len(ids) == 1 else f"{len(ids)} messages")
    audit(db, request, user, f"queue_{action}", target, domain=_audit_domain(user, body), count=done,
          selection="all_matching" if body.all_matching else "selected", **_filter_detail(body),
          **({"queue_ids": ids[:100]} if ids else {}))
    db.commit()
    return BulkOut(action=action, requested=requested, done=done)


@router.post("/delete", response_model=BulkOut)
def bulk_delete(body: BulkIn, request: Request, user: CurrentUser, db: DB) -> BulkOut:
    return _bulk("deleted", body, request, user, db)


@router.post("/retry", response_model=BulkOut)
def bulk_retry(body: BulkIn, request: Request, user: CurrentUser, db: DB) -> BulkOut:
    return _bulk("retried", body, request, user, db)

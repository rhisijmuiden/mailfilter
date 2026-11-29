"""Mail queue from the shell: list, delete and retry delayed (deferred) mail.

Uses the same root helper as the web interface (backend/bin/mf-queuectl), so the
quarantine (Postfix's hold queue) is never touched from here."""
import json
import os
import sys

from . import paths
from .util import CtlError, run

QUEUES = ("all", "deferred", "active", "incoming")


def _helper() -> list[str]:
    if os.environ.get("MF_QUEUE_HELPER"):
        return os.environ["MF_QUEUE_HELPER"].split()
    return [str(paths.source() / "backend/bin/mf-queuectl")]


def _call(*args: str, input: str | None = None) -> str:
    return run([*_helper(), *args], input=input, timeout=600).stdout


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""


def messages(queue="all", domain="", sender="", recipient="") -> list[dict]:
    out = []
    for line in _call("list-queue").splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        rcpts = [r.get("address") or "" for r in m.get("recipients") or []]
        if queue != "all" and m.get("queue_name") != queue:
            continue
        snd = m.get("sender") or ""
        if domain and domain.lower() not in {_domain(snd), *map(_domain, rcpts)}:
            continue
        if sender and sender.lower() not in snd.lower():
            continue
        if recipient and not any(recipient.lower() in r.lower() for r in rcpts):
            continue
        out.append(m)
    return out


def _count(out: str, key: str) -> int:
    try:
        return int(json.loads(out or "{}").get(key, 0))
    except (ValueError, AttributeError):
        return 0


def list_queue(queue="all", domain="", sender="", recipient="") -> dict:
    items = messages(queue, domain, sender, recipient)
    return {"messages": [{"queue_id": m["queue_id"], "queue": m.get("queue_name"), "sender": m.get("sender") or "",
                          "recipients": [r.get("address") for r in m.get("recipients") or []],
                          "reason": next((r.get("delay_reason") for r in m.get("recipients") or [] if r.get("delay_reason")), "")}
                         for m in items], "total": len(items)}


def _confirm(n: int, what: str, yes: bool) -> None:
    if yes:
        return
    if not sys.stdin.isatty():
        raise CtlError("Add --yes to confirm (no terminal to ask on)")
    answer = input(f"{what} {n} message(s)? Type yes to continue: ")
    if answer.strip().lower() != "yes":
        raise CtlError("Cancelled")


def delete(queue="deferred", domain="", sender="", recipient="", yes=False) -> dict:
    whole = queue == "deferred" and not (domain or sender or recipient)
    items = messages(queue, domain, sender, recipient)
    if not items:
        return {"message": "Nothing to delete", "deleted": 0}
    _confirm(len(items), "Delete", yes)
    if whole:
        n = _count(_call("delete-all-deferred"), "deleted")
    else:
        n = _count(_call("delete-queued", input="".join(m["queue_id"] + "\n" for m in items)), "deleted")
    return {"message": f"Deleted {n} message(s) from the mail queue", "deleted": n}


def retry(domain="", sender="", recipient="") -> dict:
    if not (domain or sender or recipient):
        n = _count(_call("flush"), "retried")
    else:
        items = messages("deferred", domain, sender, recipient)
        n = _count(_call("retry", input="".join(m["queue_id"] + "\n" for m in items)), "retried") if items else 0
    return {"message": f"Trying {n} delayed message(s) again now", "retried": n}

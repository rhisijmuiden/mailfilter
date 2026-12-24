"""Mail queue page: list, filters, and bulk delete / retry (incl. "delete all delayed")."""

import json
from pathlib import Path

import pytest

from mailfilter.db import session
from mailfilter.models import AuditLog

from test_trace import msg

FAKE = Path(__file__).parent / "fakes" / "fake-queuectl"


def q(qid, name, sender, rcpts, reason=None, t=1_700_000_000):
    return {"queue_name": name, "queue_id": qid, "arrival_time": t, "message_size": 1234, "sender": sender,
            "recipients": [{"address": r, "delay_reason": reason} for r in rcpts]}


@pytest.fixture
def mailq(tmp_path, monkeypatch, users):
    from mailfilter import settings

    state = tmp_path / "queue.json"
    state.write_text(json.dumps({"hold": ["HLD999"], "messages": {}, "queue": [
        q("DEF001", "deferred", "info@klant.nl", ["a@gmail.com"], "connection timed out", t=1_700_000_100),
        q("DEF002", "deferred", "info@klant.nl", ["b@hotmail.com"], "451 greylisted", t=1_700_000_200),
        q("DEF003", "deferred", "shop@rhis.nl", ["c@gmail.com"], "connection timed out", t=1_700_000_300),
        q("ACT004", "active", "shop@rhis.nl", ["d@gmail.com"], t=1_700_000_400),
    ]}))
    with session() as db:
        db.add_all([
            msg("DEF001", "info@klant.nl", [("a@gmail.com", "deferred", None, "", None)], "deferred", direction="outbound"),
            msg("DEF002", "info@klant.nl", [("b@hotmail.com", "deferred", None, "", None)], "deferred", direction="outbound"),
            msg("DEF003", "shop@rhis.nl", [("c@gmail.com", "deferred", None, "", None)], "deferred", direction="outbound"),
        ])
        db.commit()
    monkeypatch.setenv("FAKE_QUEUE", str(state))
    monkeypatch.setenv("MF_QUEUE_HELPER", str(FAKE))
    settings.get_settings.cache_clear()
    yield state
    settings.get_settings.cache_clear()


def log(state):
    return json.loads(state.read_text()).get("log", [])


def test_list_and_filters(admin, mailq):
    r = admin.get("/api/queue").json()
    assert [i["queue_id"] for i in r["items"]] == ["DEF001", "DEF002", "DEF003", "ACT004"]
    assert r["counts"] == {"deferred": 3, "active": 1} and r["queue_available"]
    assert r["items"][0]["recipients"][0]["delay_reason"] == "connection timed out"
    assert r["items"][0]["direction"] == "outbound" and r["items"][3]["direction"] is None
    assert "klant.nl" in r["domains"] and "gmail.com" in r["domains"]
    ids = lambda path: [i["queue_id"] for i in admin.get(path).json()["items"]]  # noqa: E731
    assert ids("/api/queue?queue=deferred&domain=klant.nl") == ["DEF001", "DEF002"]
    assert ids("/api/queue?recipient=hotmail") == ["DEF002"]
    assert ids("/api/queue?sender=shop@") == ["DEF003", "ACT004"]
    assert ids("/api/queue?q=greylisted") == ["DEF002"]


def test_customer_sees_only_own_domain(customer, mailq):
    r = customer.get("/api/queue").json()
    assert [i["queue_id"] for i in r["items"]] == ["DEF001", "DEF002"]
    assert r["domains"] == ["klant.nl"]


def test_admin_delete_all_deferred_uses_one_postsuper_call(admin, mailq):
    r = admin.post("/api/queue/delete", json={"queue": "deferred", "all_matching": True}).json()
    assert r == {"action": "deleted", "requested": 3, "done": 3}
    assert log(mailq)[-1][0] == "delete-all-deferred"
    assert [i["queue_id"] for i in admin.get("/api/queue").json()["items"]] == ["ACT004"]
    assert json.loads(mailq.read_text())["hold"] == ["HLD999"]  # quarantine untouched
    with session() as db:
        a = db.query(AuditLog).filter_by(action="queue_deleted").one()
        assert a.target == "all deferred" and a.detail["count"] == 3 and a.user_email == "admin@rhis.nl"


def test_delete_matching_filter(admin, mailq):
    r = admin.post("/api/queue/delete", json={"queue": "deferred", "domain": "klant.nl", "all_matching": True}).json()
    assert r["done"] == 2
    assert log(mailq)[-1] == ["delete-queued", ["DEF001", "DEF002"]]
    with session() as db:
        a = db.query(AuditLog).filter_by(action="queue_deleted").one()
        assert a.domain == "klant.nl" and a.detail["queue_ids"] == ["DEF001", "DEF002"]


def test_delete_selected(admin, mailq):
    r = admin.post("/api/queue/delete", json={"ids": ["DEF003", "ACT004", "NOPE00"]}).json()
    assert r["requested"] == 2 and r["done"] == 2
    assert log(mailq)[-1] == ["delete-queued", ["ACT004", "DEF003"]]


def test_customer_cannot_delete_foreign_or_everything(customer, mailq):
    # Foreign IDs are dropped; "all deferred" only covers their own domain.
    r = customer.post("/api/queue/delete", json={"ids": ["DEF003", "DEF001"]}).json()
    assert r["done"] == 1 and log(mailq)[-1] == ["delete-queued", ["DEF001"]]
    r = customer.post("/api/queue/delete", json={"queue": "deferred", "all_matching": True}).json()
    assert r["done"] == 1 and log(mailq)[-1] == ["delete-queued", ["DEF002"]]
    assert {i["queue_id"] for i in json.loads(mailq.read_text())["queue"]} == {"DEF003", "ACT004"}


def test_retry(admin, customer, mailq):
    assert admin.post("/api/queue/retry", json={"all_matching": True}).json()["done"] == 3
    assert log(mailq)[-1][0] == "flush"
    assert customer.post("/api/queue/retry", json={"all_matching": True}).json()["done"] == 2
    assert log(mailq)[-1] == ["retry", ["DEF001", "DEF002"]]
    with session() as db:
        assert db.query(AuditLog).filter_by(action="queue_retried").count() == 2


def test_nothing_selected(admin, mailq):
    assert admin.post("/api/queue/delete", json={}).status_code == 422


def test_queue_unavailable(admin, users, monkeypatch):
    from mailfilter import settings

    monkeypatch.setenv("MF_QUEUE_HELPER", "/nonexistent/helper")
    settings.get_settings.cache_clear()
    try:
        assert admin.get("/api/queue").json()["queue_available"] is False
        assert admin.post("/api/queue/delete", json={"ids": ["DEF001"]}).status_code == 503
    finally:
        settings.get_settings.cache_clear()


def test_customer_shared_inbound_message(customer, admin, mailq):
    """Mail for a customer and another customer: the customer sees only their own
    recipient and delay reason, can retry it, but cannot delete it for everyone."""
    state = json.loads(mailq.read_text())
    state["queue"].append(q("MIX001", "deferred", "x@extern.com", ["a@klant.nl", "secret.person@rhis.nl"],
                            "451 mailbox full"))
    mailq.write_text(json.dumps(state))
    with session() as db:
        db.add(msg("MIX001", "x@extern.com", [("a@klant.nl", "deferred", None, "", None),
                                               ("secret.person@rhis.nl", "deferred", None, "", None)],
                   "deferred", direction="inbound"))
        db.commit()
    items = {i["queue_id"]: i for i in customer.get("/api/queue").json()["items"]}
    assert [r["address"] for r in items["MIX001"]["recipients"]] == ["a@klant.nl"]
    assert "owned" not in items["MIX001"]
    assert customer.get("/api/queue?q=secret.person").json()["items"] == []
    assert customer.post("/api/queue/delete", json={"ids": ["MIX001"]}).json()["done"] == 0
    assert customer.post("/api/queue/retry", json={"ids": ["MIX001"]}).json()["done"] == 1
    assert [r["address"] for r in {i["queue_id"]: i for i in admin.get("/api/queue").json()["items"]}["MIX001"]["recipients"]] \
        == ["a@klant.nl", "secret.person@rhis.nl"]

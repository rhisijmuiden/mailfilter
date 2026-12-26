"""The dashboard's and trace list's numbers against a plain Python reference.

The SQL behind them is tuned for speed (one pass for counts and chart, a set of
visible ids for a customer, grouping on status). This seeds a mixed trace over
two months, with a DST change inside the 30-day window, and checks every count,
chart bucket and list page against the rules written out in Python."""

import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from mailfilter.db import session
from mailfilter.models import Domain, TraceMessage, TraceRecipient, User

# Mid-November: the 30-day window holds the end of summer time (25 October 2026).
NOW = datetime(2026, 11, 15, 12, 34, 56, tzinfo=timezone.utc)
TZ = ZoneInfo("Europe/Amsterdam")
SPAM_EXPLAIN = {"rejected_spam", "rejected_blocklist", "rejected_sender_blocked"}
HOSTED = ["rhis.nl", "klant.nl", "Tweede.nl", "ander.nl"]
CUSTOMER = ["klant.nl", "Tweede.nl"]
STATUSES = ["delivered", "delivered", "delivered", "quarantined", "rejected", "rejected", "deferred", "queued",
            "bounced", "partly_delivered", "expired"]
CATS = ("delivered", "spam", "refused", "delayed", "failed")


class FixedNow(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def _address(rng):
    domain = rng.choice(["klant.nl", "KLANT.nl", "tweede.NL", "ander.nl", "rhis.nl", "gmail.com", "elders.nl"])
    return rng.choice(["info", "jan", "piet", "sales"]) + "@" + domain


def _sender(rng):
    return rng.choice([None, "", "MAILER-DAEMON", "shop@Klant.nl", "a@tweede.nl", "x@ander.nl", "b@rhis.nl",
                       "win@lottery.example", "boss@partner.nl", "Boss@Partner.nl", "odd@klant.nl@evil.example"])


def _dom(address):
    """lower(split_part(address, '@', 2))."""
    if address is None:
        return None
    parts = address.split("@")
    return parts[1].lower() if len(parts) > 1 else ""


def _seed():
    rng = random.Random(20261115)
    msgs = []
    for i in range(700):
        # Distinct first_seen per message, spread over 61 days (plus a few on the edges).
        age = timedelta(seconds=rng.randrange(0, 61 * 86400)) if i > 4 else [timedelta(0), timedelta(days=30),
                                                                              timedelta(days=60), timedelta(hours=24),
                                                                              timedelta(hours=1)][i]
        first = NOW - age - timedelta(microseconds=i + 1)
        rcpts = {_address(rng) for _ in range(rng.choice([0, 1, 1, 1, 2, 3]))}
        status = rng.choice(STATUSES)
        explain = {a: rng.choice([None, "rejected_spam", "rejected_blocklist", "rejected_unknown_user"])
                   if status == "rejected" else None for a in rcpts}
        msgs.append(dict(
            queue_id=f"Q{i:04d}", first_seen=first, last_seen=first + timedelta(minutes=1),
            direction=rng.choice(["inbound", "inbound", "outbound", None]), status=status, sender=_sender(rng),
            spam_action=rng.choice([None, "no action", "reject", "add header"]), client_ip="192.0.2.%d" % (i % 9 + 1),
            rcpts=[(a, "sent" if status == "delivered" else "deferred", explain[a]) for a in sorted(rcpts)],
        ))
    return msgs


def visible(m, own):
    own = {d.lower() for d in own}
    others = {d.lower() for d in HOSTED} - own
    doms = {_dom(a) for a, _, _ in m["rcpts"]}
    return bool(doms & own) or (_dom(m["sender"]) in own and not doms & others)


def category(m):
    if m["status"] == "delivered":
        return "delivered"
    if m["status"] == "quarantined":
        return "spam"
    if m["status"] == "rejected":
        spam = m["spam_action"] == "reject" or any(e in SPAM_EXPLAIN for _, _, e in m["rcpts"])
        return "spam" if spam else "refused"
    if m["status"] in ("deferred", "queued"):
        return "delayed"
    return "failed"


def window(msgs, own, since, until, direction="all"):
    return [m for m in msgs if since <= m["first_seen"] < until and (direction == "all" or m["direction"] == direction)
            and (own is None or visible(m, own))]


def expected_counts(ms):
    c = dict.fromkeys(("total", "inbound", "outbound") + CATS, 0)
    for m in ms:
        c["total"] += 1
        c[category(m)] += 1
        if m["direction"] in ("inbound", "outbound"):
            c[m["direction"]] += 1
    return c


def expected_series(ms, since, unit):
    step = timedelta(hours=1) if unit == "hour" else timedelta(days=1)
    start = since.astimezone(TZ).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    if unit == "day":
        start = start.replace(hour=0)
    end, t, out = NOW.astimezone(TZ).replace(tzinfo=None), start, {}
    while t < end:
        out[t] = dict.fromkeys(CATS, 0)
        t += step
    for m in ms:
        if m["first_seen"] < since:
            continue
        local = m["first_seen"].astimezone(TZ).replace(tzinfo=None, minute=0, second=0, microsecond=0)
        if unit == "day":
            local = local.replace(hour=0)
        if local in out:
            out[local][category(m)] += 1
    return [{"t": t, **v} for t, v in out.items()]


def assert_top(got, counter):
    """Top 8 by count; names in a tie may sort differently per collation."""
    want = counter.most_common()
    assert [g["count"] for g in got] == [n for _, n in want[:8]]
    if got:
        last = got[-1]["count"]
        assert {g["name"] for g in got if g["count"] > last} == {k for k, n in want if n > last}


@pytest.fixture
def numbers(users, monkeypatch):
    monkeypatch.setattr("mailfilter.api.dashboard.datetime", FixedNow)
    monkeypatch.setattr("mailfilter.api.trace.datetime", FixedNow)
    monkeypatch.setattr("mailfilter.api.dashboard.services_down", lambda: [])
    monkeypatch.setattr("mailfilter.api.dashboard.summary", lambda: {})
    msgs = _seed()
    with session() as db:
        db.add_all([Domain(name="Tweede.nl"), Domain(name="ander.nl")])
        db.flush()
        cust = db.query(User).filter_by(email=users["customer"]).one()
        cust.domains = db.query(Domain).filter(Domain.name.in_(CUSTOMER)).all()
        for m in msgs:
            tm = TraceMessage(**{k: v for k, v in m.items() if k != "rcpts"}, symbols={})
            tm.recipients = [TraceRecipient(queue_id=m["queue_id"], address=a, status=s, explain=e)
                             for a, s, e in m["rcpts"]]
            db.add(tm)
        db.commit()
    return msgs


@pytest.mark.parametrize("who", ["admin", "customer"])
@pytest.mark.parametrize("range_", ["24h", "30d"])
@pytest.mark.parametrize("direction", ["all", "inbound", "outbound"])
def test_dashboard_numbers(request, numbers, who, range_, direction):
    own = None if who == "admin" else CUSTOMER
    d = request.getfixturevalue(who).get(f"/api/dashboard?range={range_}&direction={direction}").json()
    span = timedelta(hours=24) if range_ == "24h" else timedelta(days=30)
    unit = "hour" if range_ == "24h" else "day"
    since = NOW - span
    if unit == "hour":
        since = since.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    cur = window(numbers, own, NOW - span, NOW, direction)
    assert d["now"] == expected_counts(cur)
    assert d["previous"] == expected_counts(window(numbers, own, NOW - 2 * span, NOW - span, direction))
    series = [{**b, "t": datetime.fromisoformat(b["t"]).replace(tzinfo=None)} for b in d["series"]]
    assert series == expected_series(cur, since, unit)
    assert_top(d["top_senders"], Counter(m["sender"].lower() for m in cur if m["sender"]))
    assert_top(d["top_domains"], Counter(_dom(a) for m in cur for a, _, _ in m["rcpts"] if _dom(a)))


@pytest.mark.parametrize("who", ["admin", "customer"])
def test_trace_list_and_stats_numbers(request, numbers, who):
    own = None if who == "admin" else CUSTOMER
    client = request.getfixturevalue(who)
    week = window(numbers, own, NOW - timedelta(hours=168), NOW + timedelta(days=1))
    ordered = [m["queue_id"] for m in sorted(week, key=lambda m: m["first_seen"], reverse=True)]
    for offset in (0, 20):
        r = client.get(f"/api/trace?hours=168&limit=20&offset={offset}").json()
        assert r["total"] == len(week)
        assert [m["queue_id"] for m in r["items"]] == ordered[offset:offset + 20]
    problem = [m for m in week if m["status"] in ("bounced", "partly_delivered", "rejected", "deferred")]
    r = client.get("/api/trace?hours=168&status=problem&limit=200").json()
    assert sorted(m["queue_id"] for m in r["items"]) == sorted(m["queue_id"] for m in problem)

    s = client.get("/api/trace/stats?hours=48").json()
    two_days = window(numbers, own, NOW - timedelta(hours=48), NOW + timedelta(days=1))
    assert s["total"] == len(two_days)
    assert s["by_status"] == dict(Counter(m["status"] for m in two_days))

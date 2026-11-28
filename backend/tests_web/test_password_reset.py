"""Forgotten password: a reset link by e-mail, also for a plain user name like "admin"."""
import re

import pytest
from sqlalchemy import select

from mailfilter import mailer
from mailfilter.api import auth
from mailfilter.db import session
from mailfilter.models import User
from mailfilter.security import hash_password

from conftest import Client


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda db, to, subject, text, html=None, **kw: sent.append((to, subject, text)) or "<id>")
    auth.reset_throttle._fails.clear()
    return sent


@pytest.fixture
def plain_admin():
    with session() as db:
        db.add(User(email="admin", name="Admin", role="admin", contact_email="it@example.nl", password_hash=hash_password("old-password-123")))
        db.commit()


def _link(outbox) -> str:
    return re.search(r"reset-password\?token=(\S+)", outbox[-1][2]).group(1)


def test_reset_by_user_name(plain_admin, outbox):
    c = Client()
    assert c.post("/api/auth/forgot", json={"login": "Admin"}).status_code == 204
    assert outbox[0][0] == "it@example.nl"
    token = _link(outbox)
    old = Client().login("admin", "old-password-123")
    assert c.post("/api/auth/reset", json={"token": token, "password": "short"}).status_code == 422
    assert c.post("/api/auth/reset", json={"token": token, "password": "brand-new-password"}).status_code == 204
    assert old.get("/api/auth/me").status_code == 401  # logged out
    Client().login("admin", "brand-new-password")
    # A link works once
    assert c.post("/api/auth/reset", json={"token": token, "password": "another-password-1"}).status_code == 400


def test_reset_by_contact_address_and_unknown_login(plain_admin, outbox):
    c = Client()
    assert c.post("/api/auth/forgot", json={"login": "it@example.nl"}).status_code == 204
    assert len(outbox) == 1
    # Unknown logins get the same answer, and no mail
    assert c.post("/api/auth/forgot", json={"login": "nobody"}).status_code == 204
    assert len(outbox) == 1
    assert c.post("/api/auth/reset", json={"token": "nope.nope", "password": "brand-new-password"}).status_code == 400


def test_forgot_is_throttled(plain_admin, outbox):
    c = Client()
    for _ in range(5):
        assert c.post("/api/auth/forgot", json={"login": "admin"}).status_code == 204
    assert c.post("/api/auth/forgot", json={"login": "admin"}).status_code == 429


def test_contact_email_on_my_account(admin):
    assert admin.patch("/api/auth/me", json={"contact_email": "me@example.nl"}).json()["contact_email"] == "me@example.nl"
    assert admin.patch("/api/auth/me", json={"contact_email": "nope"}).status_code == 422
    assert admin.patch("/api/auth/me", json={"contact_email": ""}).json()["contact_email"] is None
    with session() as db:
        assert db.execute(select(User.contact_email).where(User.email == "admin@rhis.nl")).scalar_one() is None

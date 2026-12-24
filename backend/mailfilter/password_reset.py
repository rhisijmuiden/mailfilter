"""Forgotten password: a signed link by e-mail, valid for one hour and only once.

The link holds the user id, an expiry and a fingerprint of the current password hash,
signed with the server's secret. Setting a new password changes the fingerprint, so a
used (or older) link stops working, and no table is needed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from .models import User
from .settings import get_settings

LINK_SECONDS = 3600


def _sign(payload: bytes) -> str:
    secret = get_settings().app_secret
    if not secret:  # never sign with a known (empty) key
        raise RuntimeError("APP_SECRET is not set")
    key = hashlib.sha256(b"mailfilter-reset:" + secret.encode()).digest()
    return base64.urlsafe_b64encode(hmac.new(key, payload, hashlib.sha256).digest()).decode().rstrip("=")


def _fingerprint(user: User) -> str:
    return hashlib.sha256(f"reset|{user.password_hash}".encode()).hexdigest()[:16]


def make_token(user: User, now: float | None = None) -> str:
    payload = json.dumps({"u": user.id, "e": int(now or time.time()) + LINK_SECONDS, "f": _fingerprint(user)},
                         separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=") + "." + _sign(payload)


def read_token(token: str) -> tuple[int, str] | None:
    """(user id, fingerprint) of a valid, unexpired link."""
    try:
        body, sig = token.split(".", 1)
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        if not hmac.compare_digest(_sign(payload), sig):
            return None
        data = json.loads(payload)
        if data["e"] < time.time():
            return None
        return int(data["u"]), str(data["f"])
    except (ValueError, KeyError, TypeError):
        return None


def matches(user: User, fingerprint: str) -> bool:
    return hmac.compare_digest(_fingerprint(user), fingerprint)


TEXT = {
    "en": ("Reset your Mailfilter password",
           "Hello {name},\n\nSomeone asked to reset the password of the Mailfilter login \"{login}\".\n"
           "Choose a new password here (the link works for one hour, once):\n\n{link}\n\n"
           "Did you not ask for this? Then ignore this message; your password stays as it is.\n"),
    "nl": ("Je Mailfilter-wachtwoord opnieuw instellen",
           "Hallo {name},\n\nEr is gevraagd om het wachtwoord van de Mailfilter-login \"{login}\" opnieuw in te stellen.\n"
           "Kies hier een nieuw wachtwoord (de link werkt een uur, één keer):\n\n{link}\n\n"
           "Heb je dit niet gevraagd? Negeer dit bericht dan; je wachtwoord blijft zoals het is.\n"),
}


def message(user: User, link: str) -> tuple[str, str]:
    subject, body = TEXT.get(user.language, TEXT["en"])
    return subject, body.format(name=user.name or user.email, login=user.email, link=link)

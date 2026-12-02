"""Encryption at rest and log redaction for sensitive student data (FERPA).

Secrets we keep (Google OAuth tokens, the Canvas feed URL, the private calendar-feed token) are
stored encrypted with Fernet (AES-128-CBC + HMAC-SHA256, from the `cryptography` package).

Key: `ENCRYPTION_KEY` (any string; a 32-byte Fernet key is derived from it with SHA-256). Several
comma-separated keys rotate: the first encrypts, all of them decrypt. Without ENCRYPTION_KEY the
key is derived from SECRET_KEY so local development works; set ENCRYPTION_KEY in production.

Values written before encryption existed are plain text without the `enc:v1:` prefix; they are
read as-is and encrypted the next time they're saved (see `encrypt_existing`).
"""
from __future__ import annotations

import base64
import hashlib
import logging
import re

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from .config import get_settings

PREFIX = "enc:v1:"
log = logging.getLogger(__name__)


def _fernet_key(secret: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())


def _cipher() -> MultiFernet:
    s = get_settings()
    secrets = [k.strip() for k in (s.encryption_key or "").split(",") if k.strip()] or ["derived:" + s.secret_key]
    return MultiFernet([Fernet(_fernet_key(k)) for k in secrets])


def encrypt(value: str | None) -> str | None:
    if value is None or value == "" or value.startswith(PREFIX):
        return value
    return PREFIX + _cipher().encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    if not value or not value.startswith(PREFIX):
        return value  # empty, or legacy plain text
    try:
        return _cipher().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        # Wrong/rotated-away key. Never log the value itself.
        log.error("Could not decrypt a stored secret (was ENCRYPTION_KEY changed?)")
        return None


def lookup_hash(value: str) -> str:
    """Stable keyed hash for looking a secret up without storing it in the clear (e.g. feed tokens)."""
    return hashlib.sha256((get_settings().secret_key + ":" + value).encode()).hexdigest()


class EncryptedText(TypeDecorator):
    """A Text column that is encrypted in the database and plain in Python."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt(value)

    def process_result_value(self, value, dialect):
        return decrypt(value)


class EncryptedFloat(TypeDecorator):
    """A number (e.g. a grade) stored encrypted. Sorting/filtering by it in SQL isn't possible, by design."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else encrypt(repr(float(value)))

    def process_result_value(self, value, dialect):
        v = decrypt(value)
        try:
            return None if v is None else float(v)
        except ValueError:
            return None


def encrypt_existing(engine) -> int:
    """One-time upgrade: encrypt plain-text secrets left from before encryption. Returns rows changed."""
    from sqlalchemy import text

    changed = 0
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT id, google_access_token, google_refresh_token, canvas_feed_url, calendar_token, calendar_token_enc FROM users")
        ).mappings().all()
        for r in rows:
            updates: dict[str, str | None] = {}
            for col in ("google_access_token", "google_refresh_token", "canvas_feed_url"):
                v = r[col]
                if v and not v.startswith(PREFIX):
                    updates[col] = encrypt(v)
            # The old plain calendar_token column moves to calendar_token_enc + a lookup hash.
            if r["calendar_token"] and not r["calendar_token_enc"]:
                updates["calendar_token_enc"] = encrypt(r["calendar_token"])
                updates["calendar_token_hash"] = lookup_hash(r["calendar_token"])
                updates["calendar_token"] = None
            if updates:
                sets = ", ".join(f"{k} = :{k}" for k in updates)
                conn.execute(text(f"UPDATE users SET {sets} WHERE id = :id"), {**updates, "id": r["id"]})
                changed += 1
    return changed


# ---------------------------------------------------------------- logs

_REDACTIONS = [
    (re.compile(r"(/api/calendars/feed/)[^/\s\"?]+"), r"\1***"),  # private calendar feed token in a path
    (re.compile(r"((?:^|[?&\s])(?:code|state|token|access_token|refresh_token|key)=)[^&\s\"]+", re.I), r"\1***"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "***jwt***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.I), r"\1***"),
    (re.compile(r"/feeds/calendars/[^\s\"]+"), "/feeds/calendars/***"),  # Canvas feed URLs carry a token
]


def redact(text: str) -> str:
    for pat, rep in _REDACTIONS:
        text = pat.sub(rep, text)
    return text


class RedactFilter(logging.Filter):
    """Strips tokens, OAuth codes and feed secrets from every log line (including uvicorn's access log)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


def install_log_redaction() -> None:
    f = RedactFilter()
    for name in ("", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi"):
        lg = logging.getLogger(name)
        if not any(isinstance(x, RedactFilter) for x in lg.filters):
            lg.addFilter(f)
        for h in lg.handlers:
            if not any(isinstance(x, RedactFilter) for x in h.filters):
                h.addFilter(f)

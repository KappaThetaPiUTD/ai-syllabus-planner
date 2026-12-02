"""Encryption at rest and log redaction."""
import logging

from sqlalchemy import text

from app import security
from app.database import engine
from app.models import User


def test_encrypt_round_trip_and_prefix():
    c = security.encrypt("ya29.secret-token")
    assert c.startswith(security.PREFIX) and "ya29" not in c
    assert security.decrypt(c) == "ya29.secret-token"


def test_none_empty_and_legacy_plain_text_pass_through():
    assert security.encrypt(None) is None
    assert security.encrypt("") == ""
    assert security.decrypt("legacy-plain") == "legacy-plain"
    once = security.encrypt("x")
    assert security.encrypt(once) == once  # never double-encrypted


def test_key_rotation(monkeypatch):
    settings = security.get_settings()
    old = security.encrypt("rotate-me")
    monkeypatch.setattr(settings, "encryption_key", "new-key," + settings.encryption_key)
    assert security.decrypt(old) == "rotate-me"  # old key still decrypts
    monkeypatch.setattr(settings, "encryption_key", "unrelated-key")
    assert security.decrypt(old) is None  # wrong key: no crash, no leak


def test_tokens_are_ciphertext_in_the_database(client, headers, db):
    user = db.query(User).order_by(User.id.desc()).first()
    user.google_access_token = "ya29.plain-access"
    user.canvas_feed_url = "https://school.instructure.com/feeds/calendars/user_abc123.ics"
    db.commit()
    raw = db.execute(text("SELECT google_access_token, canvas_feed_url FROM users WHERE id = :i"), {"i": user.id}).one()
    assert all(v.startswith(security.PREFIX) for v in raw)
    assert "ya29" not in raw[0] and "user_abc123" not in raw[1]
    db.expire_all()
    assert db.get(User, user.id).google_access_token == "ya29.plain-access"


def test_existing_plain_text_secrets_get_encrypted(client, headers, db):
    uid = db.query(User).order_by(User.id.desc()).first().id
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET google_refresh_token = 'plain-refresh', calendar_token = 'legacy-feed-token-123456789', "
                 "calendar_token_enc = NULL, calendar_token_hash = NULL WHERE id = :i"),
            {"i": uid},
        )
    assert security.encrypt_existing(engine) >= 1
    raw = db.execute(text("SELECT google_refresh_token, calendar_token, calendar_token_enc, calendar_token_hash FROM users WHERE id = :i"), {"i": uid}).one()
    assert raw[0].startswith(security.PREFIX)
    assert raw[1] is None and raw[2].startswith(security.PREFIX)
    assert raw[3] == security.lookup_hash("legacy-feed-token-123456789")
    # the old feed link keeps working
    assert client.get("/api/calendars/feed/legacy-feed-token-123456789.ics").status_code == 200


def test_log_redaction():
    r = security.redact
    assert "abc" not in r('GET /api/calendars/feed/abcdefghijklmnopqrstuvwxyz.ics HTTP/1.1')
    assert r("/api/google/callback?code=4/0Abc&state=xyz") == "/api/google/callback?code=***&state=***"
    assert "eyJ" not in r("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghijklmnop")
    assert r("Authorization: Bearer abc.def") == "Authorization: Bearer ***"
    assert "user_9" not in r("https://x.instructure.com/feeds/calendars/user_9abc.ics")


def test_redact_filter_rewrites_records(caplog):
    logger = logging.getLogger("redaction-test")
    logger.addFilter(security.RedactFilter())
    with caplog.at_level(logging.INFO, logger="redaction-test"):
        logger.info('"%s %s"', "GET", "/api/calendars/feed/supersecrettoken1234567890.ics")
    assert "supersecret" not in caplog.text and "***" in caplog.text


def test_reset_email_is_not_logged(client, headers, caplog):
    me = client.get("/api/auth/me", headers=headers).json()
    with caplog.at_level(logging.DEBUG):
        client.post("/api/auth/forgot", json={"email": me["email"]})
    assert "reset-password?token" not in caplog.text and me["email"] not in caplog.text

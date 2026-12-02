"""Test setup: a throwaway SQLite database, AI and email turned off, a fixed encryption key.

Environment variables are set before the app is imported because settings and the database
engine are created at import time. Real values in backend/.env are overridden.
"""
from __future__ import annotations

import io
import os
import tempfile
import uuid
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="syllabus-planner-tests-"))
os.environ.update(
    DATABASE_URL=f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    UPLOAD_DIR=str(_TMP / "uploads"),
    SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256",
    ENCRYPTION_KEY="test-encryption-key",
    GEMINI_API_KEY="",
    GROQ_API_KEY="",
    ANTHROPIC_API_KEY="",
    SMTP_USER="",
    SMTP_PASSWORD="",
    GOOGLE_CLIENT_ID="",
    GOOGLE_CLIENT_SECRET="",
    FRONTEND_URL="http://localhost:3000",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
import app.auth as _auth  # noqa: E402

# Password hashing is deliberately slow in production (200k PBKDF2 rounds). Each hash stores its own
# round count, so tests can use far fewer without changing how verification works.
_auth.ITERATIONS = 1_000

SAMPLE_PDF = Path(__file__).resolve().parents[2] / "sample" / "CS3345_syllabus.pdf"


@pytest.fixture(scope="session")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def headers(client: TestClient) -> dict[str, str]:
    """A brand-new student for each test, so tests never share data or daily limits."""
    email = f"student-{uuid.uuid4().hex[:10]}@example.test"
    r = client.post("/api/auth/signup", json={"email": email, "password": "secret12", "name": "Test Student"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def course_id(client: TestClient, headers: dict[str, str]) -> int:
    r = client.post("/api/courses", headers=headers, json={"code": "CS 3345", "school": "UT Dallas"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def blank_pdf(pages: int = 1, password: str | None = None) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(612, 792)
    if password:
        w.encrypt(password)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()

"""Upload checks, limits, syllabus detection, past/calendar filtering and automatic course setup."""
from datetime import date

import pytest

from app.config import get_settings
from app.services.extractor import is_calendar_only

from .conftest import SAMPLE_PDF, blank_pdf


def up(client, headers, course_id, name, data, ctype="application/pdf"):
    form = {"course_id": str(course_id)} if course_id else {}
    return client.post("/api/syllabi", headers=headers, data=form, files={"file": (name, data, ctype)})


@pytest.mark.parametrize(
    "name,data,status,needle",
    [
        ("empty.pdf", b"", 400, "empty"),
        ("fake.pdf", b"hello, not a pdf", 400, "real PDF"),
        ("damaged.pdf", b"%PDF-1.4\n garbage", 400, "damaged"),
        ("notes.docx", b"x", 400, "PDF"),
    ],
)
def test_bad_files_are_refused(client, headers, course_id, name, data, status, needle):
    r = up(client, headers, course_id, name, data)
    assert r.status_code == status and needle in r.json()["detail"]


def test_password_protected_and_too_many_pages(client, headers, course_id):
    assert "password" in up(client, headers, course_id, "l.pdf", blank_pdf(1, "pw")).json()["detail"]
    assert "61 pages" in up(client, headers, course_id, "h.pdf", blank_pdf(61)).json()["detail"]


def test_over_size_limit(client, headers, course_id):
    big = b"%PDF-1.4\n" + b"0" * (get_settings().max_upload_mb * 1024 * 1024 + 10)
    assert up(client, headers, course_id, "big.pdf", big).status_code == 413


def test_daily_upload_limit(client, headers, course_id, monkeypatch):
    monkeypatch.setattr(get_settings(), "uploads_per_day", 3)
    codes = [up(client, headers, course_id, f"t{i}.txt", b"x", "text/plain").status_code for i in range(5)]
    assert codes[:3] == [200, 200, 200] and 429 in codes


def test_non_syllabus_rejected_then_read_anyway(client, headers, course_id):
    sid = up(client, headers, course_id, "recipe.txt", b"Cookies. Mix butter and sugar. Bake 12 minutes.", "text/plain").json()["id"]
    s = client.get(f"/api/syllabi/{sid}", headers=headers).json()
    assert s["status"] == "rejected" and s["error"]
    client.post(f"/api/syllabi/{sid}/reprocess?force=true", headers=headers)
    assert client.get(f"/api/syllabi/{sid}", headers=headers).json()["status"] == "review"


def test_sample_syllabus_keeps_only_future_work(client, headers, course_id):
    sid = up(client, headers, course_id, "CS3345.pdf", SAMPLE_PDF.read_bytes()).json()["id"]
    s = client.get(f"/api/syllabi/{sid}", headers=headers).json()
    assert s["status"] == "review"
    # past work is kept for the calendar, but not as a deadline
    assert all(e["due_date"] >= date.today().isoformat() for e in s["events"] if e["listing"] == "deadline")
    assert all(e["listing"] != "deadline" for e in s["events"] if e["due_date"] < date.today().isoformat())


def test_past_and_calendar_dates_stay_off_the_deadlines(client, headers, course_id):
    y = date.today().year
    txt = f"""CS 1000 Syllabus, Spring {y + 1}. Instructor: Dr. Lee. Grading: exams 50%, homework 50%.
Homework 1 due January 20, {y - 1}
Homework 2 due February 3, {y + 1}
Exam 1 on February 17, {y + 1}
Spring Break March 9, {y + 1}
Last day of classes April 30, {y + 1}
Last day to drop March 25, {y + 1}
""".encode()
    sid = up(client, headers, course_id, "cs1000.txt", txt, "text/plain").json()["id"]
    s = client.get(f"/api/syllabi/{sid}", headers=headers).json()
    where = {e["title"].split(" due")[0].split(" on")[0]: e["listing"] for e in s["events"]}
    assert where["Homework 2"] == "deadline" and where["Exam 1"] == "deadline"
    assert where["Homework 1"] == "earlier"
    # (the no-AI reader skips school dates; when the AI finds them they're marked "calendar")
    school = [t for t in where if any(w in t.lower() for w in ("break", "last day", "drop"))]
    assert all(where[t] == "calendar" for t in school)
    assert "1 item dated before you uploaded this syllabus is on your calendar" in s["summary"]
    # confirming with only the deadlines picked keeps the calendar dates too
    ids = [e["id"] for e in s["events"] if e["listing"] == "deadline"]
    client.post(f"/api/syllabi/{sid}/confirm", headers=headers, json={"event_ids": ids})
    cal = client.get(f"/api/events?course_id={course_id}&confirmed=true", headers=headers).json()
    assert len(cal) == len(where)
    listed = client.get("/api/events?deadlines=true", headers=headers).json()
    assert sorted(e["title"].split(" ")[0] for e in listed) == ["Exam", "Homework"]


def test_course_is_created_from_the_syllabus_and_merged(client, headers):
    y = date.today().year
    txt = f"""BIOL 2311 Introduction to Biology. Spring {y + 1}. Instructor: Dr. Maya Chen (mchen@school.edu).
Grading: exams 60%, labs 40%.
Lab 1 report due February 5, {y + 1}.
Exam 1 on March 3, {y + 1}.""".encode()
    assert up(client, headers, None, "bio.txt", txt, "text/plain").status_code == 200
    bio = [c for c in client.get("/api/courses", headers=headers).json() if c["code"] == "BIOL 2311"]
    assert len(bio) == 1
    assert bio[0]["instructor"] == "Dr. Maya Chen" and bio[0]["instructor_email"] == "mchen@school.edu"
    assert bio[0]["semester"] == f"Spring {y + 1}" and not bio[0]["auto_created"] and bio[0]["event_count"] == 2
    up(client, headers, None, "bio2.txt", txt.replace(b"Exam 1", b"Exam One"), "text/plain")
    assert len([c for c in client.get("/api/courses", headers=headers).json() if c["code"] == "BIOL 2311"]) == 1


@pytest.mark.parametrize("title", ["Last day of classes", "No Class - Thanksgiving", "Spring Break", "Add/Drop deadline", "Census day", "Office hours"])
def test_calendar_only_titles(title):
    assert is_calendar_only(title)


@pytest.mark.parametrize("title", ["Final exam (last day of class)", "Essay due before Thanksgiving break", "Problem set on dropout layers", "Homework 3"])
def test_real_work_is_kept(title):
    assert not is_calendar_only(title)

"""Deadlines, calendar feed, Canvas import, password reset and misc endpoints."""
from datetime import date, timedelta

from app.auth import create_reset_token
from app.models import User
from app.routers import calendars as calmod


def test_course_fields_and_grading(client, headers, course_id):
    c = client.get(f"/api/courses/{course_id}", headers=headers).json()
    assert c["school"] == "UT Dallas" and c["grading"] == []


def test_past_exams_auto_checked_but_not_homework(client, headers, course_id):
    past = (date.today() - timedelta(days=3)).isoformat()
    ex = client.post("/api/events", headers=headers, json={"course_id": course_id, "title": "Old exam", "type": "exam", "due_date": past}).json()
    hw = client.post("/api/events", headers=headers, json={"course_id": course_id, "title": "Old hw", "type": "homework", "due_date": past}).json()
    evs = {e["id"]: e for e in client.get("/api/events", headers=headers).json()}
    assert evs[ex["id"]]["completed"] and not evs[hw["id"]]["completed"]
    client.patch(f"/api/events/{ex['id']}", headers=headers, json={"completed": False})
    evs = {e["id"]: e for e in client.get("/api/events", headers=headers).json()}
    assert not evs[ex["id"]]["completed"]  # stays unticked once the student decides
    assert client.get("/api/events/stats", headers=headers).json()["overdue"] == 2


def test_calendar_feed(client, headers, course_id):
    client.post("/api/events", headers=headers, json={"course_id": course_id, "title": "Quiz, 1; part", "type": "quiz", "due_date": "2099-01-05"})
    cal = client.get("/api/calendars", headers=headers).json()
    assert cal["webcal_url"].startswith("webcal://")
    r = client.get(cal["feed_url"].split("testserver", 1)[1])
    assert r.status_code == 200 and r.text.startswith("BEGIN:VCALENDAR") and "Quiz\\, 1\\; part" in r.text
    assert all(len(line.encode()) <= 75 for line in r.text.split("\r\n"))
    assert client.get("/api/calendars/feed/nope-nope-nope-nope-nope-nope.ics").status_code == 404
    new = client.post("/api/calendars/feed/reset", headers=headers).json()
    assert new["feed_url"] != cal["feed_url"]
    assert client.get(cal["feed_url"].split("testserver", 1)[1]).status_code == 404  # old link cut off


FEED = "\r\n".join([
    "BEGIN:VCALENDAR", "VERSION:2.0",
    "BEGIN:VEVENT", "UID:event-assignment-101", "DTSTART:20991010T045900Z", "SUMMARY:Homework 4 [CS 3345.001 - Data Structures]", "END:VEVENT",
    "BEGIN:VEVENT", "UID:event-assignment-102", "DTSTART;VALUE=DATE:20991020", "SUMMARY:Midterm Exam [MATH 2418.002 - Linear Algebra]", "END:VEVENT",
    "BEGIN:VEVENT", "UID:event-calendar-event-55", "DTSTART:20991011T150000Z", "SUMMARY:Lecture [CS 3345.001 - Data Structures]", "END:VEVENT",
    "BEGIN:VEVENT", "UID:event-assignment-9", "DTSTART;VALUE=DATE:20200101", "SUMMARY:Old homework [CS 3345.001 - Data Structures]", "END:VEVENT",
    "END:VCALENDAR", "",
])


def test_canvas_import_is_idempotent(client, headers, course_id, db):
    user = db.query(User).order_by(User.id.desc()).first()
    res = calmod._import(user, db, FEED)
    # the old homework comes in as calendar-only ("earlier"); the lecture is skipped
    assert res["created"] == 3 and res["courses_created"] == 1 and res["skipped"] == 1
    res2 = calmod._import(user, db, FEED)
    assert res2["created"] == 0 and res2["updated"] == 3
    old = client.get("/api/events", headers=headers).json()
    assert {e["title"]: e["listing"] for e in old}["Old homework"] == "earlier"
    listed = client.get("/api/events?deadlines=true", headers=headers).json()
    assert "Old homework" not in {e["title"] for e in listed}
    assert client.get("/api/events/stats", headers=headers).json()["overdue"] == 0


def test_canvas_link_checks(client, headers):
    assert client.post("/api/calendars/canvas", headers=headers, json={"feed_url": "https://127.0.0.1/feeds/calendars/x.ics"}).status_code == 400
    assert client.post("/api/calendars/canvas", headers=headers, json={"feed_url": "https://example.com/other.ics"}).status_code == 400


def test_password_reset_is_single_use(client, headers, db):
    email = client.get("/api/auth/me", headers=headers).json()["email"]
    assert client.post("/api/auth/forgot", json={"email": email}).json()["ok"]
    tok = create_reset_token(db.query(User).filter(User.email == email).one())
    assert client.post("/api/auth/reset", json={"token": tok, "password": "newpass99"}).status_code == 200
    assert client.post("/api/auth/reset", json={"token": tok, "password": "again999"}).status_code == 400
    assert client.post("/api/auth/login", json={"email": email, "password": "newpass99"}).status_code == 200


def test_study_sheet_needs_ai_and_assistant_answers(client, headers, course_id):
    ev = client.post("/api/events", headers=headers, json={"course_id": course_id, "title": "Exam", "type": "exam", "due_date": "2099-01-01"}).json()
    assert client.post(f"/api/events/{ev['id']}/study-sheet", headers=headers).status_code == 400
    r = client.post("/api/assistant/ask", headers=headers, json={"question": "When are my exams?"})
    assert r.status_code == 200 and r.json()["answer"]


def test_health(client):
    h = client.get("/api/health").json()
    assert {"email_configured", "limits", "google_redirect_ok"} <= h.keys()

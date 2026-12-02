"""Phase 6 endpoints: Canvas reconciliation, changes from announcements, flashcards from notes."""
import logging
from datetime import timedelta

import pytest

from app.ai import FakeProvider, set_provider
from app.models import Event, StudyItem, User
from app.routers.calendars import _import
from app.services.insights import local_today

TODAY = local_today()


def iso(n):
    return (TODAY + timedelta(days=n)).isoformat()


def ics_day(n):
    return (TODAY + timedelta(days=n)).strftime("%Y%m%d")


def feed(*items):
    body = "".join(
        f"BEGIN:VEVENT\nUID:event-assignment-{uid}\nDTSTART;VALUE=DATE:{ics_day(n)}\nSUMMARY:{title} [CS 3345]\nEND:VEVENT\n" for uid, title, n in items
    )
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{body}END:VCALENDAR\n"


@pytest.fixture
def me(client, headers, db):
    return db.get(User, client.get("/api/auth/me", headers=headers).json()["id"])


@pytest.fixture
def fake():
    p = FakeProvider()
    old = set_provider(p)
    yield p
    set_provider(old)


def add(client, headers, cid, title, typ, n):
    r = client.post("/api/events", headers=headers, json={"course_id": cid, "title": title, "type": typ, "due_date": iso(n)})
    return r.json()["id"]


def pending(client, headers):
    return client.get("/api/changes", headers=headers).json()["changes"]


# ---------------------------------------------------------------- Canvas vs syllabus

def test_canvas_sync_proposes_and_merges(client, headers, course_id, me, db):
    hw = add(client, headers, course_id, "Homework 6", "homework", 3)
    mid = add(client, headers, course_id, "Midterm 2", "exam", 10)
    add(client, headers, course_id, "Final project", "project", 30)
    r = _import(me, db, feed((1, "HW6", 3), (2, "Midterm 2", 11), (3, "Reading quiz 4", 5)))
    # "HW6" on the same date is clearly "Homework 6": merged without asking. The midterm's date differs.
    assert r["created"] == 3 and r["merged"] == 1 and r["to_check"] == 1

    titles = [e["title"] for e in client.get("/api/events", headers=headers).json()]
    assert titles.count("Homework 6") == 1 and "HW6" not in titles
    db.expire_all()
    assert db.get(Event, hw).external_uid == "canvas:event-assignment-1"

    props = {p["kind"]: p for p in pending(client, headers)}
    assert set(props) == {"date"}
    date_p = props["date"]
    assert date_p["event_id"] == mid and date_p["new_value"] == iso(11) and {o["key"] for o in date_p["options"]} == {"use_canvas", "use_syllabus", "keep_both"}

    rec = client.post("/api/reconcile", headers=headers).json()
    assert rec["to_check"] == 1  # not proposed twice
    assert [x["title"] for x in rec["canvas_only"]] == ["Reading quiz 4"] and [x["title"] for x in rec["syllabus_only"]] == ["Final project"]

    # keep the syllabus date for the midterm
    out = client.post(f"/api/changes/{date_p['id']}", headers=headers, json={"option": "use_syllabus"}).json()
    assert out["status"] == "done" and out["options"] == []
    assert client.post(f"/api/changes/{date_p['id']}", headers=headers, json={"option": "use_syllabus"}).status_code == 409
    assert pending(client, headers) == []

    # next sync: Canvas never silently changes a syllabus date; the same date isn't asked again
    db.expire_all()
    r = _import(me, db, feed((1, "HW6", 3), (2, "Midterm 2", 11), (3, "Reading quiz 4", 5)))
    assert r["to_check"] == 0
    db.expire_all()
    assert db.get(Event, mid).due_date.isoformat() == iso(10)

    # ...but a *new* Canvas date is
    r = _import(me, db, feed((1, "HW6", 4), (2, "Midterm 2", 11), (3, "Reading quiz 4", 5)))
    p = pending(client, headers)
    assert r["to_check"] == 1 and p[0]["event_id"] == hw and p[0]["new_value"] == iso(4)
    client.post(f"/api/changes/{p[0]['id']}", headers=headers, json={"option": "use_canvas"})
    db.expire_all()
    assert db.get(Event, hw).due_date.isoformat() == iso(4)


def test_unsure_duplicate_is_asked_then_merged(client, headers, course_id, me, db):
    q = add(client, headers, course_id, "Quiz 3", "quiz", 5)
    r = _import(me, db, feed((9, "Chapter 5 quiz 3 review", 5)))  # same date, but the titles only partly agree
    assert r["merged"] == 0 and r["to_check"] == 1
    p = pending(client, headers)[0]
    assert p["kind"] == "duplicate" and p["event_id"] == q
    assert client.post(f"/api/changes/{p['id']}", headers=headers, json={"option": "explode"}).status_code == 422
    client.post(f"/api/changes/{p['id']}", headers=headers, json={"option": "merge"})
    titles = [e["title"] for e in client.get("/api/events", headers=headers).json()]
    assert titles == ["Quiz 3"]


def test_keep_both_is_not_asked_again(client, headers, course_id, me, db):
    add(client, headers, course_id, "Quiz 3", "quiz", 5)
    _import(me, db, feed((9, "Chapter 5 quiz 3 review", 5)))
    p = pending(client, headers)[0]
    client.post(f"/api/changes/{p['id']}", headers=headers, json={"option": "keep_both"})
    assert client.post("/api/reconcile", headers=headers).json()["to_check"] == 0


def test_syllabus_confirm_merges_canvas_copies(client, headers, course_id, me, db):
    """Canvas first, syllabus second: confirming the syllabus folds the Canvas copies in."""
    _import(me, db, feed((1, "HW11", 3)))
    syl = Event(course_id=course_id, title="HW 11", type="homework", due_date=TODAY + timedelta(days=3), confirmed=False)
    from app.models import Syllabus
    s = Syllabus(course_id=course_id, filename="s.pdf", stored_path="x", status="review")
    db.add(s)
    db.flush()
    syl.syllabus_id = s.id
    db.add(syl)
    db.commit()
    assert len(client.get("/api/events?deadlines=true", headers=headers).json()) == 2
    client.post(f"/api/syllabi/{s.id}/confirm", headers=headers, json={"event_ids": None})
    rows = client.get("/api/events?deadlines=true", headers=headers).json()
    assert [e["title"] for e in rows] == ["HW 11"] and rows[0]["external_uid"]


def test_earlier_item_can_be_moved_to_deadlines(client, headers, course_id, me, db):
    _import(me, db, feed((5, "Homework 1", -10), (6, "Homework 2", 4), (7, "Spring Break", 8)))
    stats = client.get("/api/events/stats", headers=headers).json()
    assert stats["overdue"] == 0 and stats["total"] == 1
    where = {e["title"]: e["listing"] for e in client.get("/api/events", headers=headers).json()}
    assert where == {"Homework 1": "earlier", "Homework 2": "deadline", "Spring Break": "calendar"}
    old = next(e for e in client.get("/api/events", headers=headers).json() if e["title"] == "Homework 1")
    assert old["listing"] == "earlier"
    # the student never turned it in: it goes to the deadlines and shows as overdue
    assert client.patch(f"/api/events/{old['id']}", headers=headers, json={"listing": "deadline"}).json()["listing"] == "deadline"
    assert client.get("/api/events/stats", headers=headers).json()["overdue"] == 1
    assert client.patch(f"/api/events/{old['id']}", headers=headers, json={"listing": "nope"}).status_code == 422


# ---------------------------------------------------------------- announcements

MSG = "Reminder: Midterm 2 has been moved to {d}. Homework 6 is cancelled. Thanks!"


def test_announcement_with_rules(client, headers, course_id, fake):
    fake._available = False
    mid = add(client, headers, course_id, "Midterm 2", "exam", 10)
    hw = add(client, headers, course_id, "Homework 6", "homework", 3)
    new_day = TODAY + timedelta(days=12)
    text = MSG.format(d=f"{new_day:%B} {new_day.day}")
    r = client.post("/api/changes/detect", headers=headers, json={"text": text}).json()
    assert r["method"] == "rules" and r["found"] == 2
    by_kind = {c["kind"]: c for c in r["changes"]}
    assert by_kind["date"]["event_id"] == mid and by_kind["date"]["new_value"] == new_day.isoformat()
    assert by_kind["date"]["evidence"].startswith("Reminder: Midterm 2 has been moved")
    assert by_kind["cancelled"]["event_id"] == hw

    # nothing changed until confirmed
    assert client.get("/api/events", headers=headers).json()[-1]["due_date"] in (iso(10), iso(3))
    again = client.post("/api/changes/detect", headers=headers, json={"text": text}).json()
    assert again["changes"] == [] and again["already_known"] == 2

    client.post(f"/api/changes/{by_kind['date']['id']}", headers=headers, json={"option": "apply"})
    client.post(f"/api/changes/{by_kind['cancelled']['id']}", headers=headers, json={"option": "apply"})
    events = {e["id"]: e for e in client.get("/api/events", headers=headers).json()}
    assert events[mid]["due_date"] == new_day.isoformat() and hw not in events


def test_announcement_with_model_new_item_and_grounding(client, headers, course_id, fake):
    day = TODAY + timedelta(days=6)
    text = f"Heads up CS 3345: there will be a pop quiz on {day:%b} {day.day} covering heaps."
    fake.json_answer = {"changes": [
        {"kind": "new_item", "course": "CS 3345", "item": "Pop quiz", "item_type": "quiz", "new_date": day.isoformat(), "new_time": "",
         "new_weight": "", "new_location": "", "evidence": f"there will be a pop quiz on {day:%b} {day.day}", "confidence": 0.9},
        {"kind": "new_item", "course": "CS 3345", "item": "Lab 9", "item_type": "lab", "new_date": iso(20), "new_time": "",
         "new_weight": "", "new_location": "", "evidence": "Lab 9 is due later", "confidence": 0.9},
    ]}
    r = client.post("/api/changes/detect", headers=headers, json={"text": text, "course_id": course_id}).json()
    assert r["found"] == 1 and len(r["unconfirmed"]) == 1 and r["method"] == "fake"
    c = r["changes"][0]
    assert c["kind"] == "new_item" and c["course_id"] == course_id
    out = client.post(f"/api/changes/{c['id']}", headers=headers, json={"option": "apply"}).json()
    ev = next(e for e in client.get("/api/events", headers=headers).json() if e["id"] == out["event_id"])
    assert ev["title"] == "Pop quiz" and ev["type"] == "quiz" and ev["confirmed"]


def test_time_change_lists_and_applies(client, headers, course_id, fake):
    hw = add(client, headers, course_id, "Homework 6", "homework", 3)
    text = "Note: Homework 6 is now due at 5:00 PM instead of midnight."
    fake.json_answer = {"changes": [{"kind": "time_change", "course": "", "item": "Homework 6", "item_type": "", "new_date": "", "new_time": "17:00",
                                     "new_weight": "", "new_location": "", "evidence": "Homework 6 is now due at 5:00 PM", "confidence": 0.95}]}
    c = client.post("/api/changes/detect", headers=headers, json={"text": text}).json()["changes"][0]
    assert c["options"][0]["label"] == "Change to 5 PM" and "5 PM" in c["message"]
    listed = client.get("/api/changes", headers=headers)
    assert listed.status_code == 200 and listed.json()["changes"][0]["id"] == c["id"]
    client.post(f"/api/changes/{c['id']}", headers=headers, json={"option": "apply"})
    ev = next(e for e in client.get("/api/events", headers=headers).json() if e["id"] == hw)
    assert ev["due_time"].startswith("17:00")


def test_announcement_text_is_not_stored_or_logged(client, headers, course_id, fake, caplog, db):
    fake._available = False
    add(client, headers, course_id, "Midterm 2", "exam", 10)
    secret = "SECRET-PHRASE-1234 is in this message about nothing in particular at all."
    with caplog.at_level(logging.DEBUG):
        client.post("/api/changes/detect", headers=headers, json={"text": secret})
    assert "SECRET-PHRASE" not in caplog.text


def test_changes_are_private(client, headers, course_id, fake):
    fake._available = False
    add(client, headers, course_id, "Midterm 2", "exam", 10)
    d = TODAY + timedelta(days=12)
    c = client.post("/api/changes/detect", headers=headers, json={"text": MSG.format(d=f"{d:%B} {d.day}")}).json()["changes"][0]
    other = client.post("/api/auth/signup", json={"email": "other-changes@example.test", "password": "secret12", "name": "B"}).json()["access_token"]
    oh = {"Authorization": f"Bearer {other}"}
    assert client.post(f"/api/changes/{c['id']}", headers=oh, json={"option": "apply"}).status_code == 404
    assert client.get("/api/changes", headers=oh).json()["changes"] == []
    assert client.post("/api/changes/detect", headers=oh, json={"text": "something long enough", "course_id": course_id}).status_code == 404


# ---------------------------------------------------------------- flashcards from notes

NOTES = "AVL trees keep the heights of the two child subtrees of any node within one. After an insert, one rotation restores balance."


def test_materials_from_pasted_notes_and_review(client, headers, course_id, fake, db):
    exam = add(client, headers, course_id, "Midterm 2", "exam", 10)
    topic = client.post("/api/topics", headers=headers, json={"event_id": exam, "names": ["AVL trees"]}).json()["topics"][0]
    fake.json_answer = {
        "flashcards": [{"front": "AVL balance rule?", "back": "Heights differ by at most one.", "topic": "AVL trees", "source": "the heights of the two child subtrees of any node within one"}],
        "questions": [{"question": "What restores balance?", "choices": ["A rotation", "A rehash"], "answer": "A rotation", "explanation": "", "topic": "", "source": "one rotation restores balance"},
                      {"question": "Invented", "choices": [], "answer": "x", "explanation": "", "topic": "", "source": "not in the notes at all, nope"}],
        "new_topics": ["Rotations"],
    }
    r = client.post(f"/api/events/{exam}/materials", headers=headers, data={"text": NOTES}).json()
    assert len(r["items"]) == 2 and r["dropped"] == 1 and r["suggested_topics"] == ["Rotations"]
    card = r["items"][0]
    assert card["kind"] == "card" and card["topic_id"] == topic["id"] and card["due"]
    assert NOTES not in fake.calls[0]["system"] and "AVL trees" in fake.calls[0]["user"]

    rev = client.post(f"/api/materials/{card['id']}/review", headers=headers, json={"grade": "good"}).json()
    assert not rev["due"] and rev["reviews"] == 1
    t = client.get(f"/api/topics?event_id={exam}", headers=headers).json()["topics"][0]
    assert t["studied"] and t["reviews"] == 1  # the card's topic counts as reviewed
    client.post(f"/api/materials/{card['id']}/review", headers=headers, json={"grade": "good"})
    assert client.get(f"/api/topics?event_id={exam}", headers=headers).json()["topics"][0]["reviews"] == 1  # once a day

    lst = client.get(f"/api/events/{exam}/materials", headers=headers).json()
    assert len(lst["items"]) == 2 and lst["due_cards"] == 0
    assert client.delete(f"/api/materials/{card['id']}", headers=headers).json() == {"ok": True}
    # deleting the exam keeps the cards
    client.delete(f"/api/events/{exam}", headers=headers)
    db.expire_all()
    assert db.query(StudyItem).filter(StudyItem.course_id == course_id).count() == 1


def test_materials_input_checks(client, headers, course_id, fake):
    exam = add(client, headers, course_id, "Midterm 2", "exam", 10)
    assert client.post(f"/api/events/{exam}/materials", headers=headers, data={"text": "too short"}).status_code == 400
    r = client.post(f"/api/events/{exam}/materials", headers=headers, files={"file": ("notes.docx", b"xx", "application/octet-stream")})
    assert r.status_code == 400
    fake._available = False
    assert client.post(f"/api/events/{exam}/materials", headers=headers, data={"text": NOTES}).status_code == 400
    fake._available = True
    r = client.post(f"/api/events/{exam}/materials", headers=headers, files={"file": ("notes.txt", NOTES.encode(), "text/plain")})
    assert r.status_code == 200
    other = client.post("/api/auth/signup", json={"email": "other-cards@example.test", "password": "secret12", "name": "B"}).json()["access_token"]
    assert client.get(f"/api/events/{exam}/materials", headers={"Authorization": f"Bearer {other}"}).status_code == 404

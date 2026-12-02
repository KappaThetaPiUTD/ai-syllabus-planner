"""Phase 5 endpoints: time answers + pace, availability + schedule, topics + reviews."""
from datetime import datetime, timedelta

import pytest

from app.models import Event
from app.services import busy, planner
from app.services.insights import local_today

from .test_insights_api import add


@pytest.fixture(autouse=True)
def evening_clock(monkeypatch):
    """Pin 'now' to 8am today so whole evenings are still free, whatever time the tests run."""
    monkeypatch.setattr(planner, "local_now", lambda: datetime.combine(local_today(), datetime.min.time()).replace(hour=8))
    yield
    busy.set_sources([busy.NoBusy()])


def hours_for(client, headers, event_id):
    return next(t for t in client.get("/api/insights/tasks", headers=headers).json()["tasks"] if t["id"] == event_id)["hours"]


# ---------------------------------------------------------------- pace

def test_time_answers_teach_the_estimates(client, headers, course_id):
    pace = client.get("/api/pace", headers=headers).json()
    assert pace["answers"] == 0 and all(t["multiplier"] == 1.0 for t in pace["types"])

    todo = add(client, headers, course_id, "HW 9", "homework", 6, weight="3%")
    before = hours_for(client, headers, todo)
    for i in range(3):
        e = add(client, headers, course_id, f"HW {i}", "homework", -7 + i, weight="3%")
        assert client.post(f"/api/events/{e}/time", headers=headers, json={"hours": 8}).status_code == 400  # not done yet
        client.patch(f"/api/events/{e}", headers=headers, json={"completed": True})
        r = client.post(f"/api/events/{e}/time", headers=headers, json={"hours": 8}).json()
        assert r["estimated_hours"] == 4.0  # default homework at its reference weight
    assert r["samples"] == 3 and 1.7 < r["multiplier"] < 2
    assert hours_for(client, headers, todo) == pytest.approx(before * r["multiplier"], abs=0.01)

    # answering again corrects instead of adding
    client.post(f"/api/events/{e}/time", headers=headers, json={"hours": 4}).json()
    pace = {t["type"]: t for t in client.get("/api/pace", headers=headers).json()["types"]}
    assert pace["homework"]["samples"] == 3 and pace["homework"]["multiplier"] < r["multiplier"]
    assert 1 < pace["exam"]["multiplier"] < pace["homework"]["multiplier"]  # overall pace moves other types a little

    assert client.delete("/api/pace", headers=headers).json()["answers"] == 0
    assert hours_for(client, headers, todo) == before
    assert client.post(f"/api/events/{e}/time", headers=headers, json={"hours": 0}).status_code == 422


# ---------------------------------------------------------------- availability and schedule

def test_availability_defaults_and_validation(client, headers):
    a = client.get("/api/availability", headers=headers).json()
    assert a["default"] and a["hours_per_week"] == 15
    r = client.put("/api/availability", headers=headers, json={"blocks": [{"weekday": 0, "start": "18:00", "end": "17:00"}]})
    assert r.status_code == 422
    a = client.put("/api/availability", headers=headers, json={"blocks": [{"weekday": d, "start": "09:00", "end": "11:30"} for d in range(7)]}).json()
    assert not a["default"] and a["hours_per_week"] == 17.5 and a["blocks"][0] == {"weekday": 0, "start": "09:00", "end": "11:30"}
    assert client.put("/api/availability", headers=headers, json={"blocks": []}).json()["default"]


def test_schedule_places_work_and_reports_shortfalls(client, headers, course_id):
    client.put("/api/availability", headers=headers, json={"blocks": [{"weekday": d, "start": "19:00", "end": "21:00"} for d in range(7)]})
    hw = add(client, headers, course_id, "Problem set 5", "homework", 3, est_hours=3)
    big = add(client, headers, course_id, "Final project", "project", 2, est_hours=20)
    s = client.get("/api/schedule?days=7", headers=headers).json()
    assert s["free_hours"] == 14 and not s["default_availability"] and s["busy_sources"] == ["none"]
    work = [b for b in s["blocks"] if b["kind"] == "work"]
    assert work[0]["event_id"] == big and work[0]["start"] == "19:00"  # earliest deadline first
    assert {b["event_id"] for b in work} == {hw, big}
    short = {x["event_id"]: x["hours_short"] for x in s["shortfalls"]}
    assert short[big] > 15  # 20h of project can't fit in 2 evenings


def test_busy_times_plug_in(client, headers, course_id):
    client.put("/api/availability", headers=headers, json={"blocks": [{"weekday": d, "start": "19:00", "end": "21:00"} for d in range(7)]})
    add(client, headers, course_id, "Problem set 5", "homework", 5, est_hours=1)
    today = local_today()
    busy.set_sources([busy.StaticBusy([(datetime.combine(today, datetime.min.time()).replace(hour=18), datetime.combine(today, datetime.min.time()).replace(hour=22))])])
    s = client.get("/api/schedule?days=3", headers=headers).json()
    assert s["busy_sources"] == ["static"] and s["free_hours"] == 4
    assert all(b["day"] != today.isoformat() for b in s["blocks"])


def test_a_broken_busy_source_does_not_break_the_schedule(client, headers):
    class Broken:
        name = "broken"

        def busy(self, user, start, end):
            raise RuntimeError("token expired")

    busy.set_sources([busy.NoBusy(), Broken()])
    s = client.get("/api/schedule?days=2", headers=headers).json()
    assert s["busy_sources"] == ["none"]


# ---------------------------------------------------------------- topics

def test_topics_from_exam_and_spaced_reviews(client, headers, course_id, db):
    exam = add(client, headers, course_id, "Midterm 2", "exam", 14)
    ev = db.get(Event, exam)
    ev.description = "Covers: binary search trees, AVL trees; heaps. Hashing"
    db.commit()
    names = client.get(f"/api/events/{exam}/topics/suggest", headers=headers).json()["names"]
    assert names == ["binary search trees", "AVL trees", "heaps", "Hashing"]
    topics = client.post("/api/topics", headers=headers, json={"event_id": exam, "names": names + ["heaps"]}).json()["topics"]
    assert len(topics) == 4 and all(t["due"] and not t["studied"] for t in topics)
    assert client.get(f"/api/events/{exam}/topics/suggest", headers=headers).json()["names"] == []

    t = client.post(f"/api/topics/{topics[0]['id']}/review", headers=headers, json={"grade": "good"}).json()
    assert t["studied"] and t["stability_days"] == 2.0 and not t["due"]
    assert t["next_review"] == (local_today() + timedelta(days=1)).isoformat()
    assert t["recall_on_exam_if_planned"] >= 0.9 and t["recall_on_exam_if_stopped"] < 0.01
    assert client.post(f"/api/topics/{topics[0]['id']}/review", headers=headers, json={"grade": "meh"}).status_code == 422

    due = client.get("/api/topics?due=true", headers=headers).json()["topics"]
    assert len(due) == 3

    # reviews show up in the schedule, batched per exam and day, before the exam
    s = client.get("/api/schedule?days=14", headers=headers).json()
    rev = [b for b in s["blocks"] if b["kind"] == "review"]
    assert rev and all(b["day"] < ev.due_date.isoformat() for b in rev)
    assert any("Midterm 2" in b["title"] for b in rev)

    # deleting the exam keeps the topics
    client.delete(f"/api/events/{exam}", headers=headers)
    assert len(client.get("/api/topics", headers=headers).json()["topics"]) == 4


def test_course_topics_and_privacy(client, headers, course_id):
    t = client.post("/api/topics", headers=headers, json={"course_id": course_id, "names": ["Lagrange multipliers"]}).json()["topics"][0]
    assert client.patch(f"/api/topics/{t['id']}", headers=headers, json={"name": "Lagrange"}).json()["name"] == "Lagrange"
    assert client.post("/api/topics", headers=headers, json={"names": ["x"]}).status_code == 422

    other = client.post("/api/auth/signup", json={"email": "someone-else-topics@example.test", "password": "secret12", "name": "B"}).json()["access_token"]
    oh = {"Authorization": f"Bearer {other}"}
    assert client.post(f"/api/topics/{t['id']}/review", headers=oh, json={"grade": "good"}).status_code == 404
    assert client.delete(f"/api/topics/{t['id']}", headers=oh).status_code == 404
    assert client.post("/api/topics", headers=oh, json={"course_id": course_id, "names": ["x"]}).status_code == 404
    assert client.get("/api/topics", headers=oh).json()["topics"] == []
    assert client.delete(f"/api/topics/{t['id']}", headers=headers).json() == {"ok": True}

"""Extraction accuracy passes (recall check, second pass, repeats, grounding, re-uploads) and the
anonymous admin dashboard with its loss functions."""
import math
from datetime import date, datetime, timedelta

import pytest

from app.ai import FakeProvider, coverage, set_provider
from app.ai.extraction import SECOND_PASS, extract_syllabus
from app.config import get_settings
from app.models import Metric, TimeLog, User
from app.services import metrics

# A schedule grid flattened the way pypdf flattens it (the real failure: the first read only
# found the three exams).
GRID = """MATH 2415 Syllabus Fall 2026
Grading: 3 x 15% Midterm Exams, 30% Final Exam, 20% Quizzes
Exam 1: September 18, Friday 7:00pm
Course Schedule
Sep 1st 6
Sec 12.4
3rd 7
Sec 12.5, HW2 due
11th 12
PS3 - Q3
14th 13
PS3 - Q3
17th 15
Exam I Review, HW4 due
18th 16
PS4 & Exam 1
Final Exam: Time TBA
"""


def ev(title, d, src="", conf=0.95, typ="homework"):
    f = lambda v, c=conf: {"value": v, "confidence": c}
    return {"title": f(title), "type": f(typ), "date": f(d), "time": f(""), "weight": f(""), "description": "", "source_text": src}


FIRST = {"is_syllabus": True, "not_syllabus_reason": "", "course": {}, "grading": {}, "summary": "Calculus.",
         "events": [ev("Exam 1", "2026-09-18", "Exam 1: September 18, Friday 7:00pm", typ="exam"),
                    ev("Final Exam", "", "Final Exam: Time TBA", typ="exam")]}
SECOND = {"events": [ev("HW2", "2026-09-03", "3rd 7 Sec 12.5, HW2 due"),
                     ev("HW4", "2026-09-17", "Exam I Review, HW4 due"),
                     ev("Quiz 3", "2026-09-11", "PS3 - Q3", typ="quiz"),
                     ev("Quiz 3", "2026-09-14", "PS3 - Q3", typ="quiz"),       # same quiz, Monday section
                     ev("HW 9", "2026-10-22", "HW9 due Oct 22", conf=0.9)]}  # not in the text: ungrounded


@pytest.fixture
def two_pass():
    p = FakeProvider(lambda system, user: SECOND if system == SECOND_PASS else FIRST)
    old = set_provider(p)
    yield p
    set_provider(old)


def test_anchors_read_the_grid():
    assert coverage.anchors(GRID) == {("exam", 1), ("homework", 2), ("homework", 4), ("quiz", 3)}
    assert coverage.anchors("quizzes 2 points, section 2.5, Lab 3.1, q3 = x") == set()
    assert coverage.grounded("PS3 – Q3", "11th 12\nPS3 - Q3")
    assert not coverage.grounded("HW9 due Oct 22", GRID)


def test_second_pass_finds_what_the_first_missed(two_pass):
    out = extract_syllabus(GRID, None, date(2026, 8, 20), provider=two_pass)
    titles = sorted(e.title for e in out.result.events)
    assert titles == ["Exam 1", "HW 9", "HW2", "HW4", "Quiz 3"]  # the quiz once, not twice
    q = out.quality
    assert q["second_pass"] and q["recall_first"] == 0.25 and q["recall_final"] == 1.0
    assert q["repeats_merged"] == 1 and q["ungrounded"] == 1
    quiz = next(e for e in out.result.events if e.title == "Quiz 3")
    assert quiz.due_date == date(2026, 9, 11) and "Mon, Sep 14" in quiz.description
    hw9 = next(e for e in out.result.events if e.title == "HW 9")
    assert hw9.confidence <= 0.6 and hw9.source_text == ""  # not in the syllabus: to the review queue
    assert "No date yet for Final Exam" in out.result.summary
    # exactly two model calls, and the cached answer includes the second pass
    assert [c["system"] == SECOND_PASS for c in two_pass.calls] == [False, True]
    again = extract_syllabus(GRID, None, date(2026, 8, 20), cached=out.raw, provider=two_pass)
    assert len(two_pass.calls) == 2 and len(again.result.events) == 5


def test_old_cache_gets_the_accuracy_passes(two_pass):
    old = {"version": 2, "provider": "gemini", "data": FIRST}
    out = extract_syllabus(GRID, None, date(2026, 8, 20), cached=old, provider=two_pass)
    assert out.quality["second_pass"] and len(out.result.events) == 5 and out.raw["version"] == 3


def test_review_page_data_includes_earlier_items_and_reupload_is_not_duplicated(client, headers, course_id, two_pass):
    files = {"file": ("m.txt", GRID.encode(), "text/plain")}
    sid = client.post("/api/syllabi", headers=headers, data={"course_id": course_id}, files=files).json()["id"]
    s = client.get(f"/api/syllabi/{sid}", headers=headers).json()
    assert len(s["events"]) == 5  # all found items are returned, whatever their listing
    client.post(f"/api/syllabi/{sid}/confirm", headers=headers, json={"event_ids": None})
    # the same syllabus again (a new file name, so no cache): nothing is added twice
    files = {"file": ("m2.txt", (GRID + " ").encode(), "text/plain")}
    sid2 = client.post("/api/syllabi", headers=headers, data={"course_id": course_id}, files=files).json()["id"]
    s2 = client.get(f"/api/syllabi/{sid2}", headers=headers).json()
    assert s2["events"] == [] and "already in your planner" in s2["summary"]


def test_metrics_store_no_student_data(client, headers, course_id, two_pass, db):
    files = {"file": ("m.txt", GRID.encode(), "text/plain")}
    client.post("/api/syllabi", headers=headers, data={"course_id": course_id}, files=files)
    rows = db.query(Metric).all()
    assert "extraction" in {m.kind for m in rows}  # (ai_call is recorded by the real provider, not the fake)
    blob = " ".join(f"{m.source} {m.data}" for m in rows)
    for secret in ("MATH 2415", "HW2", "Quiz", "September", "@"):
        assert secret not in blob


def test_admin_endpoint_needs_admin(client, headers, monkeypatch):
    assert client.get("/api/admin/metrics", headers=headers).status_code == 403
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["is_admin"] is False
    monkeypatch.setattr(get_settings(), "admin_emails", me["email"].upper())
    assert client.get("/api/auth/me", headers=headers).json()["is_admin"] is True
    body = client.get("/api/admin/metrics?days=30", headers=headers).json()
    assert {"extraction", "pace", "grades", "agent", "ai_calls", "changes", "materials"} <= body.keys()


def test_classification_losses():
    perfect = metrics.classification_losses([(1.0, 1), (0.0, 0)])
    assert perfect["brier"] == 0 and perfect["ece"] == 0 and perfect["log_loss"] < 1e-5
    coin = metrics.classification_losses([(0.5, 1), (0.5, 0)])
    assert coin["brier"] == 0.25 and math.isclose(coin["log_loss"], math.log(2), abs_tol=1e-4)
    over = metrics.classification_losses([(0.9, 0)] * 9 + [(0.9, 1)])  # confident and mostly wrong
    assert over["ece"] == 0.8


def test_pace_model_beats_baseline_for_a_slow_student(db):
    """Three students who always take twice the estimate: the calibrated model, predicting each
    answer only from earlier ones, must beat the uncalibrated estimate."""
    t0 = datetime(2026, 9, 1)
    for k in range(3):
        u = User(email=f"pace{k}-{t0.timestamp()}@example.test", name="", password_hash="x")
        db.add(u)
        db.flush()
        for i in range(8):
            db.add(TimeLog(user_id=u.id, task_type="homework", estimated_hours=3.0, actual_hours=6.0, created_at=t0 + timedelta(days=i)))
    db.commit()
    p = metrics.pace_losses(db)
    assert p["students"] >= 3 and p["rmse_log_model"] < p["rmse_log_baseline"] and p["improvement"] > 0.3

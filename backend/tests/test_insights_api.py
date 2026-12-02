"""/api/insights endpoints, using the database -> quant bridge."""
from datetime import timedelta

from app.models import Course
from app.services.insights import local_today


def add(client, headers, course_id, title, typ, days, weight="", est_hours=None):
    body = {"course_id": course_id, "title": title, "type": typ, "due_date": (local_today() + timedelta(days=days)).isoformat(), "weight": weight}
    if est_hours is not None:
        body["est_hours"] = est_hours
    r = client.post("/api/events", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_empty_student(client, headers):
    load = client.get("/api/insights/load", headers=headers).json()
    assert len(load["weeks"]) == 1 and load["weeks"][0]["heat"] == 0
    assert client.get("/api/insights/crunch", headers=headers).json() == {"crunches": []}
    assert client.get("/api/insights/priorities", headers=headers).json() == {"priorities": []}


def test_weights_from_grading_breakdown_and_crunch(client, headers, course_id, db):
    c = db.get(Course, course_id)
    c.grading = '[{"category": "Exams", "weight": "50%"}, {"category": "Homework", "weight": "50%"}]'
    db.commit()
    e1 = add(client, headers, course_id, "Exam 1", "exam", 10)
    e2 = add(client, headers, course_id, "Exam 2", "exam", 12)
    h1 = add(client, headers, course_id, "Homework 1", "homework", 3, est_hours=2)
    r1 = add(client, headers, course_id, "Read chapter 4", "reading", 1)

    est = {t["id"]: t for t in client.get("/api/insights/tasks", headers=headers).json()["tasks"]}
    assert est[e1]["weight"] == 25.0 and est[e1]["weight_source"] == "category" and est[e1]["category"] == "Exams"
    assert est[h1]["weight"] == 50.0 and est[h1]["hours"] == 2 and est[h1]["hours_source"] == "student"
    assert est[r1]["weight"] == 0 and est[r1]["weight_source"] == "ungraded"
    assert est[e1]["start_by"] is not None

    crunch = client.get("/api/insights/crunch", headers=headers).json()["crunches"]
    assert len(crunch) == 1 and {t["id"] for t in crunch[0]["tasks"]} == {e1, e2}

    pri = client.get("/api/insights/priorities?limit=2", headers=headers).json()["priorities"]
    assert pri[0]["task_id"] == h1  # 50% for 2 hours beats everything

    weeks = client.get("/api/insights/load", headers=headers).json()["weeks"]
    assert max(w["heat"] for w in weeks) == 100 and all(0 <= w["heat"] <= 100 for w in weeks)


def test_est_hours_validation_and_stats_weeks(client, headers, course_id):
    bad = client.post("/api/events", headers=headers, json={"course_id": course_id, "title": "x", "type": "homework", "due_date": "2099-01-01", "est_hours": -1})
    assert bad.status_code == 422
    eid = add(client, headers, course_id, "HW", "homework", 2)
    assert client.patch(f"/api/events/{eid}", headers=headers, json={"est_hours": 3.5}).json()["est_hours"] == 3.5
    weeks = client.get("/api/events/stats", headers=headers).json()["weeks"]
    assert weeks and {"week_start", "load", "heat", "hours", "count", "exams"} <= weeks[0].keys()


def test_insights_require_login(client):
    assert client.get("/api/insights/load").status_code == 401

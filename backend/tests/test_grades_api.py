"""Grade storage + /grades endpoints."""
from datetime import timedelta

from sqlalchemy import text

from app.models import Course
from app.services.insights import local_today


def seed_course(client, headers, db, grading):
    cid = client.post("/api/courses", headers=headers, json={"code": "MATH 2418"}).json()["id"]
    c = db.get(Course, cid)
    c.grading = grading
    db.commit()
    return cid


def test_categories_seeded_from_syllabus_and_current_grade(client, headers, db):
    cid = seed_course(client, headers, db, '[{"category": "Homework", "weight": "40%"}, {"category": "Exams", "weight": "60%"}]')
    g = client.get(f"/api/courses/{cid}/grades", headers=headers).json()
    assert [(c["name"], c["weight"]) for c in g["categories"]] == [("Homework", 40.0), ("Exams", 60.0)]
    assert g["current"] is None
    hw, ex = g["categories"][0]["id"], g["categories"][1]["id"]
    for score in (9, 8):
        client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": hw, "title": "HW", "score": score, "max_score": 10})
    client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": ex, "title": "Exam 1", "score": 70})
    g = client.get(f"/api/courses/{cid}/grades", headers=headers).json()
    assert g["current"] == (40 * 85 + 60 * 70) / 100


def test_deadlines_count_as_remaining_work_and_what_if(client, headers, db):
    cid = seed_course(client, headers, db, '[{"category": "Exams", "weight": "100%"}]')
    ex = client.get(f"/api/courses/{cid}/grades", headers=headers).json()["categories"][0]["id"]
    client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": ex, "title": "Exam 1", "score": 80})
    due = (local_today() + timedelta(days=20)).isoformat()
    client.post("/api/events", headers=headers, json={"course_id": cid, "title": "Exam 2", "type": "exam", "due_date": due})
    g = client.get(f"/api/courses/{cid}/grades", headers=headers).json()
    assert g["categories"][0]["remaining_deadlines"] == 1 and g["categories"][0]["remaining"] == 1
    w = client.get(f"/api/courses/{cid}/grades/what-if?target=90", headers=headers).json()
    assert w["reachable"] and abs(w["required"] - 100) < 0.05  # (80 + x) / 2 = 90


def test_forecast_endpoint(client, headers, db):
    cid = seed_course(client, headers, db, '[{"category": "Exams", "weight": "100%"}]')
    ex = client.get(f"/api/courses/{cid}/grades", headers=headers).json()["categories"][0]["id"]
    client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": ex, "title": "Exam 1", "score": 95})
    client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": ex, "title": "Exam 2", "score": None})
    f = client.get(f"/api/courses/{cid}/grades/forecast", headers=headers).json()
    assert not f["deterministic"] and abs(sum(f["letters"].values()) - 1) < 1e-3  # each rounded to 4 decimals and f["p10"] <= f["p50"] <= f["p90"]
    assert f == client.get(f"/api/courses/{cid}/grades/forecast", headers=headers).json()  # seeded


def test_edit_categories_drop_lowest_and_missing_weights(client, headers, db):
    cid = seed_course(client, headers, db, "[]")
    g = client.put(
        f"/api/courses/{cid}/grades/categories", headers=headers,
        json=[{"name": "Quizzes", "weight": 50, "drop_lowest": 1}, {"name": "Project", "weight": None}],
    ).json()
    assert [c["weight_used"] for c in g["categories"]] == [50, 50] and any("no weight" in w for w in g["warnings"])
    qz = g["categories"][0]["id"]
    for s in (40, 100, 90):
        client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": qz, "title": "Quiz", "score": s})
    g = client.get(f"/api/courses/{cid}/grades", headers=headers).json()
    assert g["categories"][0]["percent"] == 95.0  # 40 dropped
    # removing a category keeps its grades, uncategorized
    g = client.put(f"/api/courses/{cid}/grades/categories", headers=headers, json=[{"name": "Project", "weight": 100}]).json()
    assert len(g["categories"]) == 1 and all(e["category_id"] is None for e in g["entries"])


def test_scores_are_encrypted_and_validated(client, headers, db):
    cid = seed_course(client, headers, db, "[]")
    e = client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"title": "Quiz", "score": 87.5}).json()
    raw = db.execute(text("SELECT score FROM grade_entries WHERE id = :i"), {"i": e["id"]}).scalar_one()
    assert raw.startswith("enc:v1:") and "87.5" not in raw
    assert client.patch(f"/api/grades/entries/{e['id']}", headers=headers, json={"score": 90}).json()["score"] == 90
    assert client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"title": "x", "score": -1}).status_code == 422
    assert client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"title": "x", "category_id": 999999}).status_code == 400


def test_grades_are_private_to_their_owner(client, headers, db):
    cid = seed_course(client, headers, db, "[]")
    e = client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"title": "Quiz", "score": 50}).json()
    other = client.post("/api/auth/signup", json={"email": "other-grades@example.test", "password": "secret12"}).json()["access_token"]
    oh = {"Authorization": f"Bearer {other}"}
    assert client.get(f"/api/courses/{cid}/grades", headers=oh).status_code == 404
    assert client.patch(f"/api/grades/entries/{e['id']}", headers=oh, json={"score": 100}).status_code == 404
    assert client.delete(f"/api/grades/entries/{e['id']}", headers=oh).status_code == 404


def test_deleting_a_deadline_keeps_its_grade(client, headers, db):
    cid = seed_course(client, headers, db, "[]")
    ev = client.post("/api/events", headers=headers, json={"course_id": cid, "title": "Quiz 1", "type": "quiz", "due_date": "2099-01-01"}).json()
    e = client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"title": "Quiz 1", "score": 9, "max_score": 10, "event_id": ev["id"]}).json()
    client.delete(f"/api/events/{ev['id']}", headers=headers)
    [entry] = client.get(f"/api/courses/{cid}/grades", headers=headers).json()["entries"]
    assert entry["id"] == e["id"] and entry["event_id"] is None and entry["score"] == 9


PHYS = ('[{"category": "Exams", "weight": "75%"}, {"category": "Online homework", "weight": "15%"}, '
        '{"category": "Project", "weight": "9%"}, {"category": "Attendance", "weight": "1%"}, '
        '{"category": "Pretest and Posttest completion", "weight": "2% Bonus"}]')


def test_bonus_category_is_on_top_of_100_percent(client, headers, db):
    """The real PHYS 2325 breakdown: 75 + 15 + 9 + 1 = 100, plus a 2% bonus. No warning, and the
    bonus adds points instead of shrinking everything to /102."""
    cid = seed_course(client, headers, db, PHYS)
    g = client.get(f"/api/courses/{cid}/grades", headers=headers).json()
    assert g["warnings"] == [] and g["weights_total"] == 100
    cats = {c["name"]: c for c in g["categories"]}
    assert cats["Pretest and Posttest completion"]["bonus"] and not cats["Exams"]["bonus"]
    for name in ("Exams", "Online homework", "Project", "Attendance"):
        client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": cats[name]["id"], "title": "x", "score": 90})
    assert client.get(f"/api/courses/{cid}/grades", headers=headers).json()["current"] == 90
    client.post(f"/api/courses/{cid}/grades/entries", headers=headers,
                json={"category_id": cats["Pretest and Posttest completion"]["id"], "title": "Pretest", "score": 100})
    assert client.get(f"/api/courses/{cid}/grades", headers=headers).json()["current"] == 92


def test_categories_are_copied_once_and_old_copies_are_folded(client, headers, db):
    from app.models import GradingCategory
    from app.services.grades import tidy_categories

    cid = seed_course(client, headers, db, PHYS)
    client.get(f"/api/courses/{cid}/grades", headers=headers)
    client.get(f"/api/courses/{cid}/grades/forecast", headers=headers)
    assert db.query(GradingCategory).filter_by(course_id=cid).count() == 5
    # copies left by the old race, one holding a grade
    first = db.query(GradingCategory).filter_by(course_id=cid, name="Exams").one()
    dup = GradingCategory(course_id=cid, name="Exams", weight=75.0, position=first.position)
    db.add(dup)
    db.commit()
    client.post(f"/api/courses/{cid}/grades/entries", headers=headers, json={"category_id": dup.id, "title": "Exam 1", "score": 80})
    tidy_categories()
    db.expire_all()
    g = client.get(f"/api/courses/{cid}/grades", headers=headers).json()
    assert len(g["categories"]) == 5 and g["warnings"] == []
    assert [e["category_id"] for e in g["entries"]] == [first.id]

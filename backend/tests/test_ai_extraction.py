"""ai.schema, ai.checks, ai.extraction (with a fake LLM), the review queue and the eval set."""
import copy
import json
import logging
import uuid
from datetime import date

import pytest

from app.ai import FakeProvider, set_provider
from app.ai.checks import check
from app.ai.eval import load_cases, score
from app.ai.extraction import extract_syllabus
from app.ai.provider import QuotaError
from app.ai.schema import Extraction
from app.services.extractor import NotASyllabus

CASES = {c.name: c for c in load_cases()}
REF = date(2026, 12, 1)


@pytest.fixture
def fake():
    """Install a FakeProvider for one test, then put the real one back."""
    p = FakeProvider()
    old = set_provider(p)
    yield p
    set_provider(old)


# ---------------------------------------------------------------- schema validation

def test_schema_coerces_small_slips():
    ex = Extraction.model_validate(
        {
            "course": {"code": {"value": " CS 1 ", "confidence": "0.9"}, "name": "Bare value", "school": {"value": None, "confidence": 1.7}},
            "grading": {"categories": [{"name": "Exams", "weight": 40, "drop_lowest": "1", "confidence": float("nan")}, {"name": "", "weight": "5%"}]},
            "events": [{"title": {"value": "Lab", "confidence": 0.9}, "type": {"value": "seminar", "confidence": 0.9}}, "junk"],
        }
    )
    assert ex.course.code.value == "CS 1" and ex.course.code.confidence == 0.9
    assert ex.course.name.value == "Bare value" and ex.course.name.confidence == 0.5
    assert ex.course.school.value == "" and ex.course.school.confidence == 1.0
    [cat] = ex.grading.categories
    assert (cat.weight, cat.drop_lowest, cat.confidence) == ("40", 1, 0.0)
    [ev] = ex.events
    assert ev.type.value == "other" and ev.type.confidence <= 0.5  # unknown type -> other, less sure


def test_old_cached_format_still_parses():
    v1 = {
        "is_syllabus": True, "course": {"code": "CS 3345", "name": "DS"}, "summary": "s",
        "grading": [{"category": "Exams", "weight": "50%"}],
        "events": [{"title": "Exam 1", "type": "exam", "date": "2027-02-01", "time": "", "weight": "25%", "description": "", "source_text": "", "confidence": 0.8}],
    }
    ex = Extraction.model_validate(v1)
    assert ex.grading.categories[0].name == "Exams" and ex.events[0].date.confidence == 0.8


# ---------------------------------------------------------------- checks

def ext(categories=(), events=(), letters=()):
    return Extraction.model_validate({"grading": {"categories": list(categories), "letter_scale": list(letters)}, "events": list(events)})


def ev(title, typ, d, weight=""):
    return {"title": {"value": title, "confidence": 1}, "type": {"value": typ, "confidence": 1}, "date": {"value": d, "confidence": 1}, "weight": {"value": weight, "confidence": 1}}


def codes(ex):
    return {a.code for a in check(ex)[0]}


def test_weights_must_add_to_about_100():
    assert codes(ext([{"name": "A", "weight": "60%"}, {"name": "B", "weight": "40%"}])) == set()
    assert codes(ext([{"name": "A", "weight": "60%"}, {"name": "B", "weight": "41%"}])) == set()  # within 2 points
    a, total = check(ext([{"name": "A", "weight": "50%"}, {"name": "B", "weight": "40%"}]))
    assert {x.code for x in a} == {"weights_sum"} and total == 90


def test_missing_weights_and_no_room_left():
    assert codes(ext([{"name": "A", "weight": "70%"}, {"name": "Participation", "weight": ""}])) == {"missing_weight"}
    assert codes(ext([{"name": "A", "weight": "100%"}, {"name": "B", "weight": ""}])) == {"missing_weight", "weights_sum"}
    assert codes(ext([])) == set() and check(ext([]))[1] is None


def test_zero_weight_and_duplicates():
    assert codes(ext([{"name": "Exams", "weight": "100%"}, {"name": "Bonus", "weight": "0%"}])) == set()
    assert "duplicate_category" in codes(ext([{"name": "Quizzes", "weight": "50%"}, {"name": "quizzes", "weight": "50%"}]))


def test_item_over_category_uses_the_best_fitting_category():
    cats = [{"name": "Midterm", "weight": "20%"}, {"name": "Final Exam", "weight": "30%"}, {"name": "Homework", "weight": "50%"}]
    assert "item_over_category" not in codes(ext(cats, [ev("Final", "exam", "2027-05-01", "30%")]))  # fits "Final Exam"
    assert "item_over_category" in codes(ext(cats, [ev("Big exam", "exam", "2027-05-01", "45%")]))
    assert "items_over_100" in codes(ext([], [ev("A", "exam", "2027-05-01", "60%"), ev("B", "exam", "2027-05-02", "60%")]))


def test_dates_and_letter_scale():
    evs = [ev("A", "quiz", "2027-02-01"), ev("B", "quiz", "2027-02-08"), ev("C", "quiz", "2025-02-15"), ev("D", "quiz", "not a date")]
    c = codes(ext([], evs))
    assert {"date_outlier", "bad_date"} <= c
    assert "letter_scale" in codes(ext(letters=[{"letter": "A", "min": 80}, {"letter": "B", "min": 90}]))
    assert "letter_scale" not in codes(ext(letters=[{"letter": "A", "min": 90}, {"letter": "B", "min": 80}]))


# ---------------------------------------------------------------- extraction with a mocked LLM

@pytest.mark.parametrize("name", sorted(CASES))
def test_eval_set_scores_from_recorded_answers(name, fake):
    case = CASES[name]
    assert case.recorded is not None, "run: python -m app.ai.eval --live --record"
    fake.json_answer = case.recorded
    res = extract_syllabus(case.text, None, REF)
    s = score(res.extraction, case.expected)
    assert s.f1 >= 0.9 and s.course >= 0.8 and s.categories >= 0.8 and s.anomalies == 1.0, s.misses
    assert not s.unexpected_anomalies
    assert fake.calls and "<syllabus>" in fake.calls[0]["user"]  # text-only upload sends the text


def test_scorer_penalizes_wrong_and_extra_items():
    case = CASES["chem1311"]
    data = copy.deepcopy(case.recorded)
    data["events"][0]["date"]["value"] = "2027-01-21"  # wrong date
    data["events"].append(copy.deepcopy(data["events"][1]))  # duplicate
    s = score(Extraction.model_validate(data), case.expected)
    assert s.recall < 1 and s.precision < 1 and any("not found" in m for m in s.misses)


def test_not_a_syllabus_and_override(fake):
    fake.json_answer = {"is_syllabus": False, "not_syllabus_reason": "A cookie recipe."}
    with pytest.raises(NotASyllabus, match="cookie"):
        extract_syllabus("cookies", None, REF)
    fake.json_answer = CASES["math2414"].recorded
    res = extract_syllabus("cookies", None, REF, check_syllabus=False)
    assert "confirmed this document is their syllabus" in fake.calls[-1]["user"] and res.extraction.events


def test_quota_and_bad_output_fall_back_to_rules(fake):
    text = CASES["chem1311"].text
    fake.json_answer = QuotaError("out of quota")
    res = extract_syllabus(text, None, REF)
    assert res.provider == "rules" and "limit" in res.result.summary and res.extraction.events
    assert all(e.date.confidence < 0.75 for e in res.extraction.events)  # rule output is honestly unsure
    fake.json_answer = {"events": "not a list", "course": 5}
    assert extract_syllabus(text, None, REF).provider == "rules"


def test_cached_answer_skips_the_model(fake):
    res = extract_syllabus("anything", None, REF, cached={"version": 2, "provider": "gemini", "data": CASES["hist2301"].recorded})
    assert res.provider == "gemini" and fake.calls == []


# ---------------------------------------------------------------- pipeline + review queue through the API

LOWCONF = {
    "is_syllabus": True,
    "not_syllabus_reason": "",
    "course": {
        "code": {"value": "PHYS 2425", "confidence": 0.95},
        "name": {"value": "Physics I", "confidence": 0.95},
        "instructor": {"value": "Dr. Ng", "confidence": 0.4},
        "semester": {"value": "Spring 2099", "confidence": 0.9},
    },
    "grading": {
        "categories": [{"name": "Exams", "weight": "60%", "drop_lowest": 0, "confidence": 0.95}, {"name": "Labs", "weight": "30%", "drop_lowest": 0, "confidence": 0.5}],
        "letter_scale": [], "late_policy": {"value": "", "confidence": 1}, "other_policies": {"value": "", "confidence": 1},
    },
    "summary": "Physics.",
    "events": [
        {"title": {"value": "Exam 1", "confidence": 0.95}, "type": {"value": "exam", "confidence": 0.95}, "date": {"value": "2099-02-10", "confidence": 0.6},
         "time": {"value": "", "confidence": 1}, "weight": {"value": "", "confidence": 1}, "description": "", "source_text": "Exam 1 week 5"},
        {"title": {"value": "Lab 1", "confidence": 0.95}, "type": {"value": "lab", "confidence": 0.95}, "date": {"value": "2099-01-20", "confidence": 0.95},
         "time": {"value": "", "confidence": 1}, "weight": {"value": "", "confidence": 1}, "description": "", "source_text": "Lab 1 Jan 20"},
    ],
}
SYLLABUS_TXT = b"PHYS 2425 syllabus. Instructor and grading and exam schedule. Exam 1 February 10, 2099. Lab 1 January 20, 2099."


def upload(client, headers, fake, answer=LOWCONF):
    fake.json_answer = answer
    # unique bytes per upload: identical files reuse the cached AI answer (by design)
    body = SYLLABUS_TXT + f" #{uuid.uuid4().hex}".encode()
    r = client.post("/api/syllabi", headers=headers, files={"file": ("phys.txt", body, "text/plain")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_low_confidence_fields_and_anomalies_go_to_review(client, headers, fake):
    sid = upload(client, headers, fake)
    q = client.get(f"/api/syllabi/{sid}/review", headers=headers).json()
    kinds = {(i["kind"], i["field"]) for i in q["items"]}
    assert ("course", "instructor") in kinds  # 0.4 < 0.75
    assert ("category", "Labs") in kinds
    assert ("event", "date") in kinds  # Exam 1's date at 0.6
    assert ("anomaly", "weights_sum") in kinds  # 60 + 30 = 90
    assert ("course", "name") not in kinds and q["pending"] == len(q["items"])
    anomaly = next(i for i in q["items"] if i["kind"] == "anomaly")
    assert "90%" in anomaly["message"]


def test_review_actions_write_back(client, headers, fake):
    sid = upload(client, headers, fake)
    items = {(i["kind"], i["field"]): i for i in client.get(f"/api/syllabi/{sid}/review", headers=headers).json()["items"]}
    date_item = items[("event", "date")]
    r = client.post(f"/api/review/{date_item['id']}", headers=headers, json={"action": "edit", "value": "2099-02-12"})
    assert r.status_code == 200 and r.json()["status"] == "edited"
    evs = client.get(f"/api/syllabi/{sid}", headers=headers).json()["events"]
    assert any(e["title"] == "Exam 1" and e["due_date"] == "2099-02-12" and e["confidence"] == 1.0 for e in evs)
    assert client.post(f"/api/review/{date_item['id']}", headers=headers, json={"action": "confirm"}).status_code == 409

    ins = items[("course", "instructor")]
    client.post(f"/api/review/{ins['id']}", headers=headers, json={"action": "remove"})
    course_id = ins["course_id"]
    assert client.get(f"/api/courses/{course_id}", headers=headers).json()["instructor"] == ""

    labs = items[("category", "Labs")]
    assert client.post(f"/api/review/{labs['id']}", headers=headers, json={"action": "edit", "value": "forty"}).status_code == 400
    client.post(f"/api/review/{labs['id']}", headers=headers, json={"action": "edit", "value": "40%"})
    cats = client.get(f"/api/courses/{course_id}/grades", headers=headers).json()["categories"]
    assert {c["name"]: c["weight"] for c in cats}["Labs"] == 40.0
    assert client.post(f"/api/review/{items[('anomaly', 'weights_sum')]['id']}", headers=headers, json={"action": "bogus"}).status_code == 422


def test_required_fields_cannot_be_removed_and_confirm_clears_event_items(client, headers, fake):
    sid = upload(client, headers, fake)
    q = client.get(f"/api/syllabi/{sid}/review", headers=headers).json()["items"]
    d = next(i for i in q if i["kind"] == "event")
    assert d["removable"] is False
    assert client.post(f"/api/review/{d['id']}", headers=headers, json={"action": "remove"}).status_code == 400
    client.post(f"/api/syllabi/{sid}/confirm", headers=headers, json={"event_ids": None})
    q = client.get(f"/api/syllabi/{sid}/review", headers=headers).json()["items"]
    assert all(i["status"] != "pending" for i in q if i["kind"] == "event")
    assert any(i["status"] == "pending" for i in q if i["kind"] != "event")  # course/weights still to check


def test_review_is_private_and_listed(client, headers, fake):
    sid = upload(client, headers, fake)
    item = client.get(f"/api/syllabi/{sid}/review", headers=headers).json()["items"][0]
    assert any(i["id"] == item["id"] for i in client.get("/api/review", headers=headers).json()["items"])
    other = client.post("/api/auth/signup", json={"email": "other-review@example.test", "password": "secret12"}).json()["access_token"]
    oh = {"Authorization": f"Bearer {other}"}
    assert client.get(f"/api/syllabi/{sid}/review", headers=oh).status_code == 404
    assert client.post(f"/api/review/{item['id']}", headers=oh, json={"action": "confirm"}).status_code == 404


def test_policy_and_drop_lowest_are_saved(client, headers, fake, db):
    from app.models import Course

    answer = copy.deepcopy(LOWCONF)
    answer["grading"]["late_policy"] = {"value": "No late work.", "confidence": 0.95}
    answer["grading"]["letter_scale"] = [{"letter": "A", "min": 93}, {"letter": "B", "min": 85}]
    answer["grading"]["categories"][1]["drop_lowest"] = 2
    sid = upload(client, headers, fake, answer)
    course_id = client.get(f"/api/syllabi/{sid}", headers=headers).json()["course_id"]
    c = db.get(Course, course_id)
    db.refresh(c)
    assert json.loads(c.policy)["letter_scale"][0] == {"letter": "A", "min": 93}
    assert {g["category"]: g["drop_lowest"] for g in json.loads(c.grading)}["Labs"] == 2


def test_syllabus_text_is_never_logged(client, headers, fake, caplog):
    fake.json_answer = RuntimeError("model broke; here is the syllabus text: PHYS 2425 secret line")
    with caplog.at_level(logging.DEBUG):
        upload(client, headers, fake, fake.json_answer)
    assert "secret line" not in caplog.text and "PHYS 2425 syllabus" not in caplog.text


def test_identical_file_reuses_the_cached_answer(client, headers, fake):
    fake.json_answer = LOWCONF
    for _ in range(2):
        client.post("/api/syllabi", headers=headers, files={"file": ("same.txt", SYLLABUS_TXT + b" cache-test", "text/plain")})
    assert len([c for c in fake.calls if c["kind"] == "json"]) == 1

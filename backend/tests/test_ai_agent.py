"""The planner chat agent: tool loop, fact guard, grade privacy and fallbacks. The LLM is scripted."""
import json
import logging
from datetime import timedelta

import pytest

from app.ai import FakeProvider, set_provider
from app.ai import guard
from app.ai.provider import QuotaError
from app.models import Course
from app.services.insights import local_today

TODAY = local_today()


def iso(n):
    return (TODAY + timedelta(days=n)).isoformat()


def nice(n):
    d = TODAY + timedelta(days=n)
    return f"{d:%a}, {d:%b} {d.day}"


def script(*steps):
    """A FakeProvider that plays back one JSON reply per call (repeating the last)."""
    replies = list(steps)

    def answer(system, user):
        return replies.pop(0) if len(replies) > 1 else replies[0]

    return answer


def call(tool, **args):
    return {"action": "call_tool", "tool": tool, "args_json": json.dumps(args), "answer": ""}


def say(text):
    return {"action": "answer", "tool": "", "args_json": "{}", "answer": text}


@pytest.fixture
def fake():
    p = FakeProvider()
    old = set_provider(p)
    yield p
    set_provider(old)


@pytest.fixture
def seeded(client, headers, db):
    cid = client.post("/api/courses", headers=headers, json={"code": "CS 3345", "name": "Data Structures"}).json()["id"]
    c = db.get(Course, cid)
    c.grading = '[{"category": "Exams", "weight": "60%"}, {"category": "Homework", "weight": "40%"}]'
    db.commit()
    for title, typ, n in [("Homework 6", "homework", 1), ("Exam 3", "exam", 6), ("Homework 7", "homework", 9)]:
        client.post("/api/events", headers=headers, json={"course_id": cid, "title": title, "type": typ, "due_date": iso(n)})
    return cid


def ask(client, headers, q, history=None):
    r = client.post("/api/assistant/ask", headers=headers, json={"question": q, "history": history or []})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- tool loop

def test_tool_call_then_verified_answer(client, headers, seeded, fake):
    fake.json_answer = script(call("get_deadlines", end=iso(7)), say(f"You have **CS 3345** Homework 6 due {nice(1)} and Exam 3 on {nice(6)}."))
    r = ask(client, headers, "What's due this week?")
    assert r["verified"] and r["tools"] == ["get_deadlines"] and r["method"] == "fake"
    assert {e["title"] for e in r["events"]} >= {"Homework 6", "Exam 3"}
    # the model saw the tool result on its second turn
    assert "Homework 6" in fake.calls[1]["user"] and iso(1) in fake.calls[1]["user"]


def test_invented_date_is_repaired(client, headers, seeded, fake):
    fake.json_answer = script(call("get_deadlines"), say("Exam 3 is on Feb 30."), say(f"Exam 3 is on {nice(6)}."))
    r = ask(client, headers, "When is my exam?")
    assert r["verified"] and nice(6) in r["answer"] and "Feb 30" not in r["answer"]
    assert "isn't in the tool results" in fake.calls[2]["user"]


def test_invented_date_twice_falls_back_to_data(client, headers, seeded, fake):
    fake.json_answer = script(call("get_deadlines"), say("Exam 3 is on Feb 27."), say("Still Feb 27."))
    r = ask(client, headers, "When is my next exam?")
    assert "Feb 27" not in r["answer"] and "straight from your planner" in r["answer"] and r["method"] in ("rules", "local")


def test_invented_percentage_is_caught(client, headers, seeded, fake):
    fake.json_answer = script(call("get_priorities"), say("Exam 3 is worth 47% of your grade."), say("Exam 3 is worth 47%."))
    r = ask(client, headers, "What's worth the most?")
    assert "47%" not in r["answer"]


def test_percentages_from_tools_and_the_question_are_fine(client, headers, seeded, fake):
    # Exam 3 resolves to 60% (the only exam in "Exams 60%")
    fake.json_answer = script(call("get_priorities", limit=3), say("Exam 3 is worth 60%, more than the 25% you mentioned."))
    r = ask(client, headers, "Is anything worth more than 25%?")
    assert r["verified"] and "60%" in r["answer"]


def test_bad_tool_calls_are_reported_back(client, headers, seeded, fake):
    fake.json_answer = script(
        call("delete_everything"),
        {"action": "call_tool", "tool": "plan_tonight", "args_json": "not json", "answer": ""},
        call("plan_tonight", hours=99),
        call("get_deadlines", course="BIO 9999"),
        say("Sorry, I couldn't find that."),
    )
    ask(client, headers, "Plan my night")
    seen = fake.calls[-1]["user"]
    assert "Unknown tool 'delete_everything'" in seen and "args_json must be a JSON object" in seen
    assert "Bad arguments" in seen and "Couldn't tell which course" in seen


def test_tool_budget_forces_an_answer(client, headers, seeded, fake):
    fake.json_answer = script(*[call("get_courses")] * 5, say("You take CS 3345."))
    r = ask(client, headers, "Tell me about my courses")
    assert len(r["tools"]) == 5 and "answer now" in fake.calls[5]["user"] and r["answer"] == "You take CS 3345."


def test_model_that_never_answers_still_gets_a_reply(client, headers, seeded, fake):
    fake.json_answer = script(call("get_courses"))  # keeps calling tools forever
    r = ask(client, headers, "What's due this week?")
    assert r["answer"] and len(fake.calls) == 6


def test_history_is_sent(client, headers, seeded, fake):
    fake.json_answer = script(say("Sure."))
    ask(client, headers, "and after that?", history=[{"role": "user", "text": "what's due tomorrow"}, {"role": "assistant", "text": "Homework 6."}])
    assert "Student: what's due tomorrow" in fake.calls[0]["user"] and "Paige: Homework 6." in fake.calls[0]["user"]


# ---------------------------------------------------------------- grade privacy

def test_grade_questions_stay_local_by_default(client, headers, seeded, fake):
    cats = client.get(f"/api/courses/{seeded}/grades", headers=headers).json()["categories"]
    exams = next(c["id"] for c in cats if c["name"] == "Exams")
    client.post(f"/api/courses/{seeded}/grades/entries", headers=headers, json={"category_id": exams, "title": "Exam 1", "score": 84})
    r = ask(client, headers, "What's my grade in 3345?")
    assert r["method"] == "local" and "84%" in r["answer"] and fake.calls == []  # never sent to the model
    r = ask(client, headers, "What do I need to get an A in CS 3345?")
    assert "need about" in r["answer"] and fake.calls == []
    r = ask(client, headers, "What are my chances of an A in 3345?")
    assert "most likely" in r["answer"] and fake.calls == []


def test_grade_tools_hidden_until_opted_in(client, headers, seeded, fake):
    fake.json_answer = script(call("get_grades", course="CS 3345"), say("Can't see grades."))
    ask(client, headers, "How heavy is next week?")
    assert "hasn't allowed the AI to see grades" in fake.calls[-1]["user"]
    assert "get_grades" not in fake.calls[0]["user"]  # not even listed

    me = client.patch("/api/auth/me", headers=headers, json={"share_grades_with_ai": True}).json()
    assert me["share_grades_with_ai"] is True
    fake.calls.clear()
    fake.json_answer = script(call("grade_what_if", course="CS 3345", target=90), say("Got it."))
    r = ask(client, headers, "What do I need to get an A in CS 3345?")
    assert r["method"] == "fake" and "get_grades" in fake.calls[0]["user"] and "required" in fake.calls[1]["user"]


@pytest.mark.parametrize("q", ["what's my grade in 3345", "chances of an A in 3345?", "can I still get a B in CS 3345", "what do I need on the final"])
def test_grade_questions_are_recognized(q):
    from app.ai.agent import GRADE_WORDS

    assert GRADE_WORDS.search(q)


@pytest.mark.parametrize("q", ["what's worth more than 20%?", "what's due this week", "plan my night", "is exam 3 a big one"])
def test_non_grade_questions_go_to_the_agent(q):
    from app.ai.agent import GRADE_WORDS

    assert not GRADE_WORDS.search(q)


def test_ambiguous_course_asks_which(client, headers, seeded):
    client.post("/api/courses", headers=headers, json={"code": "MATH 2418"})
    r = ask(client, headers, "What's my grade?")
    assert "Which course" in r["answer"] and "MATH 2418" in r["answer"]


# ---------------------------------------------------------------- fallbacks

def test_no_ai_plans_tonight_from_the_data(client, headers, seeded, fake):
    fake._available = False
    r = ask(client, headers, "What should I do tonight? I have 2 hours")
    assert r["method"] == "local" and "next 2 hours" in r["answer"] and "Homework 6" in r["answer"] and fake.calls == []


def test_quota_and_model_errors_still_answer(client, headers, seeded, fake):
    fake.json_answer = QuotaError("quota")
    r = ask(client, headers, "What should I do tonight?")
    assert "free AI limit" in r["answer"] and "Homework 6" in r["answer"]
    fake.json_answer = RuntimeError("boom")
    assert ask(client, headers, "What's due this week?")["answer"]


def test_question_and_answer_are_not_logged(client, headers, seeded, fake, caplog):
    fake.json_answer = script(call("get_deadlines"), say(f"Homework 6 is due {nice(1)}. SECRET-ANSWER"))
    with caplog.at_level(logging.DEBUG):
        ask(client, headers, "SECRET-QUESTION what's due?")
    assert "SECRET-QUESTION" not in caplog.text and "SECRET-ANSWER" not in caplog.text


# ---------------------------------------------------------------- guard unit tests

def test_guard_dates_and_percentages():
    from datetime import date

    dates, nums = guard.allowed_facts([{"due": "2026-10-08", "weight_pct": 20.0, "p": 0.83}], "is 90% possible?", date(2026, 10, 1))
    assert guard.violations("Exam on Oct 8th, worth 20%, 83% chance, you asked about 90%.", dates, nums) == []
    assert guard.violations("Due Oct 9, worth 21.5%", dates, nums) == ["date Oct 9", "21.5%"]
    assert guard.violations("Due today (Oct 1) or tomorrow (October 2nd).", dates, nums) == []
    assert guard.violations("Due 2026-10-08 or 2026-11-01", dates, nums) == ["date Nov 1"]


def test_course_without_breakdown_says_so(client, headers, fake):
    client.post("/api/courses", headers=headers, json={"code": "PHIL 1301"})
    r = ask(client, headers, "What do I need to get an A in PHIL 1301?")
    assert "don't have a grading breakdown" in r["answer"] and "out of reach" not in r["answer"]


def test_schedule_tool(client, headers, seeded, fake):
    fake.json_answer = script(call("get_study_schedule", days=7), say(f"Start Homework 6 today; it's due {nice(1)}."))
    r = ask(client, headers, "When should I work on my homework?")
    assert r["tools"] == ["get_study_schedule"] and r["verified"]
    seen = fake.calls[1]["user"]
    assert "free_hours" in seen and "will_not_fit" in seen


def test_preloaded_deadlines_answer_in_one_call(client, headers, seeded, fake):
    """The next two weeks of deadlines go in with the question, so a 'what's due' needs no tool call."""
    fake.json_answer = script(say(f"You have **CS 3345** Homework 6 due {nice(1)} and Exam 3 on {nice(6)}."))
    r = ask(client, headers, "What's due this week?")
    assert len(fake.calls) == 1 and fake.calls[0]["fast"]
    assert "Homework 6" in fake.calls[0]["user"] and iso(1) in fake.calls[0]["user"]
    assert r["verified"] and r["tools"] == []  # the preload isn't listed as a tool Paige chose
    assert {e["title"] for e in r["events"]} >= {"Homework 6", "Exam 3"}  # named deadlines still show as cards


def test_slow_chat_model_is_raced_by_the_next(monkeypatch):
    """When the first chat model is slow, the next one is asked too and the first answer wins."""
    import time

    from app.services import llm

    asked = []

    def once(model, body, seconds):
        asked.append(model)
        if model == llm.GEMINI_CHAT_MODELS[0]:
            time.sleep(1.0)
            return '{"slow": true}'
        return '{"fast": true}'

    monkeypatch.setattr(llm, "_gemini_once", once)
    monkeypatch.setattr(llm, "HEDGE_AFTER", 0.05)
    start = time.monotonic()
    assert llm._gemini_hedged({}) == '{"fast": true}'
    assert time.monotonic() - start < 0.8 and asked[:2] == list(llm.GEMINI_CHAT_MODELS[:2])


def test_busy_chat_model_falls_through_to_the_next(monkeypatch):
    from app.services import llm

    def once(model, body, seconds):
        if model != llm.GEMINI_CHAT_MODELS[-1]:
            raise llm._Retry(f"{model} 503")
        return "ok"

    monkeypatch.setattr(llm, "_gemini_once", once)
    assert llm._gemini_hedged({}) == "ok"

    monkeypatch.setattr(llm, "_gemini_once", lambda m, b, s: (_ for _ in ()).throw(llm._Retry("429", quota=True)))
    with pytest.raises(llm.QuotaError):
        llm._gemini_hedged({})

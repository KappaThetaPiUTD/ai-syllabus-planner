"""ai.reconcile (Canvas vs syllabus pairing), ai.changes (grounding announcements) and ai.materials."""
from datetime import date, time, timedelta

import pytest

from app.ai import FakeProvider
from app.ai.changes import Deadline, date_supported, detect, ground, quote_in
from app.ai.materials import generate
from app.ai.reconcile import Item, numbers, reconcile, score, tokens
from app.ai.provider import LLMError

D = date(2026, 10, 5)  # a Monday


def d(n):
    return D + timedelta(days=n)


# ---------------------------------------------------------------- reconcile

def test_title_normalization():
    assert tokens("HW 6 [CS 3345]") == tokens("Homework #6") == {"homework", "#6"}
    assert tokens("Problem Set 3") == tokens("pset 3") == {"pset", "#3"}
    assert numbers("Midterm 2 (Ch. 4-6)") == {"#2", "#4", "#6"}


def test_glued_numbers_split():
    """Canvas often writes "HW11"; the syllabus says "HW 11"."""
    assert tokens("HW11") == tokens("HW 11") == tokens("Homework #11")
    d = date(2026, 12, 1)
    assert score(Item(1, "HW11", "homework", d), Item(2, "HW 11", "homework", d)) == 1.0
    assert score(Item(1, "HW11", "homework", d), Item(2, "HW 12", "homework", d)) == 0.0


def test_numbers_must_agree():
    assert score(Item(1, "Homework 6", "homework", d(0)), Item(2, "Homework 7", "homework", d(0))) == 0
    assert score(Item(1, "Homework 6", "homework", d(0)), Item(2, "HW 6", "homework", d(3))) > 0.8


def test_reconcile_finds_duplicates_mismatches_and_leftovers():
    canvas = [
        Item(1, "HW 6", "homework", d(2)),
        Item(2, "Midterm 2", "exam", d(9), time(14, 0)),
        Item(3, "Reading quiz", "quiz", d(4)),
        Item(4, "Homework 7", "homework", d(10), weight=5.0),
    ]
    syllabus = [
        Item(10, "Homework 6", "homework", d(2)),
        Item(11, "Midterm Exam 2", "exam", d(8)),
        Item(12, "Final project", "project", d(30)),
        Item(13, "Homework 7", "homework", d(10), weight=3.0),
        Item(14, "Homework 1", "homework", d(-20)),
    ]
    f = {(x.kind, x.canvas_id, x.syllabus_id): x for x in reconcile(canvas, syllabus, D)}
    assert ("duplicate", 1, 10) in f
    assert f[("date", 2, 11)].canvas_value == d(9).isoformat() and f[("date", 2, 11)].syllabus_value == d(8).isoformat()
    assert ("duplicate", 4, 13) in f and f[("weight", 4, 13)].canvas_value == "5%"
    assert ("canvas_only", 3, None) in f
    assert ("syllabus_only", None, 12) in f
    assert not any(k[2] == 14 for k in f)  # past syllabus items aren't reported


def test_each_item_pairs_once_best_first():
    canvas = [Item(1, "Quiz", "quiz", d(1)), Item(2, "Quiz", "quiz", d(8))]
    syllabus = [Item(10, "Quiz", "quiz", d(8))]
    f = reconcile(canvas, syllabus, D)
    assert [(x.kind, x.canvas_id) for x in f] == [("duplicate", 2), ("canvas_only", 1)]


def test_unrelated_items_stay_apart():
    f = reconcile([Item(1, "Lab report", "lab", d(1))], [Item(10, "Final project", "project", d(20))], D)
    assert {x.kind for x in f} == {"canvas_only", "syllabus_only"}


# ---------------------------------------------------------------- grounding changes

DL = [
    Deadline(1, 7, "CS 3345", "Midterm 2", "exam", d(8)),
    Deadline(2, 7, "CS 3345", "Homework 6", "homework", d(2)),
    Deadline(3, 9, "MATH 2418", "Quiz 5", "quiz", d(3)),
]
MSG = "Hi all, Midterm 2 has been moved to Thursday, Oct 15 because of the career fair. Also, HW 6 is now due at 5:00 PM. Quiz 5 is cancelled."


def raw(**kw):
    base = {"kind": "date_change", "course": "", "item": "", "item_type": "", "new_date": "", "new_time": "", "new_weight": "", "new_location": "", "evidence": "", "confidence": 0.9}
    return {**base, **kw}


def test_quotes_must_be_in_the_message():
    assert quote_in("midterm 2 has been   MOVED to thursday", MSG)
    assert not quote_in("Midterm 2 was cancelled", MSG)
    ch, why = ground(raw(item="Midterm 2", new_date="2026-10-15", evidence="Midterm 2 was moved to Oct 15"), MSG, DL, D)
    assert ch is None and "quote" in why


def test_grounded_date_change():
    ch, _ = ground(raw(item="Midterm 2", new_date="2026-10-15", evidence="Midterm 2 has been moved to Thursday, Oct 15"), MSG, DL, D)
    assert ch.event_id == 1 and ch.new_date == date(2026, 10, 15) and ch.confidence == 0.9


def test_invented_date_is_dropped():
    ch, why = ground(raw(item="Midterm 2", new_date="2026-10-16", evidence="Midterm 2 has been moved to Thursday, Oct 15"), MSG, DL, D)
    assert ch is None and "isn't written" in why


def test_weekday_only_dates():
    msg = "Quiz 5 is pushed to Friday."
    assert date_supported(date(2026, 10, 9), msg, D) == 0.85  # this Friday
    assert date_supported(date(2026, 10, 23), msg, D) is None  # three weeks out: too far
    assert date_supported(date(2026, 10, 8), msg, D) is None  # a Thursday
    assert date_supported(date(2026, 10, 9), "due 10/9 now", D) == 1.0


def test_unknown_item_and_other_kinds():
    ch, why = ground(raw(kind="cancelled", item="Lab 3", evidence="Quiz 5 is cancelled"), MSG, DL, D)
    assert ch is None and "which deadline" in why
    ch, _ = ground(raw(kind="time_change", item="HW 6", new_time="17:00", evidence="HW 6 is now due at 5:00 PM"), MSG, DL, D)
    assert ch.event_id == 2 and ch.new_time == "17:00"
    ch, why = ground(raw(kind="weight_change", item="Midterm 2", new_weight="25%", evidence="Midterm 2 has been moved"), MSG, DL, D)
    assert ch is None and "weight" in why


def test_detect_with_model_and_dedupe():
    answers = {"changes": [
        raw(item="Midterm 2", new_date="2026-10-15", evidence="Midterm 2 has been moved to Thursday, Oct 15"),
        raw(item="Midterm 2", new_date="2026-10-15", evidence="Midterm 2 has been moved to Thursday, Oct 15"),
        raw(kind="cancelled", item="Quiz 5", course="MATH 2418", evidence="Quiz 5 is cancelled."),
        raw(item="Homework 6", new_date="2026-10-20", evidence="made up"),
    ]}
    r = detect(MSG, DL, D, FakeProvider(json_answer=answers))
    assert [(c.kind, c.event_id) for c in r.changes] == [("date_change", 1), ("cancelled", 3)]
    assert len(r.unconfirmed) == 1 and r.method == "fake"


def test_rules_without_ai():
    r = detect(MSG, DL, D, FakeProvider(available=False))
    kinds = {(c.kind, c.event_id, c.new_date) for c in r.changes}
    assert ("date_change", 1, date(2026, 10, 15)) in kinds and ("cancelled", 3, None) in kinds
    assert r.method == "rules"
    # a failing model falls back to the rules too
    assert detect(MSG, DL, D, FakeProvider(json_answer=LLMError("down"))).changes


def test_new_item():
    msg = "We will have a pop quiz on Oct 12 in CS 3345."
    ch, _ = ground(raw(kind="new_item", item="Pop quiz", item_type="quiz", course="CS 3345", new_date="2026-10-12", evidence="We will have a pop quiz on Oct 12"), msg, DL, D)
    assert ch.event_id is None and ch.course_id == 7 and ch.item_type == "quiz"


# ---------------------------------------------------------------- materials

NOTES = """AVL trees keep the heights of the two child subtrees of any node within one.
After an insert, a single or double rotation restores balance in O(1) rotations.
A binary heap is a complete binary tree where each parent is at most its children (min-heap)."""


def test_materials_are_grounded_and_topiced():
    answer = {
        "flashcards": [
            {"front": "AVL balance rule?", "back": "Child heights differ by at most one.", "topic": "avl trees", "source": "the heights of the two child subtrees of any node within one"},
            {"front": "Red-black tree colors?", "back": "Red and black.", "topic": "", "source": "red-black trees color each node"},  # not in notes
            {"front": "avl balance rule?", "back": "dup", "topic": "", "source": "AVL trees keep the heights of the two child subtrees"},  # duplicate
        ],
        "questions": [
            {"question": "How many rotations fix an AVL insert?", "choices": ["O(1)", "O(log n)", "O(n)", "None"], "answer": "O(1)",
             "explanation": "One single or double rotation.", "topic": "AVL trees", "source": "a single or double rotation restores balance in O(1) rotations"},
            {"question": "Bad MC", "choices": ["a", "b"], "answer": "c", "explanation": "", "topic": "", "source": "A binary heap is a complete binary tree"},
            {"question": "What shape is a binary heap?", "choices": [], "answer": "A complete binary tree.", "explanation": "", "topic": "Heaps", "source": "A binary heap is a complete binary tree"},
        ],
        "new_topics": ["Rotations", "AVL trees"],
    }
    g = generate(NOTES, "Midterm 2", ["AVL trees", "Heaps"], FakeProvider(json_answer=answer))
    assert [(m.kind, m.topic) for m in g.items] == [("card", "AVL trees"), ("question", "AVL trees"), ("question", "Heaps")]
    assert g.dropped == 3 and g.new_topics == ["Rotations"]


def test_materials_errors_propagate():
    with pytest.raises(LLMError):
        generate(NOTES, "Midterm 2", [], FakeProvider(json_answer=LLMError("quota")))

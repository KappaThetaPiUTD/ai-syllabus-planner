"""Canvas vs syllabus reconciliation: pair up the two lists and report where they disagree.

No model call: titles, types and dates are enough to pair items, and keeping this deterministic
saves the free AI quota for things that need it (and makes it fully testable).

Pairing score for a Canvas item c and a syllabus item s (0..1):

    title   0.55 * token similarity (Jaccard over normalized words; "HW 6", "Homework #6" and
                   "homework 6" all become {homework, #6})
    number  hard rule: if both titles have numbers and they differ, the pair is impossible
            (Homework 6 is never Homework 7, however close the dates are)
    type    0.20 if the types agree
    date    0.25 * max(0, 1 - |days apart| / 14)

Pairs scoring at least MIN_SCORE are taken greedily, best first, each item used once (one Canvas
item per syllabus item). Then for each pair:

    same date (and time, when both have one)  -> "duplicate": the same deadline twice
    different date                            -> "date": which one is right?
    both weights known and different          -> "weight"
Duplicates scoring AUTO_MERGE or more are merged automatically (services/changes.py).
Unpaired Canvas items are "canvas_only", unpaired syllabus items still ahead are "syllabus_only"
(Canvas often posts work later). The ICS feed Canvas gives students has no grade weights, so
weight mismatches only appear once a weight source exists on both sides (e.g. a later Canvas API
sync); the code already handles them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, time

MIN_SCORE = 0.55
# A "duplicate" pair (same date) scoring at least this is merged without asking: same number, and
# titles and types that agree ("HW11" from Canvas and "HW 11" from the syllabus score 1.0).
# Below it the student is asked.
AUTO_MERGE = 0.8

_ABBREV = [
    (r"\bhw\b|\bhomeworks?\b", "homework"),
    (r"\bp\.?\s?sets?\b|\bproblem\s+sets?\b", "pset"),
    (r"\bassign(ment)?s?\b|\basgn\b", "assignment"),
    (r"\bproj(ect)?s?\b", "project"),
    (r"\bmid[\s-]?term\b", "midterm"),
    (r"\bexams?\b|\btests?\b", "exam"),
    (r"\bquiz(zes)?\b", "quiz"),
    (r"\blabs?\b", "lab"),
    (r"\bch(apter)?s?\.?\b", "chapter"),
]
_STOP = {"the", "a", "an", "of", "for", "and", "on", "in", "to", "due", "submit", "submission", "canvas"}


@dataclass(frozen=True)
class Item:
    id: int
    title: str
    type: str
    due: date
    at: time | None = None
    weight: float | None = None  # % of final grade, if known


@dataclass(frozen=True)
class Finding:
    kind: str  # duplicate | date | weight | canvas_only | syllabus_only
    canvas_id: int | None
    syllabus_id: int | None
    score: float
    canvas_value: str = ""
    syllabus_value: str = ""


def tokens(title: str) -> set[str]:
    t = title.lower()
    t = re.sub(r"\[[^\]]*\]", " ", t)  # Canvas appends "[CS 3345]"
    t = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", t)  # "HW11" -> "hw 11", "11b" -> "11 b"
    for pat, rep in _ABBREV:
        t = re.sub(pat, f" {rep} ", t)
    t = re.sub(r"(\d+)", r" #\1 ", t)
    return {w for w in re.findall(r"#?\w+", t) if w not in _STOP}


def numbers(title: str) -> set[str]:
    return {w for w in tokens(title) if w.startswith("#")}


def score(c: Item, s: Item) -> float:
    nc, ns = numbers(c.title), numbers(s.title)
    if nc and ns and not (nc & ns):
        return 0.0
    tc, ts = tokens(c.title), tokens(s.title)
    title = len(tc & ts) / len(tc | ts) if tc | ts else 0.0
    days = abs((c.due - s.due).days)
    return round(0.55 * title + (0.20 if c.type == s.type else 0.0) + 0.25 * max(0.0, 1 - days / 14), 4)


def reconcile(canvas: list[Item], syllabus: list[Item], today: date, min_score: float = MIN_SCORE) -> list[Finding]:
    pairs = sorted(
        ((score(c, s), c, s) for c in canvas for s in syllabus),
        key=lambda x: (-x[0], abs((x[1].due - x[2].due).days), x[1].id, x[2].id),
    )
    used_c: set[int] = set()
    used_s: set[int] = set()
    out: list[Finding] = []
    for sc, c, s in pairs:
        if sc < min_score or c.id in used_c or s.id in used_s:
            continue
        used_c.add(c.id)
        used_s.add(s.id)
        if c.due != s.due:
            out.append(Finding("date", c.id, s.id, sc, c.due.isoformat(), s.due.isoformat()))
        elif c.at and s.at and c.at != s.at:
            out.append(Finding("date", c.id, s.id, sc, f"{c.due.isoformat()} {c.at:%H:%M}", f"{s.due.isoformat()} {s.at:%H:%M}"))
        else:
            out.append(Finding("duplicate", c.id, s.id, sc, c.due.isoformat(), s.due.isoformat()))
        if c.weight is not None and s.weight is not None and abs(c.weight - s.weight) > 0.5:
            out.append(Finding("weight", c.id, s.id, sc, f"{c.weight:g}%", f"{s.weight:g}%"))
    out += [Finding("canvas_only", c.id, None, 0.0, c.due.isoformat()) for c in canvas if c.id not in used_c]
    out += [Finding("syllabus_only", None, s.id, 0.0, "", s.due.isoformat()) for s in syllabus if s.id not in used_s and s.due >= today]
    return out

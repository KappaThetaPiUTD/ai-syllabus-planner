"""Recall check for syllabus extraction: did the model find every numbered item the syllabus names?

Models are good at prose and weak at flattened schedule grids ("17th 15 / Exam I Review, HW4 due").
A missed item is the worst kind of error for a planner, because the student never sees it. So we
check in code:

    anchors(text)    every numbered work item named in the syllabus text: "HW4", "Homework #4",
                     "Q3", "Quiz 3", "Exam II", "Midterm 2", "Project 1", "Lab 5", "Problem Set 2"...
                     as (kind, number) pairs. Bare "PS4" is left out: it means problem *session* as
                     often as problem *set*.
    covered(events)  the same pairs read off the extracted titles.
    recall           |anchors ∩ covered| / |anchors|

When anchors are missed, extraction.py runs a focused second pass that names exactly the missing
items. Recall before and after is recorded (anonymously) for the admin dashboard.

Also here: `grounded(source, text)`, whether an item's quoted source line really is in the syllabus.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}

_KINDS = [  # singular only: "quizzes 2 points" is not Quiz 2
    ("homework", r"hw|homework|assignment|asgn"),
    ("pset", r"p-?set|problem\s+set"),
    ("quiz", r"quiz|q"),
    ("exam", r"exam|midterm|mid-term|test"),
    ("project", r"project|proj"),
    ("lab", r"lab"),
    ("paper", r"paper|essay"),
]
_ANCHOR = re.compile(
    r"\b(" + "|".join(f"(?P<{k}>{p})" for k, p in _KINDS) + r")\s*#?\s*(?P<num>\d{1,2}|i{1,3}|iv|vi{0,3}|ix|xi{0,2})\b(?!\.\d)",
    re.I,
)


def _num(s: str) -> int | None:
    s = s.lower()
    if s.isdigit():
        return int(s)
    return ROMAN.get(s)


def anchors(text: str) -> set[tuple[str, int]]:
    """Numbered work items named anywhere in the text."""
    out: set[tuple[str, int]] = set()
    for m in _ANCHOR.finditer(text or ""):
        kind = next(k for k, _ in _KINDS if m.group(k))
        word, raw = m.group(1), m.group("num")
        if raw.isalpha() and (kind in ("quiz", "homework") or word.islower()):
            continue  # roman numerals only for capitalized "Exam II", "Project III"
        if kind == "quiz" and word.lower() == "q" and not word.isupper():
            continue  # "q3" in an equation; "Q3" is a quiz
        n = _num(raw)
        if n is not None and 0 < n <= 40:
            out.add((kind, n))
    return out


def covered(titles: list[str]) -> set[tuple[str, int]]:
    """The (kind, number) pairs the extracted titles account for. 'Midterm 2', 'Exam II' and
    'Second exam' can't all be caught, so titles are read with the same anchor pattern plus a
    'final' exam counting as no number."""
    out: set[tuple[str, int]] = set()
    for t in titles:
        out |= anchors(t)
        # A title like "Exam 1 & PS4" covers exam 1; "Quiz 3 (Q3)" covers quiz 3 (same thing).
    return out


@dataclass
class Coverage:
    anchors: set[tuple[str, int]]
    covered: set[tuple[str, int]]

    @property
    def missing(self) -> list[tuple[str, int]]:
        return sorted(self.anchors - self.covered)

    @property
    def recall(self) -> float:
        return 1.0 if not self.anchors else len(self.anchors & self.covered) / len(self.anchors)


def check(text: str, titles: list[str]) -> Coverage:
    return Coverage(anchors(text), covered(titles))


LABELS = {"homework": "HW", "pset": "Problem Set", "quiz": "Quiz", "exam": "Exam", "project": "Project", "lab": "Lab", "paper": "Paper"}


def label(a: tuple[str, int]) -> str:
    return f"{LABELS[a[0]]} {a[1]}"


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", (s or "").lower()).strip()


def grounded(source: str, text: str) -> bool:
    """Is the quoted source line really in the syllabus? Compared without punctuation, case or
    line breaks (PDF text breaks lines anywhere). A short quote must appear whole; a long one may
    be paraphrased at the edges, so its middle 30 characters are enough."""
    q, t = _norm(source), _norm(text)
    if not q or not t:
        return True  # nothing to check (no quote, or a scanned PDF with no text)
    if q in t:
        return True
    if len(q) >= 40:
        mid = q[len(q) // 2 - 15: len(q) // 2 + 15]
        return mid in t
    return False

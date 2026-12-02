"""Forgetting curve and spaced review before exams.

    R(t) = exp(-t / S)

R is the chance of recalling a topic t days after it was last reviewed; S (days) is the topic's
stability. Recall falls to the review threshold r* after t* = -S ln r* days, so that is when the
next review is due. With r* = 0.8 a topic with S = 2 days is due again after 0.45 days (the next
day, rounded up), one with S = 20 after 4.5 days.

A review updates S by how it went:
  - first time:  S = first_stability[grade]
  - forgot:      S = S * lapse                       (shrinks; it needs relearning)
  - hard/good/easy:
                 S = S * (1 + (growth[grade] - 1) * spacing)
                 spacing = clip((1 - R) / (1 - r*), 0, 1), R = recall at the time of review
    Reviewing when recall has already dropped to r* gives the full growth; reviewing right after
    the last time (R near 1) adds almost nothing. That is the spacing effect: cramming the same
    topic twice in a night doesn't make it stick longer.
S stays within [min_stability, max_stability].

Exam plan: from the topic's state, put a review each time recall would hit r* (assuming each goes
"good"), until the exam. If recall on exam day would still be under exam_target, add a last
review the day before the exam.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .config import QuantConfig, default_config

GRADES = ("forgot", "hard", "good", "easy")


@dataclass(frozen=True)
class TopicState:
    stability: float | None = None  # None = never studied
    last_review: date | None = None


@dataclass(frozen=True)
class ReviewPlan:
    dates: list[date]  # upcoming reviews, first one is when it is next due
    retention_at_exam: float | None  # predicted recall on exam day if every planned review happens
    retention_at_exam_now: float | None  # ... if the student stops reviewing today


def retention(stability: float, days: float) -> float:
    """R = exp(-days / S); 1.0 at or before the review itself."""
    if days <= 0:
        return 1.0
    return math.exp(-days / max(stability, 1e-9))


def interval_days(stability: float, threshold: float) -> int:
    """Whole days until recall falls to the threshold, at least 1."""
    return max(1, math.ceil(-stability * math.log(threshold)))


def review(state: TopicState, on: date, grade: str, cfg: QuantConfig | None = None) -> TopicState:
    """The topic's state after a review on `on` that went `grade` (forgot, hard, good or easy)."""
    m = (cfg or default_config()).memory
    if grade not in GRADES:
        raise ValueError(f"grade must be one of {GRADES}")
    if state.stability is None or state.last_review is None:
        s = m.first_stability[grade]
    elif grade == "forgot":
        s = state.stability * m.lapse
    else:
        r = retention(state.stability, (on - state.last_review).days)
        spacing = min(1.0, max(0.0, (1 - r) / (1 - m.threshold)))
        s = state.stability * (1 + (m.growth[grade] - 1) * spacing)
    return TopicState(min(m.max_stability, max(m.min_stability, s)), on)


def next_due(state: TopicState, today: date, cfg: QuantConfig | None = None) -> date:
    """When the topic is next due for review (today if never studied or overdue)."""
    m = (cfg or default_config()).memory
    if state.stability is None or state.last_review is None:
        return today
    return max(today, state.last_review + timedelta(days=interval_days(state.stability, m.threshold)))


def plan_reviews(state: TopicState, today: date, exam: date | None = None, cfg: QuantConfig | None = None) -> ReviewPlan:
    cfg = cfg or default_config()
    m = cfg.memory

    def recall_on(s: TopicState, d: date) -> float | None:
        if s.stability is None or s.last_review is None:
            return None
        return round(retention(s.stability, (d - s.last_review).days), 3)

    if exam is None or exam <= today:
        return ReviewPlan([next_due(state, today, cfg)], None, None)

    now_at_exam = recall_on(state, exam)
    dates: list[date] = []
    s = state
    d = next_due(s, today, cfg)
    while d < exam and len(dates) < m.max_reviews:
        dates.append(d)
        s = review(s, d, "good", cfg)
        d = next_due(s, d + timedelta(days=1), cfg)
    eve = exam - timedelta(days=1)
    r_exam = recall_on(s, exam)
    if (r_exam is None or r_exam < m.exam_target) and eve >= today and (not dates or dates[-1] < eve) and len(dates) < m.max_reviews:
        dates.append(eve)
        s = review(s, eve, "good", cfg)
        r_exam = recall_on(s, exam)
    return ReviewPlan(dates, r_exam, now_at_exam)

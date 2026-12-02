"""Crunch detection and "start by" suggestions.

Crunch: a high-weight deadline is one worth at least `high_weight` % of the grade. Sort them by
date; any span of `window_days` days holding at least `min_deadlines` of them is a crunch, and
overlapping spans are merged into one.

Start dates (backward scheduling): with C study hours a day, schedule every active task as late as
possible without missing a deadline. Walk tasks from the latest deadline to the earliest. Each task
must be finished `buffer_days` before it's due (but not before today) and before the later task
(already placed) starts:

    finish_i = min( max(due_i - buffer, min(due_i, today)),  start of the task placed before it )

Its h_i hours are then taken from the days before finish_i, C hours per day (a day partly used by a
later task gives only what's left). The day where its first hour lands is its "start by" date.
On a single person's time this gives every task its latest feasible start (it's the latest-start
schedule for "earliest deadline first", which meets every deadline whenever any schedule can).
A start date before today means the work is already behind: `late_by_days` says by how much.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

from .config import QuantConfig, default_config
from .effort import task_hours
from .task import Task


@dataclass
class StartSuggestion:
    task_id: int
    title: str
    due: date
    hours: float
    start_by: date
    late_by_days: int = 0  # > 0: should already have started


@dataclass
class Crunch:
    start: date
    end: date
    task_ids: list[int]
    total_weight: float
    total_hours: float
    suggestions: list[StartSuggestion] = field(default_factory=list)


def start_dates(tasks: list[Task], today: date, cfg: QuantConfig | None = None, multipliers: dict[str, float] | None = None) -> dict[int, StartSuggestion]:
    cfg = cfg or default_config()
    cap = cfg.crunch.hours_per_day
    todo = sorted((t for t in tasks if t.active and t.due >= today), key=lambda t: (t.due, t.id), reverse=True)
    out: dict[int, StartSuggestion] = {}
    cursor_day: date | None = None  # earliest day already (partly) used by later tasks
    cursor_left = 0.0  # hours still free on cursor_day
    for t in todo:
        hours = task_hours(t, cfg, multipliers)
        # The buffer never pushes the finish into the past: something due today can still be done today.
        finish = max(t.due - timedelta(days=cfg.crunch.buffer_days), min(t.due, today))
        if cursor_day is not None and finish >= cursor_day:
            day, free = cursor_day, cursor_left
        else:
            day, free = finish, cap
        need = hours
        while True:
            take = min(free, need)
            need -= take
            if need <= 1e-9:
                break
            day -= timedelta(days=1)
            free = cap
        cursor_day, cursor_left = day, free - take
        if cursor_left <= 1e-9:  # this day is full: the next task starts the day before
            cursor_day, cursor_left = day - timedelta(days=1), cap
        out[t.id] = StartSuggestion(t.id, t.title, t.due, hours, day, max(0, (today - day).days))
    return out


def detect_crunches(tasks: list[Task], today: date, cfg: QuantConfig | None = None, multipliers: dict[str, float] | None = None) -> list[Crunch]:
    cfg = cfg or default_config()
    c = cfg.crunch
    high = sorted((t for t in tasks if t.active and t.due >= today and (t.weight or 0) >= c.high_weight), key=lambda t: (t.due, t.id))
    spans: list[list[Task]] = []
    for i, t in enumerate(high):
        group = [u for u in high[i:] if (u.due - t.due).days < c.window_days]
        if len(group) < c.min_deadlines:
            continue
        if spans and group[0].due <= spans[-1][-1].due:  # overlaps the previous span: merge
            spans[-1] = sorted({u.id: u for u in spans[-1] + group}.values(), key=lambda u: (u.due, u.id))
        else:
            spans.append(group)

    starts = start_dates(tasks, today, cfg, multipliers)
    out = []
    for g in spans:
        hours = sum(task_hours(t, cfg, multipliers) for t in g)
        out.append(
            Crunch(
                start=g[0].due,
                end=g[-1].due,
                task_ids=[t.id for t in g],
                total_weight=round(sum(t.weight or 0 for t in g), 2),
                total_hours=round(hours, 2),
                suggestions=[starts[t.id] for t in g if t.id in starts],
            )
        )
    return out


def days_needed(hours: float, cfg: QuantConfig | None = None) -> int:
    cfg = cfg or default_config()
    return max(1, math.ceil(hours / cfg.crunch.hours_per_day))

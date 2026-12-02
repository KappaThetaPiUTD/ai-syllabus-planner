"""Points per hour: which upcoming task buys the most grade per hour of work.

    pph_i = w_i / h_i      (% of final grade per estimated hour)

Ranked highest first; ties go to the earlier deadline. Only active tasks due today or later are
ranked (overdue work is handled by the overdue list, not by "what's worth it"). Ungraded tasks
(w = 0) rank last with pph 0. Hours are never below min_hours, so there's no division by zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .config import QuantConfig, default_config
from .effort import task_hours
from .task import Task


@dataclass
class Priority:
    task_id: int
    title: str
    course_code: str
    due: date
    weight: float
    hours: float
    points_per_hour: float


def points_per_hour(tasks: list[Task], today: date, cfg: QuantConfig | None = None, multipliers: dict[str, float] | None = None, limit: int | None = None) -> list[Priority]:
    cfg = cfg or default_config()
    rows = []
    for t in tasks:
        if not t.active or t.due < today:
            continue
        h = task_hours(t, cfg, multipliers)
        w = max(0.0, t.weight or 0.0)
        rows.append(Priority(t.id, t.title, t.course_code, t.due, w, h, round(w / h, 3)))
    rows.sort(key=lambda p: (-p.points_per_hour, p.due, p.task_id))
    return rows[:limit] if limit else rows

""""What should I do tonight?": fill a study session of H hours.

Order of importance (each tier sorted by points per hour inside it):
  1. overdue         - past its deadline and not done
  2. due soon        - due today or tomorrow
  3. behind          - its backward-scheduled start date (crunch.start_dates) is today or earlier
  4. best value      - everything else upcoming, by % of grade per hour

Time is handed out in two passes so one big task can't crowd out everything urgent:
  pass 1: in that order, each task gets up to MAX_BLOCK (2) hours, or less if it needs less;
  pass 2: time still left tops tasks up toward their full estimate, in the same order.
Blocks are whole half hours; it stops when less than 30 minutes remain. A task bigger than its
block is "started", not finished. Ungraded tasks are only picked if overdue or due soon.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .config import QuantConfig, default_config
from .crunch import start_dates
from .effort import task_hours
from .task import Task

MIN_BLOCK = 0.5
MAX_BLOCK = 2.0


@dataclass
class SessionItem:
    task_id: int
    title: str
    course_code: str
    due: date
    hours: float  # hours to spend on it in this session
    total_hours: float  # its full estimate
    reason: str  # "overdue" | "due_soon" | "behind" | "best_value"
    late_by_days: int = 0


def _half_hours(h: float) -> float:
    return math.floor(h * 2) / 2


def plan_session(tasks: list[Task], today: date, hours: float, cfg: QuantConfig | None = None, multipliers: dict[str, float] | None = None) -> list[SessionItem]:
    cfg = cfg or default_config()
    if hours < MIN_BLOCK:
        return []
    active = [t for t in tasks if t.active]
    starts = start_dates(active, today, cfg, multipliers)

    def tier(t: Task) -> tuple[int, str]:
        if t.due < today:
            return 0, "overdue"
        if t.due <= today + timedelta(days=1):
            return 1, "due_soon"
        s = starts.get(t.id)
        if s is not None and s.start_by <= today:
            return 2, "behind"
        return 3, "best_value"

    def pph(t: Task) -> float:
        return max(0.0, t.weight or 0.0) / task_hours(t, cfg, multipliers)

    ranked = [t for t in sorted(active, key=lambda t: (tier(t)[0], -pph(t), t.due, t.id)) if not (tier(t)[0] == 3 and (t.weight or 0) <= 0)]
    totals = {t.id: task_hours(t, cfg, multipliers) for t in ranked}
    given: dict[int, float] = {}
    left = hours
    for cap in (MAX_BLOCK, math.inf):  # pass 1: up to 2h each; pass 2: top up
        for t in ranked:
            if left < MIN_BLOCK:
                break
            want = min(totals[t.id], cap) - given.get(t.id, 0.0)
            give = _half_hours(min(want, left))
            if give < MIN_BLOCK and not (want > 0 and totals[t.id] < MIN_BLOCK and t.id not in given):
                continue
            if totals[t.id] < MIN_BLOCK:
                give = totals[t.id]
            given[t.id] = given.get(t.id, 0.0) + give
            left -= give
    out: list[SessionItem] = []
    for t in ranked:
        if t.id not in given:
            continue
        _, reason = tier(t)
        s = starts.get(t.id)
        late = s.late_by_days if s else max(0, (today - t.due).days)
        if reason == "overdue":
            late = (today - t.due).days
        out.append(SessionItem(t.id, t.title, t.course_code, t.due, given[t.id], totals[t.id], reason, late))
    return out

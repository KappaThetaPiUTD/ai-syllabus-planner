"""Weekly load score and heatmap.

Each active task i has a weight w_i (% of grade), estimated hours h_i and a due date. Its work is
spread over a window of L_i days ending on the due date (L from config by type). The score of week W is

    score(W) = sum_i  w_i * h_i * p_i(W)

where p_i(W) is the deadline-proximity factor: the fraction of task i's work that falls in week W.
Work in the window has density

    k(s) = (1 - r) / L  +  2 r s / L^2        s in [0, L] = days since the window opened

a mix of "evenly spread" (r = 0) and "ramping up toward the deadline" (r = 1). Its CDF is
F(s) = (1 - r) s / L + r s^2 / L^2, so p_i(W) = F(b) - F(a) for the part [a, b] of the window
inside week W. The p_i(W) of one task add up to 1 over all weeks, so a task's total contribution
is always w_i * h_i no matter how it's split.

Looking forward from `today`, work can't happen in the past: the window is cut to start today
(and re-normalized), which piles a soon-due task into this week. Incomplete overdue tasks count
fully in the current week. Completed and dropped tasks count nothing.

hours(W) = sum_i h_i * p_i(W) is the expected study time that week (weights not applied).

Heatmap: heat(W) = round(100 * score(W) / ref), ref = the largest week's score (or the configured
heat_reference), clipped to 0-100. All-zero weeks give 0.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .config import QuantConfig, default_config
from .effort import task_hours
from .task import Task, monday


@dataclass
class Contribution:
    task_id: int
    title: str
    hours: float
    score: float


@dataclass
class WeekLoad:
    week_start: date
    score: float = 0.0
    hours: float = 0.0
    heat: int = 0
    tasks: list[Contribution] = field(default_factory=list)


def _cdf(s: float, length: float, r: float) -> float:
    s = min(max(s, 0.0), length)
    return (1 - r) * s / length + r * (s / length) ** 2


def spread(task: Task, today: date, cfg: QuantConfig) -> dict[date, float]:
    """Fraction of the task's work falling in each week (keys = Mondays). Sums to 1 for an active task."""
    if not task.active:
        return {}
    if task.due < today:  # overdue and not done: it's all on this week
        return {monday(today): 1.0}
    lead = cfg.load.lead_days.get(task.type, cfg.load.lead_days["other"])
    # The window covers whole days start..due inclusive; time runs from `start` (s=0) to due+1 (s=L).
    start = max(task.due - timedelta(days=lead - 1), today)
    length = float((task.due - start).days + 1)
    r = cfg.load.ramp
    out: dict[date, float] = {}
    wk = monday(start)
    while wk <= task.due:
        a = (wk - start).days
        b = a + 7
        frac = _cdf(b, length, r) - _cdf(a, length, r)
        if frac > 0:
            out[wk] = frac
        wk += timedelta(days=7)
    return out


def weekly_load(
    tasks: list[Task],
    today: date,
    cfg: QuantConfig | None = None,
    weeks: int | None = None,
    multipliers: dict[str, float] | None = None,
) -> list[WeekLoad]:
    """Per-week score, hours and 0-100 heat from this week up to the last due date (or `weeks` weeks).

    Weeks with nothing due are included (score 0) so the heatmap has no gaps.
    """
    cfg = cfg or default_config()
    first = monday(today)
    last_due = max((t.due for t in tasks if t.active), default=today)
    n_weeks = weeks if weeks is not None else (monday(max(last_due, today)) - first).days // 7 + 1
    table = {first + timedelta(days=7 * i): WeekLoad(first + timedelta(days=7 * i)) for i in range(max(n_weeks, 0))}

    for t in tasks:
        weight = t.weight if t.weight is not None else 0.0
        hours = task_hours(t, cfg, multipliers)
        for wk, frac in spread(t, today, cfg).items():
            row = table.get(wk)
            if row is None:
                continue  # beyond the requested horizon
            h, s = hours * frac, weight * hours * frac
            row.hours += h
            row.score += s
            row.tasks.append(Contribution(t.id, t.title, round(h, 2), round(s, 2)))

    rows = list(table.values())
    ref = cfg.load.heat_reference if cfg.load.heat_reference > 0 else max((r.score for r in rows), default=0.0)
    for r in rows:
        r.heat = 0 if ref <= 0 else int(round(min(100.0, 100.0 * r.score / ref)))
        r.score, r.hours = round(r.score, 2), round(r.hours, 2)
        r.tasks.sort(key=lambda c: c.score, reverse=True)
    return rows

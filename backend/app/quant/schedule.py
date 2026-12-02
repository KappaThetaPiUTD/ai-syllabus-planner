"""Study-block scheduler: put the work for each deadline into the student's free time.

Inputs are plain data:
  - weekly free blocks ("mon 18:00-21:00"), from the student's availability,
  - busy intervals (datetimes) from any calendar, already fetched by whoever calls this; the
    planner never talks to Google itself (see services/busy.py for the "get busy times" interface),
  - tasks with hour estimates (effort.task_hours, calibrated multipliers included),
  - spaced-repetition reviews that are due (memory.plan_reviews).

free_windows():  weekly blocks for each day in the horizon, minus busy intervals, minus whatever
                 part of today has already passed. Times are minutes after midnight, local time.

schedule_study(): greedy, earliest deadline first.
  Walk the free windows in time order. In each window, first place any review that is due by
  that day (and still before its exam), then repeatedly give the window to the open task with
  the earliest finish-by date (deadline - buffer_days; overdue tasks first), ties broken by
  points per hour. Each block is a multiple of step_minutes, between min_block_minutes and
  max_block_minutes (a task needing less than a minimum block gets just what it needs). Caps:
  max_hours_per_day of study in total and max_task_hours_per_day on any one task, so several
  tasks move forward together instead of one swallowing every evening.
  Earliest-deadline-first is the classic rule that finishes everything on time whenever that is
  possible with one worker and splittable work; the daily caps make it a heuristic, which is why
  anything that still doesn't fit is reported as a shortfall rather than silently dropped.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from .config import QuantConfig, default_config
from .effort import task_hours
from .task import Task

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_MINUTES = 24 * 60


@dataclass(frozen=True)
class FreeBlock:
    """A recurring free block: weekday 0 = Monday, minutes after midnight, start < end."""

    weekday: int
    start: int
    end: int

    def __post_init__(self):
        if not (0 <= self.weekday <= 6 and 0 <= self.start < self.end <= DAY_MINUTES):
            raise ValueError("free block needs weekday 0-6 and 0 <= start < end <= 24:00")


@dataclass(frozen=True)
class Window:
    day: date
    start: int
    end: int

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class ReviewDue:
    """A batch of topics to review: placed on `day` or later, but before `before` (the exam)."""

    key: str
    title: str
    course_code: str
    day: date
    minutes: int
    before: date | None = None


@dataclass(frozen=True)
class StudyBlock:
    day: date
    start: int
    end: int
    kind: str  # "work" | "review"
    ref: str  # task id for work, review key for reviews
    title: str
    course_code: str
    due: date | None = None

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class Shortfall:
    task_id: int
    title: str
    course_code: str
    due: date
    hours_short: float


@dataclass
class Schedule:
    blocks: list[StudyBlock] = field(default_factory=list)
    shortfalls: list[Shortfall] = field(default_factory=list)
    missed_reviews: list[str] = field(default_factory=list)
    free_hours: float = 0.0
    planned_hours: float = 0.0


_BLOCK_RE = re.compile(r"^\s*([a-z]{3})[a-z]*\s+(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$", re.I)


def parse_block(text: str) -> FreeBlock:
    """'mon 18:00-21:00' -> FreeBlock(0, 1080, 1260). '24:00' is allowed as an end."""
    m = _BLOCK_RE.match(text)
    if not m or m.group(1).lower() not in DAYS:
        raise ValueError(f"can't read free block {text!r}; use e.g. 'mon 18:00-21:00'")
    h1, m1, h2, m2 = (int(m.group(i)) for i in range(2, 6))
    if m1 > 59 or m2 > 59:
        raise ValueError(f"bad minutes in {text!r}")
    return FreeBlock(DAYS.index(m.group(1).lower()), h1 * 60 + m1, h2 * 60 + m2)


def _subtract(spans: list[tuple[int, int]], cut: tuple[int, int]) -> list[tuple[int, int]]:
    a, b = cut
    out = []
    for s, e in spans:
        if b <= s or a >= e:
            out.append((s, e))
            continue
        if a > s:
            out.append((s, a))
        if b < e:
            out.append((b, e))
    return out


def free_windows(blocks: list[FreeBlock], now: datetime, days: int, busy: list[tuple[datetime, datetime]] = (), step: int = 15) -> list[Window]:
    """Free time from `now` (local, naive) for `days` days: weekly blocks minus busy intervals."""
    out: list[Window] = []
    for i in range(days):
        d = now.date() + timedelta(days=i)
        spans = sorted((b.start, b.end) for b in blocks if b.weekday == d.weekday())
        if i == 0:  # skip what's already gone today, rounded up to the next step
            spans = _subtract(spans, (0, math.ceil((now.hour * 60 + now.minute) / step) * step))
        midnight = datetime.combine(d, time())
        for s, e in busy:
            a = (s - midnight).total_seconds() / 60
            b = (e - midnight).total_seconds() / 60
            if b > 0 and a < DAY_MINUTES:
                spans = _subtract(spans, (max(0, math.floor(a)), min(DAY_MINUTES, math.ceil(b))))
        out += [Window(d, s, e) for s, e in sorted(spans) if e > s]
    return out


def schedule_study(
    tasks: list[Task],
    windows: list[Window],
    today: date,
    reviews: list[ReviewDue] = (),
    cfg: QuantConfig | None = None,
    multipliers: dict[str, float] | None = None,
    done_hours: dict[int, float] | None = None,
    until: date | None = None,
) -> Schedule:
    """`until` is the last day of the horizon (default: the last free window's day). Work due
    within the horizon that doesn't fit is a shortfall; work due later just waits."""
    cfg = cfg or default_config()
    sc = cfg.schedule
    buffer = timedelta(days=cfg.crunch.buffer_days)
    step, lo, hi = sc.step_minutes, sc.min_block_minutes, sc.max_block_minutes
    day_cap, task_cap = round(sc.max_hours_per_day * 60), round(sc.max_task_hours_per_day * 60)
    windows = sorted(windows, key=lambda w: (w.day, w.start))
    last_day = until or (windows[-1].day if windows else today)

    def up(m: float) -> int:
        return math.ceil(m / step - 1e-9) * step

    def down(m: float) -> int:
        return math.floor(m / step + 1e-9) * step

    work = [t for t in tasks if t.active]
    remaining = {t.id: up(max(0.0, task_hours(t, cfg, multipliers) - (done_hours or {}).get(t.id, 0.0)) * 60) for t in work}
    hours = {t.id: task_hours(t, cfg, multipliers) for t in work}

    def finish_by(t: Task) -> date:
        if t.due < today:
            return last_day  # overdue: any time, but first in line (see key)
        return max(today, t.due - buffer)

    def key(t: Task):
        return (0 if t.due < today else 1, finish_by(t), -max(0.0, t.weight or 0.0) / hours[t.id], t.due, t.id)

    work.sort(key=key)
    sched = Schedule(free_hours=round(sum(w.minutes for w in windows) / 60, 2))
    day_used: dict[date, int] = {}
    task_day: dict[tuple[int, date], int] = {}
    pending = sorted(reviews, key=lambda r: (r.day, r.key))

    for w in windows:
        cursor = w.start
        for r in list(pending):
            if r.day > w.day or (r.before is not None and w.day >= r.before):
                continue
            if w.end - cursor >= r.minutes and day_used.get(w.day, 0) + r.minutes <= day_cap:
                sched.blocks.append(StudyBlock(w.day, cursor, cursor + r.minutes, "review", r.key, r.title, r.course_code, r.before))
                cursor += r.minutes
                day_used[w.day] = day_used.get(w.day, 0) + r.minutes
                pending.remove(r)
        skip: set[int] = set()
        while True:
            room = down(min(w.end - cursor, day_cap - day_used.get(w.day, 0)))
            if room < min(lo, step):
                break
            pick = None
            for t in work:
                if t.id in skip or remaining[t.id] <= 0 or finish_by(t) < w.day:
                    continue
                want = min(remaining[t.id], hi)
                length = min(want, room, down(task_cap - task_day.get((t.id, w.day), 0)))
                if length >= lo or (length == want and length > 0):
                    pick = (t, length)
                    break
                skip.add(t.id)
            if pick is None:
                break
            t, length = pick
            sched.blocks.append(StudyBlock(w.day, cursor, cursor + length, "work", str(t.id), t.title, t.course_code, t.due))
            cursor += length
            remaining[t.id] -= length
            day_used[w.day] = day_used.get(w.day, 0) + length
            task_day[(t.id, w.day)] = task_day.get((t.id, w.day), 0) + length

    for t in work:
        if remaining[t.id] > 0 and finish_by(t) <= last_day:
            sched.shortfalls.append(Shortfall(t.id, t.title, t.course_code, t.due, round(remaining[t.id] / 60, 2)))
    sched.missed_reviews = [r.key for r in pending if r.before is not None and r.before <= last_day + timedelta(days=1)]
    sched.planned_hours = round(sum(b.minutes for b in sched.blocks) / 60, 2)
    sched.blocks.sort(key=lambda b: (b.day, b.start))
    return sched

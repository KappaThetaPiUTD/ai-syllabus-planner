"""quant.schedule: free windows and the greedy study-block scheduler."""
from datetime import date, datetime, timedelta

import pytest

from app.quant import FreeBlock, ReviewDue, Task, Window, free_windows, parse_block, schedule_study

MON = date(2026, 12, 7)  # a Monday


def d(n):
    return MON + timedelta(days=n)


def T(i, typ, due, weight=5.0, hours=None, **kw):
    return Task(id=i, title=f"{typ} {i}", type=typ, due=due, weight=weight, hours_override=hours, **kw)


def evenings(days=7, start=18 * 60, end=21 * 60):
    return [Window(d(i), start, end) for i in range(days)]


def per_task(s):
    out = {}
    for b in s.blocks:
        out[b.ref] = out.get(b.ref, 0) + b.minutes
    return out


# ---------------------------------------------------------------- parsing and free time

def test_parse_block():
    assert parse_block("mon 18:00-21:00") == FreeBlock(0, 1080, 1260)
    assert parse_block("Sunday 9:30 - 24:00") == FreeBlock(6, 570, 1440)
    for bad in ("funday 1:00-2:00", "mon 18:00", "mon 21:00-18:00", "mon 10:75-11:00"):
        with pytest.raises(ValueError):
            parse_block(bad)


def test_free_windows_cut_busy_and_past():
    blocks = [FreeBlock(0, 18 * 60, 21 * 60), FreeBlock(1, 18 * 60, 21 * 60)]
    busy = [(datetime(2026, 12, 8, 19, 0), datetime(2026, 12, 8, 19, 50))]
    now = datetime(2026, 12, 7, 18, 40)  # Monday evening, already started
    w = free_windows(blocks, now, days=2, busy=busy)
    assert w == [Window(d(0), 18 * 60 + 45, 21 * 60), Window(d(1), 18 * 60, 19 * 60), Window(d(1), 19 * 60 + 50, 21 * 60)]


def test_busy_spanning_midnight():
    blocks = [FreeBlock(0, 0, 120), FreeBlock(6, 22 * 60, 24 * 60)]
    busy = [(datetime(2026, 12, 6, 23, 0), datetime(2026, 12, 7, 1, 0))]  # Sun 23:00 - Mon 01:00
    w = free_windows(blocks, datetime(2026, 12, 6, 0, 0), days=2, busy=busy)
    assert w == [Window(date(2026, 12, 6), 22 * 60, 23 * 60), Window(MON, 60, 120)]


# ---------------------------------------------------------------- scheduling

def test_earliest_deadline_first_and_finishes_before_buffer():
    a = T(1, "homework", d(2), 3, hours=2)
    b = T(2, "homework", d(5), 3, hours=2)
    s = schedule_study([b, a], evenings(), MON)
    first = s.blocks[0]
    assert first.ref == "1" and first.day == d(0)
    assert all(bl.day < d(2) for bl in s.blocks if bl.ref == "1")  # done the day before it's due
    assert per_task(s) == {"1": 120, "2": 120}
    assert not s.shortfalls


def test_daily_caps_spread_big_tasks():
    s = schedule_study([T(1, "project", d(10), 20, hours=9)], evenings(10), MON)
    by_day = {}
    for b in s.blocks:
        by_day[b.day] = by_day.get(b.day, 0) + b.minutes
    assert max(by_day.values()) <= 120  # max 2h of one task per day
    assert sum(by_day.values()) == 540


def test_shortfall_reported_when_time_runs_out():
    s = schedule_study([T(1, "exam", d(2), 25, hours=10)], evenings(), MON)
    assert per_task(s)["1"] == 240  # 2 evenings before the buffer day, 2h cap each
    assert s.shortfalls[0].task_id == 1 and s.shortfalls[0].hours_short == 6


def test_overdue_goes_first_and_small_tasks_get_what_they_need():
    s = schedule_study([T(1, "homework", d(3), 3, hours=1), T(2, "reading", d(-1), 1, hours=0.25)], evenings(), MON)
    assert (s.blocks[0].ref, s.blocks[0].minutes) == ("2", 15)
    assert s.blocks[1].ref == "1"


def test_daily_total_cap_and_planned_hours():
    tasks = [T(i, "homework", d(6), 3, hours=3) for i in range(1, 5)]
    wins = [Window(d(i), 9 * 60, 22 * 60) for i in range(6)]
    s = schedule_study(tasks, wins, MON)
    by_day = {}
    for b in s.blocks:
        by_day[b.day] = by_day.get(b.day, 0) + b.minutes
    assert max(by_day.values()) <= 240
    assert s.planned_hours == 12 and not s.shortfalls


def test_reviews_first_and_never_after_the_exam():
    r1 = ReviewDue("exam:9", "Review 3 topics", "CS 3345", d(1), 30, before=d(3))
    r2 = ReviewDue("exam:8", "Review 2 topics", "MATH 2418", d(4), 20, before=d(4))  # due on exam day: too late
    s = schedule_study([T(1, "homework", d(6), 3, hours=1)], evenings(), MON, reviews=[r1, r2])
    rev = [b for b in s.blocks if b.kind == "review"]
    assert [(b.ref, b.day, b.start) for b in rev] == [("exam:9", d(1), 18 * 60)]
    assert s.missed_reviews == ["exam:8"]


def test_skips_done_and_no_windows():
    s = schedule_study([T(1, "homework", d(2), completed=True)], evenings(), MON)
    assert s.blocks == [] and s.shortfalls == []
    s = schedule_study([T(1, "homework", d(2), hours=1)], [], MON, until=d(6))
    assert s.blocks == [] and s.free_hours == 0 and s.shortfalls[0].hours_short == 1
    s = schedule_study([T(1, "homework", d(20), hours=1)], [], MON, until=d(6))
    assert s.shortfalls == []  # due after the horizon: not short yet


def test_calibrated_pace_changes_the_plan():
    fast = schedule_study([T(1, "homework", d(5), 3, hours_multiplier=0.5)], evenings(), MON)
    slow = schedule_study([T(1, "homework", d(5), 3, hours_multiplier=1.5)], evenings(), MON)
    assert per_task(slow)["1"] == 3 * per_task(fast)["1"]


def test_done_hours_are_subtracted():
    s = schedule_study([T(1, "project", d(6), 15, hours=6)], evenings(), MON, done_hours={1: 4})
    assert per_task(s)["1"] == 120

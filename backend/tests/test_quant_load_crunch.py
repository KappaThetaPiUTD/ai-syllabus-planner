"""quant.load, quant.crunch and quant.priority."""
from dataclasses import replace
from datetime import date, timedelta

import pytest

from app.quant import Task, default_config, detect_crunches, points_per_hour, spread, start_dates, task_hours, weekly_load

CFG = default_config()
MON = date(2026, 12, 7)  # a Monday


def d(n: int) -> date:
    return MON + timedelta(days=n)


def T(i, typ, due, weight=None, **kw) -> Task:
    return Task(id=i, title=f"{typ} {i}", type=typ, due=due, weight=weight, **kw)


# ---------------------------------------------------------------- spread / proximity

def test_spread_sums_to_one_and_ramps_toward_deadline():
    t = T(1, "project", d(20), 15.0)  # 14-day window crossing three weeks
    parts = spread(t, MON, CFG)
    assert sum(parts.values()) == pytest.approx(1.0)
    weeks = sorted(parts)
    assert parts[weeks[-1]] > parts[weeks[0]]  # more work closer to the deadline


def test_uniform_spread_when_ramp_is_zero():
    cfg = replace(CFG, load=replace(CFG.load, ramp=0.0))
    t = T(1, "project", d(13), 15.0)  # 14-day window = exactly two full weeks
    parts = spread(t, d(-30), cfg)
    assert list(parts.values()) == pytest.approx([0.5, 0.5])


def test_window_is_cut_at_today():
    t = T(1, "project", d(3), 15.0)  # would start 10 days ago; only Mon..Thu are left
    assert spread(t, MON, CFG) == {MON: pytest.approx(1.0)}


def test_overdue_lands_in_this_week_and_done_tasks_vanish():
    assert spread(T(1, "homework", d(-10), 3.0), MON, CFG) == {MON: 1.0}
    assert spread(T(2, "homework", d(5), 3.0, completed=True), MON, CFG) == {}
    assert spread(T(3, "homework", d(5), 3.0, dropped=True), MON, CFG) == {}


# ---------------------------------------------------------------- weekly load

def test_score_is_weight_times_hours_split_by_proximity():
    t = T(1, "homework", d(4), 3.0)  # 5-day window, entirely in week 0
    [w0] = weekly_load([t], MON, CFG)
    assert w0.score == pytest.approx(3.0 * task_hours(t, CFG))
    assert w0.hours == pytest.approx(task_hours(t, CFG)) and w0.heat == 100


def test_empty_weeks_are_included_and_empty_input_is_zero():
    rows = weekly_load([T(1, "exam", d(28), 20.0)], MON, CFG)  # due on a Monday
    assert len(rows) == 5 and rows[0].score == 0 and rows[0].heat == 0
    # the 7-day prep window is 6 days in the week before the due date and 1 day in its own week
    assert rows[-2].heat == 100 and 0 < rows[-1].heat < 100
    [only] = weekly_load([], MON, CFG)
    assert only.week_start == MON and only.score == 0 and only.heat == 0
    assert weekly_load([], MON, CFG, weeks=3) and all(r.score == 0 for r in weekly_load([], MON, CFG, weeks=3))


def test_zero_weight_counts_hours_but_not_score():
    [w] = weekly_load([T(1, "reading", d(1), 0.0)], MON, CFG)
    assert w.score == 0 and w.hours > 0 and w.heat == 0


def test_total_score_is_conserved_across_weeks():
    tasks = [T(1, "project", d(25), 20.0), T(2, "exam", d(12), 25.0), T(3, "homework", d(2), 3.0)]
    rows = weekly_load(tasks, MON, CFG)
    assert sum(r.score for r in rows) == pytest.approx(sum((t.weight or 0) * task_hours(t, CFG) for t in tasks), rel=1e-3)


def test_heat_reference_and_horizon():
    cfg = replace(CFG, load=replace(CFG.load, heat_reference=1000.0))
    [w] = weekly_load([T(1, "homework", d(3), 3.0)], MON, cfg)
    assert w.heat == round(100 * w.score / 1000)
    rows = weekly_load([T(1, "exam", d(60), 20.0)], MON, CFG, weeks=2)
    assert len(rows) == 2 and all(r.score == 0 for r in rows)  # deadline beyond the horizon


# ---------------------------------------------------------------- crunch + start dates

def test_two_high_weight_deadlines_in_a_week_is_a_crunch():
    tasks = [T(1, "exam", d(9), 25.0), T(2, "project", d(11), 20.0), T(3, "homework", d(10), 3.0)]
    [c] = detect_crunches(tasks, MON, CFG)
    assert c.task_ids == [1, 2] and (c.start, c.end) == (d(9), d(11)) and c.total_weight == 45.0


def test_no_crunch_when_spread_out_low_weight_or_done():
    assert detect_crunches([T(1, "exam", d(2), 25.0), T(2, "exam", d(20), 25.0)], MON, CFG) == []
    assert detect_crunches([T(1, "homework", d(2), 3.0), T(2, "homework", d(3), 3.0)], MON, CFG) == []
    assert detect_crunches([T(1, "exam", d(2), 25.0), T(2, "exam", d(3), 25.0, completed=True)], MON, CFG) == []
    assert detect_crunches([], MON, CFG) == []


def test_overlapping_windows_merge():
    tasks = [T(1, "exam", d(1), 20.0), T(2, "exam", d(6), 20.0), T(3, "exam", d(11), 20.0)]
    [c] = detect_crunches(tasks, MON, CFG)
    assert c.task_ids == [1, 2, 3]


def test_start_dates_work_backward_without_overlap():
    cap = CFG.crunch.hours_per_day  # 3h/day
    a = T(1, "homework", d(10), hours_override=6.0)  # finish d(9): needs d(8), d(9)
    b = T(2, "homework", d(10), hours_override=4.5)  # same deadline, placed before a: d(6) 1.5h? no -> d(7) 3h + d(6) 1.5h
    s = start_dates([a, b], MON, CFG)
    assert s[2].start_by == d(8) and s[1].start_by == d(6)  # ids sort last-first, so 2 is placed first
    hours_needed = 6.0 + 4.5
    days_used = (d(9) - min(x.start_by for x in s.values())).days + 1
    assert days_used == pytest.approx(hours_needed / cap, abs=1)


def test_partial_day_is_shared():
    a = T(1, "homework", d(10), hours_override=2.0)  # takes 2h of d(9)
    b = T(2, "homework", d(5), hours_override=1.0)  # finish d(4) < d(9): independent
    c = T(3, "homework", d(10), hours_override=1.0)  # placed first (higher id): 1h on d(9)
    s = start_dates([a, b, c], MON, CFG)
    assert s[3].start_by == d(9) and s[1].start_by == d(9) and s[2].start_by == d(4)


def test_late_flag_and_due_today():
    s = start_dates([T(1, "project", d(1), hours_override=12.0)], MON, CFG)
    assert s[1].start_by < MON and s[1].late_by_days == (MON - s[1].start_by).days
    s = start_dates([T(2, "quiz", MON, hours_override=1.0)], MON, CFG)
    assert s[2].start_by == MON and s[2].late_by_days == 0  # the buffer doesn't make today's work late


# ---------------------------------------------------------------- points per hour

def test_points_per_hour_ranking():
    tasks = [
        T(1, "homework", d(3), 3.0, hours_override=6.0),  # 0.5 /h
        T(2, "quiz", d(5), 5.0, hours_override=1.0),  # 5 /h
        T(3, "reading", d(2), 0.0),  # 0 /h, last
        T(4, "quiz", d(4), 5.0, hours_override=1.0),  # 5 /h, earlier due -> before 2
        T(5, "exam", d(-1), 30.0),  # past: excluded
        T(6, "exam", d(9), 30.0, dropped=True),  # dropped: excluded
    ]
    ranked = points_per_hour(tasks, MON, CFG)
    assert [p.task_id for p in ranked] == [4, 2, 1, 3]
    assert ranked[0].points_per_hour == 5.0 and ranked[-1].points_per_hour == 0
    assert [p.task_id for p in points_per_hour(tasks, MON, CFG, limit=2)] == [4, 2]
    assert points_per_hour([], MON, CFG) == []

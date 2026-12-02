"""quant.plan.plan_session."""
from datetime import date, timedelta

from app.quant import Task
from app.quant.plan import plan_session

MON = date(2026, 12, 7)


def d(n):
    return MON + timedelta(days=n)


def T(i, typ, due, weight=5.0, hours=None, **kw):
    return Task(id=i, title=f"{typ} {i}", type=typ, due=due, weight=weight, hours_override=hours, **kw)


def test_urgency_tiers_come_first():
    tasks = [
        T(1, "project", d(20), 20, hours=2),  # best value only
        T(2, "homework", d(1), 3, hours=1),  # due tomorrow
        T(3, "homework", d(-2), 3, hours=1),  # overdue
    ]
    plan = plan_session(tasks, MON, 3, )
    assert [p.task_id for p in plan] == [3, 2, 1]
    assert [p.reason for p in plan] == ["overdue", "due_soon", "best_value"]
    assert plan[0].late_by_days == 2


def test_fills_hours_in_half_hour_blocks_and_starts_big_tasks():
    plan = plan_session([T(1, "project", d(30), 20, hours=10)], MON, 2.7)
    assert len(plan) == 1 and plan[0].hours == 2.5 and plan[0].total_hours == 10


def test_behind_schedule_beats_better_value():
    big = T(1, "project", d(3), 10, hours=12)  # 12h at 3h/day before d(2): should have started already
    easy = T(2, "quiz", d(10), 10, hours=1)  # great points per hour, but no rush
    plan = plan_session([easy, big], MON, 1)
    assert plan[0].task_id == 1 and plan[0].reason == "behind"


def test_skips_done_dropped_and_ungraded_non_urgent():
    tasks = [
        T(1, "homework", d(2), 3, hours=1, completed=True),
        T(2, "homework", d(2), 3, hours=1, dropped=True),
        T(3, "reading", d(9), 0.0, hours=1),  # ungraded, not urgent
        T(4, "reading", d(0), 0.0, hours=1),  # ungraded but due today: in
    ]
    assert [p.task_id for p in plan_session(tasks, MON, 5)] == [4]


def test_no_time_or_no_tasks():
    assert plan_session([T(1, "homework", d(1))], MON, 0.25) == []
    assert plan_session([], MON, 4) == []


def test_zero_weight_never_divides_by_zero():
    plan = plan_session([T(1, "homework", d(0), 0.0, hours=1), T(2, "homework", d(0), None, hours=1)], MON, 3)
    assert {p.task_id for p in plan} == {1, 2}


def test_big_overdue_task_does_not_crowd_out_due_tomorrow():
    tasks = [T(1, "homework", d(-2), 4, hours=4.6), T(2, "homework", d(1), 3, hours=1.5)]
    plan = plan_session(tasks, MON, 3)
    assert [(p.task_id, p.hours) for p in plan] == [(1, 2.0), (2, 1.0)]  # pass 1 caps the first at 2h, the rest goes to the next
    plan = plan_session(tasks, MON, 6)
    assert dict((p.task_id, p.hours) for p in plan) == {1: 4.5, 2: 1.5}  # pass 2 tops the first one up


def test_tiny_tasks_get_their_whole_estimate():
    plan = plan_session([T(1, "reading", d(0), 1, hours=0.25), T(2, "homework", d(1), 3, hours=1)], MON, 2)
    assert dict((p.task_id, p.hours) for p in plan) == {1: 0.25, 2: 1}

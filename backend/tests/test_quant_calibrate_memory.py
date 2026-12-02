"""quant.calibrate and quant.memory."""
import math
from datetime import date, timedelta

import pytest

from app.quant import Task, TimeSample, TopicState, calibrate, next_due, plan_reviews, retention, review, task_hours
from app.quant.memory import interval_days

D0 = date(2026, 12, 1)


# ---------------------------------------------------------------- calibration

def test_no_data_means_no_change():
    c = calibrate([])
    assert c.overall == 1.0 and c.samples == 0
    assert all(p.multiplier == 1.0 and p.samples == 0 for p in c.types.values())
    assert c.types["homework"].low < 1 < c.types["homework"].high  # but unsure


def test_hand_computed_posterior():
    # three homeworks that each took twice the estimate: x = ln 2 each
    c = calibrate([TimeSample("homework", 2, 4)] * 3)
    x = math.log(2)
    s2, ts2, tt2 = 0.25, 0.16, 0.09
    prec_s = 1 / ts2 + 3 / (s2 + tt2)
    m_s = (3 * x / (s2 + tt2)) / prec_s
    prior = tt2 + 1 / prec_s
    m_t = (m_s / prior + 3 * x / s2) / (1 / prior + 3 / s2)
    assert c.overall == pytest.approx(math.exp(m_s), abs=1e-3)
    assert c.types["homework"].multiplier == pytest.approx(math.exp(m_t), abs=1e-3)
    assert 1.7 < c.types["homework"].multiplier < 2  # pulled toward 2, not all the way
    # a type never answered moves with the student's overall pace, but less than homework
    assert c.types["exam"].multiplier == pytest.approx(c.overall, abs=1e-3)
    assert 1 < c.types["exam"].multiplier < c.types["homework"].multiplier


def test_more_answers_more_certainty():
    few = calibrate([TimeSample("project", 10, 5)] * 2).types["project"]
    many = calibrate([TimeSample("project", 10, 5)] * 20).types["project"]
    assert many.multiplier < few.multiplier < 1  # faster than estimated
    assert many.multiplier == pytest.approx(0.5, abs=0.05)
    assert (many.high - many.low) < (few.high - few.low)


def test_outliers_and_bad_answers_are_tamed():
    c = calibrate([TimeSample("reading", 1, 1000), TimeSample("reading", 1, 0), TimeSample("reading", 0, 3), TimeSample("reading", 1, float("nan"))])
    assert c.samples == 1  # only the first counts, clipped to 5x
    assert c.types["reading"].multiplier < 3
    # 200 answers of "1000x longer": each clipped to 5x, and the multiplier capped at 3x
    assert calibrate([TimeSample("homework", 1, 1000)] * 200).types["homework"].multiplier == 3.0


def test_unknown_type_counts_as_other():
    assert calibrate([TimeSample("essay", 2, 4)]).types["other"].samples == 1


def test_multiplier_flows_into_estimates():
    t = Task(1, "HW", "homework", D0, weight=3.0)
    slow = Task(1, "HW", "homework", D0, weight=3.0, hours_multiplier=1.5)
    assert task_hours(slow) == pytest.approx(task_hours(t) * 1.5)
    assert task_hours(slow, multipliers={"homework": 1.0}) == task_hours(t)  # explicit dict wins
    assert task_hours(Task(1, "HW", "homework", D0, hours_override=2, hours_multiplier=3)) == 2  # student's own estimate wins


# ---------------------------------------------------------------- forgetting curve

def test_retention_curve():
    assert retention(2, 0) == 1.0
    assert retention(2, 2) == pytest.approx(math.exp(-1))
    assert retention(10, 3) > retention(2, 3)
    assert interval_days(2.0, 0.8) == 1  # -2 ln 0.8 = 0.45 -> 1 day
    assert interval_days(20.0, 0.8) == 5  # 4.46 -> 5


def test_first_review_and_lapse():
    s = review(TopicState(), D0, "good")
    assert s == TopicState(2.0, D0)
    assert review(TopicState(), D0, "easy").stability == 4.0
    assert review(TopicState(10, D0), D0 + timedelta(days=3), "forgot").stability == pytest.approx(4.0)
    assert review(TopicState(0.6, D0), D0 + timedelta(days=1), "forgot").stability == 0.5  # floor


def test_spacing_effect():
    s = TopicState(2.0, D0)
    cram = review(s, D0, "good")  # same day: recall 1.0, no gain
    assert cram.stability == pytest.approx(2.0)
    on_time = review(s, D0 + timedelta(days=1), "good")  # R = e^-0.5 = 0.61 < 0.8: full growth
    assert on_time.stability == pytest.approx(5.0)
    # recall 0.9 at review time (halfway to the 0.8 threshold): half the growth, 2 * 1.75
    s20 = TopicState(20.0, D0)
    days = round(-20.0 * math.log(0.9))  # 2 days -> R = e^-0.1 = 0.905
    r = math.exp(-days / 20)
    expected = 20 * (1 + 1.5 * (1 - r) / 0.2)
    assert review(s20, D0 + timedelta(days=days), "good").stability == pytest.approx(expected)
    assert 1.6 < expected / 20 < 1.8


def test_bad_grade():
    with pytest.raises(ValueError):
        review(TopicState(), D0, "meh")


def test_next_due():
    assert next_due(TopicState(), D0) == D0  # never studied: now
    assert next_due(TopicState(20.0, D0), D0) == D0 + timedelta(days=5)
    assert next_due(TopicState(2.0, D0 - timedelta(days=10)), D0) == D0  # overdue: today


def test_plan_before_exam_expands_intervals_and_hits_target():
    exam = D0 + timedelta(days=21)
    plan = plan_reviews(TopicState(2.0, D0), D0, exam)
    gaps = [(b - a).days for a, b in zip(plan.dates, plan.dates[1:])]
    assert plan.dates[0] == D0 + timedelta(days=1)
    assert all(d < exam for d in plan.dates)
    assert gaps == sorted(gaps)  # spaced further and further apart
    assert plan.retention_at_exam >= 0.9
    assert plan.retention_at_exam_now < 0.01  # stop now and it's gone by exam day


def test_plan_adds_review_the_day_before():
    exam = D0 + timedelta(days=6)
    plan = plan_reviews(TopicState(30.0, D0), D0, exam)  # very stable: due again in 7 days
    assert plan.dates == [exam - timedelta(days=1)]
    assert plan.retention_at_exam >= 0.9


def test_plan_without_exam_or_unstudied():
    assert plan_reviews(TopicState(2.0, D0), D0).dates == [D0 + timedelta(days=1)]
    p = plan_reviews(TopicState(), D0, D0 + timedelta(days=10))
    assert p.dates[0] == D0 and p.retention_at_exam_now is None and p.retention_at_exam >= 0.9

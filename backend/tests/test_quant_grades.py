"""quant.grades (current grade, drop-lowest, missing weights, what-if) and quant.forecast."""
import pytest

from app.quant import GradeCategory, Prior, ScoreItem, forecast, summarize, what_if
from app.quant.forecast import category_params, letter_probabilities
from app.quant.grades import category_percent, effective_weights, final_grade


def S(earned, possible=100.0, excused=False):
    return ScoreItem(earned, possible, excused)


def todo(possible=100.0):
    return ScoreItem(None, possible)


# ---------------------------------------------------------------- current grade

def test_points_based_category_and_weighted_current_grade():
    cats = [
        GradeCategory("Homework", 40, [S(9, 10), S(8, 10), todo(10)]),  # 17/20 = 85%
        GradeCategory("Exams", 60, [S(70), todo()]),  # 70%
    ]
    s = summarize(cats)
    assert [c.percent for c in s.categories] == [85.0, 70.0]
    assert s.current == pytest.approx((40 * 85 + 60 * 70) / 100)
    assert [c.remaining for c in s.categories] == [1, 1] and s.warnings == []


def test_drop_lowest_and_never_drop_everything():
    assert category_percent([(50, 100), (90, 100), (100, 100)], 1) == 95.0
    assert category_percent([(50, 100), (90, 100)], 5) == 90.0  # keeps at least one item
    # drop by lowest PERCENT (40/100 = 40%), not lowest points (5/10 = 50% stays)
    assert category_percent([(5, 10), (40, 100), (100, 100)], 1) == pytest.approx(105 / 110 * 100)


def test_excused_items_and_bonus_points():
    cats = [GradeCategory("HW", 100, [S(80), S(0, excused=True), S(5, 0)])]  # excused ignored; 5 bonus points
    assert summarize(cats).current == 85.0


def test_nothing_graded_yet():
    s = summarize([GradeCategory("Exams", 100, [todo(), todo()])])
    assert s.current is None and s.categories[0].remaining == 2


def test_missing_weights_share_the_rest():
    cats = [GradeCategory("Exams", 60, []), GradeCategory("Quizzes", None, []), GradeCategory("Labs", None, [])]
    w, warn = effective_weights(cats)
    assert w == [60, 20, 20] and "assumed 20.0%" in warn[0]


def test_missing_weights_when_known_already_100():
    w, warn = effective_weights([GradeCategory("Exams", 100, []), GradeCategory("Bonus", None, [])])
    assert w == [100, 0] and "count as 0" in warn[0]


def test_zero_and_odd_weight_totals():
    cats = [GradeCategory("A", 0, [S(10)]), GradeCategory("B", 50, [S(80)])]
    s = summarize(cats)
    assert s.current == 80.0  # zero-weight category doesn't count
    assert any("add up to 50%" in x for x in s.warnings)  # rescaled, not capped at 50
    s0 = summarize([GradeCategory("A", 0, [S(90)])])
    assert s0.current is None and any("All category weights are 0" in x for x in s0.warnings)


def test_empty_course():
    s = summarize([])
    assert s.current is None and s.categories == [] and s.warnings == []


# ---------------------------------------------------------------- what-if

def test_required_score_matches_hand_math():
    # 50% done at 80%, 50% left: need x with 0.5*80 + 0.5*x = 90 -> x = 100
    cats = [GradeCategory("Done", 50, [S(80)]), GradeCategory("Final", 50, [todo()])]
    r = what_if(cats, 90)
    assert r.reachable and r.required == pytest.approx(100, abs=0.02)
    r85 = what_if(cats, 85)
    assert r85.required == pytest.approx(90, abs=0.02) and r85.floor == 40 and r85.ceiling == 90


def test_unreachable_and_already_secured():
    cats = [GradeCategory("Done", 80, [S(100)]), GradeCategory("Final", 20, [todo()])]
    assert what_if(cats, 80).already_secured and what_if(cats, 80).required == 0.0
    cats2 = [GradeCategory("Done", 80, [S(50)]), GradeCategory("Final", 20, [todo()])]
    r = what_if(cats2, 90)
    assert not r.reachable and r.required is None and r.ceiling == 60


def test_what_if_with_drop_lowest():
    # 3 quizzes, drop 1: 40 and 100 graded, one left. Scoring >= 40 on it drops the 40.
    cats = [GradeCategory("Quizzes", 100, [S(40), S(100), todo()], drop_lowest=1)]
    r = what_if(cats, 90)
    # best 2 of {40, 100, x}: for x >= 40 the grade is (100 + x) / 2 -> need x = 80
    assert r.required == pytest.approx(80, abs=0.02)


def test_empty_weighted_category_is_future_work():
    cats = [GradeCategory("Exams", 50, [S(80)]), GradeCategory("Participation", 50, [])]
    assert what_if(cats, 90).required == pytest.approx(100, abs=0.02)
    assert summarize(cats).current == 80.0  # but today's grade ignores it


def test_no_remaining_work():
    cats = [GradeCategory("All", 100, [S(91)])]
    r = what_if(cats, 90)
    assert r.required is None and r.already_secured and r.reachable
    assert not what_if(cats, 95).reachable


def test_final_grade_with_per_item_fill():
    cats = [GradeCategory("HW", 100, [S(100), todo(), todo()])]
    w, _ = effective_weights(cats)
    assert final_grade(cats, w, {0: [50.0, 80.0]}) == pytest.approx(230 / 3)


# ---------------------------------------------------------------- forecast

def test_prior_shrinkage():
    m0, v0, n0 = category_params([], Prior(0.8, 0.1, 3))
    assert m0 == pytest.approx(0.8) and n0 == 0 and v0 == pytest.approx(0.01)
    m, _, n = category_params([1.0] * 30, Prior(0.8, 0.1, 3))
    assert n == 30 and m == pytest.approx((3 * 0.8 + 30) / 33)  # lots of data dominates the prior


def test_forecast_is_seeded_bounded_and_sums_to_one():
    cats = [GradeCategory("HW", 40, [S(95), S(90), todo(), todo()]), GradeCategory("Exams", 60, [S(85), todo()])]
    a = forecast(cats, sims=2000, seed=1)
    b = forecast(cats, sims=2000, seed=1)
    assert a == b  # reproducible
    assert 0 <= a.p10 <= a.p50 <= a.p90 <= 100
    assert sum(a.letters.values()) == pytest.approx(1.0)
    assert sum(share for _, share in a.histogram) == pytest.approx(1.0)
    assert 80 < a.mean < 95  # strong student so far


def test_forecast_tracks_past_performance():
    strong = [GradeCategory("Exams", 100, [S(98), S(96), S(97), todo()])]
    weak = [GradeCategory("Exams", 100, [S(55), S(60), S(58), todo()])]
    assert forecast(strong, sims=1500).letters["A"] > 0.8
    assert forecast(weak, sims=1500).letters["A"] < 0.05


def test_forecast_with_no_data_uses_prior():
    f = forecast([GradeCategory("Everything", 100, [todo(), todo()])], prior=Prior(0.82, 0.12, 3), sims=3000)
    assert f.mean == pytest.approx(82, abs=3)


def test_forecast_when_nothing_is_left():
    f = forecast([GradeCategory("All", 100, [S(91)])])
    assert f.deterministic and f.mean == 91 and f.letters["A"] == 1.0


def test_letter_probabilities_boundaries():
    p = letter_probabilities([90.0, 89.99, 59.9, 100.5], {"A": 90, "B": 80, "F": 0})
    assert p == {"A": 0.5, "B": 0.25, "F": 0.25}


def test_bonus_adds_on_top_and_never_lowers():
    from app.quant.grades import GradeCategory, ScoreItem, summarize, what_if

    cats = [GradeCategory("Exams", 100, [ScoreItem(80)]), GradeCategory("Extra credit", 5, [ScoreItem(None)], bonus=True)]
    assert summarize(cats).current == 80 and summarize(cats).warnings == []
    w = what_if(cats, 84)
    assert w.reachable and w.ceiling == 85  # 80 + 5 bonus at most
    cats[1].items = [ScoreItem(0)]
    assert summarize(cats).current == 80  # a zero bonus doesn't hurt

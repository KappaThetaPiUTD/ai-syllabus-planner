"""quant.effort and quant.weights."""
import math
from pathlib import Path

import pytest

from app.quant import Category, Task, WeightInput, estimate_hours, load_config, parse_categories, parse_weight, resolve_weights, task_hours
from app.quant.config import DEFAULTS_PATH, default_config

CFG = default_config()


# ---------------------------------------------------------------- effort

def test_reference_weight_gives_base_hours():
    for t in CFG.effort.base_hours:
        assert estimate_hours(t, CFG.effort.reference_weight[t]) == CFG.effort.base_hours[t]


def test_square_root_growth_with_weight():
    # elasticity 0.5: 4x the reference weight -> 2x the hours (homework: ref 3%, base 4h)
    assert estimate_hours("homework", 12.0) == pytest.approx(8.0)
    assert estimate_hours("homework", 0.75) == pytest.approx(2.0)


def test_unknown_zero_and_bad_weights():
    assert estimate_hours("exam", None) == CFG.effort.base_hours["exam"]
    assert estimate_hours("exam", 0) == CFG.effort.base_hours["exam"] * CFG.effort.ungraded_factor
    assert estimate_hours("exam", -5) == CFG.effort.base_hours["exam"] * CFG.effort.ungraded_factor
    assert estimate_hours("exam", math.nan) == CFG.effort.base_hours["exam"]


def test_clipping_and_unknown_type():
    assert estimate_hours("reading", 0.0001) == CFG.effort.min_hours
    assert estimate_hours("project", 100000) == CFG.effort.max_hours
    assert estimate_hours("mystery", None) == CFG.effort.base_hours["other"]


def test_multiplier_and_override():
    assert estimate_hours("homework", 3.0, multiplier=1.5) == 6.0
    assert estimate_hours("homework", 3.0, multiplier=0) == 4.0  # invalid multiplier ignored
    t = Task(1, "HW", "homework", __import__("datetime").date(2030, 1, 1), weight=3.0, hours_override=2.5)
    assert task_hours(t, multipliers={"homework": 3.0}) == 2.5  # the student's own estimate wins


def test_config_validation(tmp_path: Path):
    bad = DEFAULTS_PATH.read_text().replace("ramp = 0.6", "ramp = 1.5")
    p = tmp_path / "bad.toml"
    p.write_text(bad)
    with pytest.raises(ValueError):
        load_config(p)
    missing = DEFAULTS_PATH.read_text().replace("reading = 1.5, ", "", 1)
    p.write_text(missing)
    with pytest.raises(ValueError):
        load_config(p)


# ---------------------------------------------------------------- weights

@pytest.mark.parametrize(
    "text,expected",
    [("20%", 20.0), ("20", 20.0), ("12.5 percent", 12.5), ("0.2", 20.0), ("0.5%", 0.5), ("50 pts", None), ("", None), (None, None), ("abc", None), ("150%", None)],
)
def test_parse_weight(text, expected):
    assert parse_weight(text) == expected


def test_parse_categories_skips_bad_rows():
    cats = parse_categories([{"category": "Exams", "weight": "40%", "drop_lowest": 1}, {"category": "", "weight": "10%"}, {"category": "Bonus", "weight": "lots"}])
    assert cats == [Category("Exams", 40.0, 1)]


def test_explicit_beats_category():
    r = resolve_weights([WeightInput(1, "Exam 1", "exam", "25%")], [Category("Exams", 40.0)])
    assert r[1].weight == 25.0 and r[1].source == "explicit"


def test_item_that_is_its_own_category():
    cats = [Category("Midterm Exam", 25.0), Category("Final Exam", 20.0), Category("Homework", 30.0)]
    items = [WeightInput(1, "Midterm Exam", "exam"), WeightInput(2, "Final Exam", "exam"), WeightInput(3, "Homework 1", "homework"), WeightInput(4, "Homework 2", "homework")]
    r = resolve_weights(items, cats)
    assert (r[1].weight, r[1].category) == (25.0, "Midterm Exam")
    assert (r[2].weight, r[2].category) == (20.0, "Final Exam")
    assert r[3].weight == r[4].weight == 15.0  # 30% shared by 2 homeworks


def test_category_split_and_drop_lowest_expected_weight():
    items = [WeightInput(i, f"Quiz {i}", "quiz") for i in range(1, 6)]
    plain = resolve_weights(items, [Category("Quizzes", 10.0)])
    dropped = resolve_weights(items, [Category("Quizzes", 10.0, drop_lowest=1)])
    assert all(v.weight == 2.0 for v in plain.values())
    # dropping the lowest doesn't change the EXPECTED weight per quiz: W/(n-k) * (n-k)/n = W/n
    assert all(v.weight == 2.0 for v in dropped.values())


def test_dropping_everything_gives_zero():
    items = [WeightInput(1, "Quiz 1", "quiz"), WeightInput(2, "Quiz 2", "quiz")]
    r = resolve_weights(items, [Category("Quizzes", 10.0, drop_lowest=2)])
    assert r[1].weight == r[2].weight == 0.0


def test_zero_weight_category():
    r = resolve_weights([WeightInput(1, "Reading 1", "reading")], [Category("Reading responses", 0.0)])
    assert r[1].weight == 0.0 and r[1].source == "category"


def test_ungraded_when_breakdown_is_complete_else_default():
    full = [Category("Exams", 60.0), Category("Homework", 40.0)]
    assert resolve_weights([WeightInput(1, "Read ch. 3", "reading")], full)[1].source == "ungraded"
    partial = [Category("Exams", 60.0)]
    r = resolve_weights([WeightInput(1, "Read ch. 3", "reading")], partial)[1]
    assert r.source == "default" and r.weight == CFG.weights.default_weight["reading"]
    assert resolve_weights([WeightInput(1, "Lab 1", "lab")], [])[1].source == "default"


def test_type_category_matching_prefers_unclaimed_and_title_words():
    cats = [Category("Final Exam", 30.0), Category("Exams", 40.0)]
    items = [WeightInput(1, "Final Exam", "exam"), WeightInput(2, "Exam 1", "exam"), WeightInput(3, "Exam 2", "exam")]
    r = resolve_weights(items, cats)
    assert r[1].weight == 30.0 and r[2].weight == r[3].weight == 20.0 and r[2].category == "Exams"


def test_empty_inputs():
    assert resolve_weights([], []) == {}
    assert resolve_weights([], [Category("Exams", 50.0)]) == {}

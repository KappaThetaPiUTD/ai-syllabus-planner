"""Bridge between stored grades and quant.grades / quant.forecast."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Course, GradeEntry, GradingCategory
from ..quant import Category, GradeCategory, ScoreItem, WeightInput, default_config, resolve_weights
from ..quant.forecast import Prior
from .insights import course_categories

DEFAULT_POSSIBLE = 100.0


def ensure_categories(db: Session, course: Course) -> list[GradingCategory]:
    """First time grades are opened for a course, copy its categories from the syllabus breakdown."""
    if not course.grading_categories:
        for i, c in enumerate(course_categories(course)):
            db.add(GradingCategory(course_id=course.id, name=c.name[:120], weight=c.weight, drop_lowest=c.drop_lowest, position=i))
        db.commit()
        db.refresh(course)
    return list(course.grading_categories)


def remaining_from_deadlines(course: Course, cats: list[GradingCategory]) -> dict[int, int]:
    """How many of the course's deadlines in each category have no grade yet (= future graded work).

    Deadlines are matched to categories the same way the planner resolves weights.
    """
    linked = {g.event_id for g in course.grade_entries if g.event_id is not None}
    events = [e for e in course.events if e.confirmed and e.listing == "deadline" and e.id not in linked]
    if not events or not cats:
        return {}
    quant_cats = [Category(c.name, c.weight if c.weight is not None else 0.0, c.drop_lowest) for c in cats]
    resolved = resolve_weights([WeightInput(e.id, e.title, e.type, "") for e in events], quant_cats)
    by_name = {c.name: c.id for c in cats}
    out: dict[int, int] = {}
    for e in events:
        r = resolved[e.id]
        if r.source == "category" and r.category in by_name:
            out[by_name[r.category]] = out.get(by_name[r.category], 0) + 1
    return out


def to_quant(course: Course, cats: list[GradingCategory]) -> list[GradeCategory]:
    """Stored categories + entries (+ ungraded deadlines as remaining items) -> quant categories."""
    extra = remaining_from_deadlines(course, cats)
    out = []
    for c in cats:
        entries = [g for g in course.grade_entries if g.category_id == c.id]
        items = [ScoreItem(g.score, g.max_score, g.excused) for g in entries]
        graded_possible = [g.max_score for g in entries if g.score is not None and g.max_score > 0]
        typical = sum(graded_possible) / len(graded_possible) if graded_possible else DEFAULT_POSSIBLE
        items += [ScoreItem(None, typical) for _ in range(extra.get(c.id, 0))]
        out.append(GradeCategory(c.name, c.weight, items, c.drop_lowest))
    return out


def prior() -> Prior:
    g = default_config().grades
    return Prior(g.prior_mean, g.prior_sd, g.prior_strength)


def entry_out(g: GradeEntry) -> dict:
    return {
        "id": g.id,
        "category_id": g.category_id,
        "event_id": g.event_id,
        "title": g.title,
        "score": g.score,
        "max_score": g.max_score,
        "excused": g.excused,
        "source": g.source,
    }

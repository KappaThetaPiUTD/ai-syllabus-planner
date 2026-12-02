"""Grades: categories, entries, current grade, what-if and Monte Carlo forecast.

Scores are student records (FERPA): they're encrypted at rest and never logged.
"""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import GradeEntry, GradingCategory, User
from ..quant import default_config, forecast, summarize, what_if
from ..schemas import GradeEntryIn, GradeEntryUpdate, GradingCategoryIn
from ..services.grades import ensure_categories, entry_out, prior, remaining_from_deadlines, to_quant
from .common import get_course, get_event

router = APIRouter(tags=["grades"])


def _get_entry(db: Session, user: User, entry_id: int) -> GradeEntry:
    g = db.get(GradeEntry, entry_id)
    if g is None or g.course.user_id != user.id:
        raise HTTPException(404, "Grade not found")
    return g


def _check_refs(db: Session, user: User, course_id: int, category_id: int | None, event_id: int | None) -> None:
    if category_id is not None:
        c = db.get(GradingCategory, category_id)
        if c is None or c.course_id != course_id:
            raise HTTPException(400, "That category isn't part of this course.")
    if event_id is not None and get_event(db, user, event_id).course_id != course_id:
        raise HTTPException(400, "That deadline isn't part of this course.")


@router.get("/api/courses/{course_id}/grades")
def course_grades(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = get_course(db, user, course_id)
    cats = ensure_categories(db, course)
    summary = summarize(to_quant(course, cats))
    pending = remaining_from_deadlines(course, cats)
    return {
        "current": summary.current,
        "weights_total": summary.weights_total,
        "warnings": summary.warnings,
        "categories": [
            {
                "id": c.id,
                "name": c.name,
                "weight": c.weight,
                "weight_used": r.weight,
                "drop_lowest": c.drop_lowest,
                "bonus": bool(c.bonus),
                "percent": r.percent,
                "graded": r.graded,
                "remaining": r.remaining,
                "remaining_deadlines": pending.get(c.id, 0),
            }
            for c, r in zip(cats, summary.categories)
        ],
        "entries": [entry_out(g) for g in sorted(course.grade_entries, key=lambda g: g.id)],
    }


@router.put("/api/courses/{course_id}/grades/categories")
def set_categories(course_id: int, body: list[GradingCategoryIn], user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Replace the course's categories. Rows with an id are updated, new ones added, missing ones removed
    (their grades stay, without a category)."""
    course = get_course(db, user, course_id)
    existing = {c.id: c for c in ensure_categories(db, course)}
    keep: set[int] = set()
    for i, c in enumerate(body):
        if c.id is not None:
            row = existing.get(c.id)
            if row is None:
                raise HTTPException(400, f"Category {c.id} isn't part of this course.")
            row.name, row.weight, row.drop_lowest, row.position, row.bonus = c.name, c.weight, c.drop_lowest, i, c.bonus
            keep.add(row.id)
        else:
            db.add(GradingCategory(course_id=course.id, name=c.name, weight=c.weight, drop_lowest=c.drop_lowest, position=i, bonus=c.bonus))
    for cid, row in existing.items():
        if cid not in keep:
            for g in row.entries:
                g.category_id = None
            db.delete(row)
    db.commit()
    db.refresh(course)
    return course_grades(course_id, user, db)


@router.post("/api/courses/{course_id}/grades/entries")
def add_entry(course_id: int, body: GradeEntryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = get_course(db, user, course_id)
    _check_refs(db, user, course.id, body.category_id, body.event_id)
    g = GradeEntry(course_id=course.id, source="manual", **body.model_dump())
    db.add(g)
    db.commit()
    db.refresh(g)
    return entry_out(g)


@router.patch("/api/grades/entries/{entry_id}")
def update_entry(entry_id: int, body: GradeEntryUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    g = _get_entry(db, user, entry_id)
    changes = body.model_dump(exclude_unset=True)
    if "category_id" in changes:
        _check_refs(db, user, g.course_id, changes["category_id"], None)
    for k, v in changes.items():
        setattr(g, k, v)
    db.commit()
    db.refresh(g)
    return entry_out(g)


@router.delete("/api/grades/entries/{entry_id}")
def delete_entry(entry_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_get_entry(db, user, entry_id))
    db.commit()
    return {"ok": True}


@router.get("/api/courses/{course_id}/grades/what-if")
def grade_what_if(course_id: int, target: float = Query(90.0, ge=0, le=150), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The score needed on all remaining work to finish at `target` %."""
    course = get_course(db, user, course_id)
    return asdict(what_if(to_quant(course, ensure_categories(db, course)), target))


@router.get("/api/courses/{course_id}/grades/forecast")
def grade_forecast(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Distribution of the final grade and the chance of each letter, by Monte Carlo."""
    course = get_course(db, user, course_id)
    g = default_config().grades
    letters = course_letters(course) or g.letters
    f = forecast(to_quant(course, ensure_categories(db, course)), prior=prior(), sims=g.simulations, seed=course.id, letters=letters)
    return asdict(f)


def course_letters(course) -> dict[str, float] | None:
    """The course's own letter scale from its syllabus, if it gave one (plus F at 0)."""
    import json

    try:
        scale = json.loads(course.policy or "{}").get("letter_scale") or []
        out = {str(x["letter"])[:3]: float(x["min"]) for x in scale if x.get("letter")}
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if not out:
        return None
    out.setdefault("F", 0.0)
    return out

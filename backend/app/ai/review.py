"""The review queue: low-confidence fields and anomalies the student confirms, fixes or removes.

An item is created for every extracted value with confidence below the threshold (default 0.75)
that actually made it into the student's data, plus one per anomaly from `checks`. Acting on an
item writes the student's answer back to the course, grading category or deadline it points at.
"""
from __future__ import annotations

import json
from datetime import date, time

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Course, Event, GradingCategory, ReviewItem, Syllabus
from ..quant import parse_weight
from .checks import Anomaly
from .schema import EVENT_TYPES, Extraction

COURSE_LABELS = {
    "code": "Course code", "name": "Course name", "instructor": "Instructor", "instructor_email": "Instructor email",
    "semester": "Semester", "school": "School", "location": "Room", "meeting_times": "Class times",
    "office_hours": "Office hours", "description": "Course description",
}
EVENT_FIELDS = ("title", "type", "date", "time", "weight")
EVENT_LABELS = {"title": "Name", "type": "Type", "date": "Date", "time": "Time", "weight": "Grade weight"}
REQUIRED_EVENT_FIELDS = {"title", "type", "date"}  # can be fixed but not removed


def build_items(
    ex: Extraction,
    syllabus: Syllabus,
    course: Course,
    applied_course_fields: set[str],
    events_by_index: dict[int, Event],
    anomalies: list[Anomaly],
    threshold: float,
) -> list[ReviewItem]:
    items: list[ReviewItem] = []

    def add(kind: str, field: str, label: str, value: str, confidence: float, event: Event | None = None, message: str = "") -> None:
        items.append(
            ReviewItem(
                syllabus_id=syllabus.id, course_id=course.id, event_id=event.id if event else None, kind=kind,
                field=field, label=label[:255], value=value[:2000], confidence=round(confidence, 3), message=message[:500],
            )
        )

    for k in applied_course_fields:
        f = getattr(ex.course, k)
        if f.value and f.confidence < threshold:
            add("course", k, COURSE_LABELS.get(k, k), f.value, f.confidence)

    for c in ex.grading.categories:
        if c.confidence < threshold:
            add("category", c.name, f"Weight of \"{c.name}\"", c.weight, c.confidence)
    if ex.grading.late_policy.value and ex.grading.late_policy.confidence < threshold:
        add("policy", "late_policy", "Late-work policy", ex.grading.late_policy.value, ex.grading.late_policy.confidence)

    for i, ev in events_by_index.items():
        e = ex.events[i]
        for f in EVENT_FIELDS:
            fv = getattr(e, f)
            if fv.confidence < threshold and (fv.value or f in REQUIRED_EVENT_FIELDS):
                add("event", f, f"{EVENT_LABELS[f]} of \"{ev.title}\"", fv.value, fv.confidence, ev)

    for a in anomalies:
        add("anomaly", a.code, a.field or a.code, "", 0.0, message=a.message)
    return items


def item_out(r: ReviewItem) -> dict:
    return {
        "id": r.id, "syllabus_id": r.syllabus_id, "course_id": r.course_id, "event_id": r.event_id, "kind": r.kind,
        "field": r.field, "label": r.label, "value": r.value, "confidence": r.confidence, "status": r.status,
        "message": r.message, "removable": not (r.kind == "event" and r.field in REQUIRED_EVENT_FIELDS),
    }


def _set_category_weight(db: Session, course: Course, name: str, weight_text: str | None) -> None:
    """Update (or with None remove) a category in both the syllabus breakdown and the grades table."""
    try:
        grading = json.loads(course.grading or "[]")
    except ValueError:
        grading = []
    if weight_text is None:
        grading = [g for g in grading if g.get("category") != name]
    else:
        for g in grading:
            if g.get("category") == name:
                g["weight"] = weight_text
    course.grading = json.dumps(grading)
    row = db.query(GradingCategory).filter(GradingCategory.course_id == course.id, GradingCategory.name == name).one_or_none()
    if row is not None:
        if weight_text is None:
            for e in row.entries:
                e.category_id = None
            db.delete(row)
        else:
            row.weight = parse_weight(weight_text)


def _apply_event(ev: Event, field: str, value: str | None) -> None:
    if field == "date":
        try:
            ev.due_date = date.fromisoformat(str(value)[:10])
        except ValueError as exc:
            raise HTTPException(400, "Use a date like 2026-10-08.") from exc
    elif field == "time":
        try:
            ev.due_time = time.fromisoformat(str(value)[:5]) if value else None
        except ValueError as exc:
            raise HTTPException(400, "Use a time like 14:30.") from exc
    elif field == "type":
        if value not in EVENT_TYPES:
            raise HTTPException(400, f"Type must be one of: {', '.join(EVENT_TYPES)}.")
        ev.type = value
    elif field == "title":
        if not value:
            raise HTTPException(400, "A deadline needs a name.")
        ev.title = str(value)[:255]
    elif field == "weight":
        ev.weight = str(value or "")[:50]


def apply(db: Session, item: ReviewItem, action: str, value: str | None) -> None:
    """action: "confirm" (it's right), "edit" (replace with value), "remove" (it's wrong; clear it)."""
    if action not in ("confirm", "edit", "remove"):
        raise HTTPException(400, "action must be confirm, edit or remove")
    if item.status != "pending":
        raise HTTPException(409, "This item was already handled.")
    course = item.course
    if action == "edit" and value is None:
        raise HTTPException(400, "Give the corrected value.")

    if item.kind == "course" and action != "confirm":
        new = (value or "") if action == "edit" else ""
        setattr(course, item.field, new[:2000] if item.field == "description" else new[:255])
        if item.field == "code" and not new.strip():
            raise HTTPException(400, "A course needs a code.")
    elif item.kind == "category" and action != "confirm":
        if action == "edit" and parse_weight(value) is None:
            raise HTTPException(400, "Use a weight like 40%.")
        _set_category_weight(db, course, item.field, value if action == "edit" else None)
    elif item.kind == "policy" and action != "confirm":
        try:
            policy = json.loads(course.policy or "{}")
        except ValueError:
            policy = {}
        policy[item.field] = (value or "") if action == "edit" else ""
        course.policy = json.dumps(policy)
    elif item.kind == "event" and action != "confirm":
        ev = db.get(Event, item.event_id) if item.event_id else None
        if ev is None:
            raise HTTPException(410, "That deadline was deleted.")
        if action == "remove" and item.field in REQUIRED_EVENT_FIELDS:
            raise HTTPException(400, "This can be fixed but not removed. Delete the deadline instead.")
        _apply_event(ev, item.field, value if action == "edit" else None)
        ev.confidence = 1.0
    elif item.kind == "event" and item.event_id:
        ev = db.get(Event, item.event_id)
        if ev is not None and not any(
            r.status == "pending" and r.id != item.id for r in db.query(ReviewItem).filter(ReviewItem.event_id == ev.id)
        ):
            ev.confidence = 1.0  # every flagged field of this deadline is now checked

    item.status = {"confirm": "confirmed", "edit": "edited", "remove": "removed"}[action]
    if action == "edit":
        item.value = str(value)[:2000]

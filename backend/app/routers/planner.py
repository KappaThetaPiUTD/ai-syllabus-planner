"""Phase 5 endpoints: time answers and learned pace, free time and the study schedule, topics and
spaced reviews before exams."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import TimeLog, TimeMultiplier, Topic, User
from ..quant import FreeBlock, review
from ..quant.memory import GRADES
from ..services import planner
from ..services.insights import local_today
from .common import get_course, get_event

router = APIRouter(prefix="/api", tags=["planner"])


# ---------------------------------------------------------------- how long did it take?

class TimeIn(BaseModel):
    hours: float = Field(gt=0, le=100)


@router.post("/events/{event_id}/time")
def log_time(event_id: int, body: TimeIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """'How long did it take?' for a finished deadline. Answering again corrects the answer."""
    ev = get_event(db, user, event_id)
    if not ev.completed:
        raise HTTPException(400, "Mark it done first.")
    row = planner.log_time(db, user, ev, round(body.hours, 2))
    pace = next(m for m in user.time_multipliers if m.task_type == ev.type)
    return {
        "event_id": ev.id, "type": ev.type, "hours": row.actual_hours, "estimated_hours": row.estimated_hours,
        "multiplier": pace.multiplier, "samples": pace.samples,
    }


@router.get("/pace")
def get_pace(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The student's learned pace per task type (multiplier on the default estimates)."""
    return planner.pace_out(db, user)


@router.delete("/pace")
def reset_pace(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Forget every time answer and go back to the default estimates."""
    for model in (TimeLog, TimeMultiplier):
        for row in db.scalars(select(model).where(model.user_id == user.id)).all():
            db.delete(row)
    db.commit()
    db.refresh(user)
    return planner.pace_out(db, user)


# ---------------------------------------------------------------- free time and the schedule

class BlockIn(BaseModel):
    weekday: int = Field(ge=0, le=6)  # 0 = Monday
    start: str = Field(pattern=r"^\d{1,2}:\d{2}$")
    end: str = Field(pattern=r"^\d{1,2}:\d{2}$")


class AvailabilityIn(BaseModel):
    blocks: list[BlockIn] = Field(max_length=50)


def _minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    if m > 59 or h * 60 + m > 24 * 60:
        raise HTTPException(422, f"Bad time {hhmm}")
    return h * 60 + m


def _availability_out(user: User) -> dict:
    blocks, default = planner.free_blocks(user)
    return {
        "default": default,
        "blocks": [{"weekday": b.weekday, "start": planner.fmt_minutes(b.start), "end": planner.fmt_minutes(b.end)} for b in blocks],
        "hours_per_week": round(sum(b.end - b.start for b in blocks) / 60, 1),
    }


@router.get("/availability")
def get_availability(user: User = Depends(get_current_user)):
    return _availability_out(user)


@router.put("/availability")
def put_availability(body: AvailabilityIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Replace the weekly free blocks. An empty list goes back to the defaults."""
    blocks = []
    for b in body.blocks:
        start, end = _minutes(b.start), _minutes(b.end)
        if end <= start:
            raise HTTPException(422, f"A block must end after it starts ({b.start}-{b.end}).")
        blocks.append(FreeBlock(b.weekday, start, end))
    planner.set_availability(db, user, blocks)
    return _availability_out(user)


@router.get("/schedule")
def get_schedule(days: int = Query(14, ge=1, le=42), user: User = Depends(get_current_user)):
    """Study blocks in the student's free time for the next `days` days, plus anything that won't fit."""
    return planner.build_schedule(user, days)


# ---------------------------------------------------------------- topics and spaced review

class TopicsIn(BaseModel):
    names: list[str] = Field(min_length=1, max_length=30)
    event_id: int | None = None
    course_id: int | None = None


class TopicPatch(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ReviewIn(BaseModel):
    grade: str = Field(description="forgot | hard | good | easy")


def _topic(db: Session, user: User, topic_id: int) -> Topic:
    t = db.get(Topic, topic_id)
    if t is None or t.course.user_id != user.id:
        raise HTTPException(404, "Topic not found")
    return t


@router.get("/topics")
def list_topics(
    event_id: int | None = None, course_id: int | None = None, due: bool = False,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    today = local_today()
    rows = [t for t in planner.user_topics(db, user) if (event_id is None or t.event_id == event_id) and (course_id is None or t.course_id == course_id)]
    out = [planner.topic_out(t, today) for t in rows]
    if due:
        out = [t for t in out if t["due"] and (t["event_id"] is None or t["exam_date"] is not None)]
    return {"topics": sorted(out, key=lambda t: (t["next_review"] or today, t["name"].lower()))}


@router.post("/topics")
def add_topics(body: TopicsIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.event_id is not None:
        ev = get_event(db, user, body.event_id)
        course_id = ev.course_id
    elif body.course_id is not None:
        course_id = get_course(db, user, body.course_id).id
    else:
        raise HTTPException(422, "Give an event_id (exam) or a course_id.")
    existing = {t.name.lower() for t in planner.user_topics(db, user) if t.event_id == body.event_id and t.course_id == course_id}
    added = []
    for raw in body.names:
        name = raw.strip()[:200]
        if name and name.lower() not in existing:
            t = Topic(course_id=course_id, event_id=body.event_id, name=name)
            db.add(t)
            added.append(t)
            existing.add(name.lower())
    db.commit()
    return {"topics": [planner.topic_out(t) for t in added]}


@router.get("/events/{event_id}/topics/suggest")
def suggest_topics(event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Topic names for an exam from its study sheet, or else from what the syllabus says it covers."""
    ev = get_event(db, user, event_id)
    names: list[str] = []
    if (ev.study_sheet or "").strip().startswith("{"):
        try:
            names = [t["name"] for t in json.loads(ev.study_sheet).get("topics", []) if t.get("name")]
        except (ValueError, TypeError, KeyError, AttributeError):
            names = []
    names = names or planner.topics_from_text(ev.description)
    have = {t.name.lower() for t in planner.user_topics(db, user) if t.event_id == ev.id}
    return {"names": [n for n in names if n.lower() not in have]}


@router.post("/topics/{topic_id}/review")
def review_topic(topic_id: int, body: ReviewIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Record a review: how well the student remembered it (forgot, hard, good, easy)."""
    if body.grade not in GRADES:
        raise HTTPException(422, f"grade must be one of {', '.join(GRADES)}")
    t = _topic(db, user, topic_id)
    today = local_today()
    s = review(planner.topic_state(t), today, body.grade)
    t.stability, t.last_reviewed = s.stability, s.last_review
    t.reviews += 1
    t.lapses += body.grade == "forgot"
    db.commit()
    return planner.topic_out(t, today)


@router.patch("/topics/{topic_id}")
def rename_topic(topic_id: int, body: TopicPatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = _topic(db, user, topic_id)
    t.name = body.name.strip()
    db.commit()
    return planner.topic_out(t)


@router.delete("/topics/{topic_id}")
def delete_topic(topic_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_topic(db, user, topic_id))
    db.commit()
    return {"ok": True}

"""Bridge between the database and quant.calibrate / quant.schedule / quant.memory."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Availability, Event, TimeLog, TimeMultiplier, Topic, User
from ..quant import (
    FreeBlock, ReviewDue, TimeSample, TopicState, calibrate, default_config, estimate_hours, free_windows,
    next_due, parse_block, plan_reviews, schedule_study,
)
from ..quant.config import TASK_TYPES
from . import busy as busy_mod
from .insights import build_tasks, local_today


def local_now() -> datetime:
    """Now in the students' timezone, as a naive datetime."""
    try:
        return datetime.now(ZoneInfo(get_settings().default_timezone)).replace(tzinfo=None, second=0, microsecond=0)
    except Exception:
        return datetime.utcnow().replace(second=0, microsecond=0)


# ---------------------------------------------------------------- calibration

def model_estimate(ev: Event, weight: float | None) -> float:
    """The uncalibrated estimate (multiplier 1) the answer is compared with."""
    return estimate_hours(ev.type, weight)


def log_time(db: Session, user: User, ev: Event, hours: float) -> TimeLog:
    """Record (or correct) how long a finished deadline took, then refresh the student's pace."""
    tasks, _ = build_tasks(user)
    weight = next((t.weight for t in tasks if t.id == ev.id), None)
    row = db.scalar(select(TimeLog).where(TimeLog.user_id == user.id, TimeLog.event_id == ev.id))
    if row is None:
        row = TimeLog(user_id=user.id, event_id=ev.id, task_type=ev.type, estimated_hours=model_estimate(ev, weight), actual_hours=hours)
        db.add(row)
    else:
        row.actual_hours = hours
    db.flush()
    recompute(db, user)
    db.commit()
    return row


def recompute(db: Session, user: User):
    logs = db.scalars(select(TimeLog).where(TimeLog.user_id == user.id)).all()
    cal = calibrate([TimeSample(l.task_type, l.estimated_hours, l.actual_hours) for l in logs])
    rows = {m.task_type: m for m in db.scalars(select(TimeMultiplier).where(TimeMultiplier.user_id == user.id)).all()}
    for t, p in cal.types.items():
        m = rows.get(t) or TimeMultiplier(user_id=user.id, task_type=t)
        m.multiplier, m.low, m.high, m.samples = p.multiplier, p.low, p.high, p.samples
        if t not in rows:
            db.add(m)
    db.flush()
    db.refresh(user)
    return cal


def pace_out(db: Session, user: User) -> dict:
    rows = {m.task_type: m for m in user.time_multipliers}
    logs = db.scalars(select(TimeLog).where(TimeLog.user_id == user.id)).all()
    return {
        "answers": len(logs),
        "types": [
            {"type": t, "multiplier": rows[t].multiplier if t in rows else 1.0, "low": rows[t].low if t in rows else 1.0,
             "high": rows[t].high if t in rows else 1.0, "samples": rows[t].samples if t in rows else 0}
            for t in TASK_TYPES
        ],
    }


# ---------------------------------------------------------------- availability

def fmt_minutes(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def free_blocks(user: User) -> tuple[list[FreeBlock], bool]:
    """The student's weekly free blocks, or the defaults (second value True) if they set none."""
    if user.availability:
        return [FreeBlock(a.weekday, a.start_minute, a.end_minute) for a in user.availability], False
    return [parse_block(b) for b in default_config().schedule.default_availability], True


def set_availability(db: Session, user: User, blocks: list[FreeBlock]) -> None:
    for a in list(user.availability):
        db.delete(a)
    db.flush()
    for b in sorted(set(blocks), key=lambda b: (b.weekday, b.start)):
        db.add(Availability(user_id=user.id, weekday=b.weekday, start_minute=b.start, end_minute=b.end))
    db.commit()
    db.refresh(user)


# ---------------------------------------------------------------- topics and reviews

def topic_state(t: Topic) -> TopicState:
    return TopicState(t.stability, t.last_reviewed)


def exam_date(t: Topic) -> date | None:
    return t.event.due_date if t.event is not None and not t.event.completed else None


def topic_out(t: Topic, today: date | None = None) -> dict:
    today = today or local_today()
    exam = exam_date(t)
    plan = plan_reviews(topic_state(t), today, exam)
    return {
        "id": t.id,
        "course_id": t.course_id,
        "event_id": t.event_id,
        "name": t.name,
        "studied": t.stability is not None,
        "stability_days": round(t.stability, 2) if t.stability is not None else None,
        "last_reviewed": t.last_reviewed,
        "reviews": t.reviews,
        "lapses": t.lapses,
        "next_review": plan.dates[0] if plan.dates else None,
        "due": next_due(topic_state(t), today) <= today,
        "planned_reviews": plan.dates,
        "recall_on_exam_if_planned": plan.retention_at_exam,
        "recall_on_exam_if_stopped": plan.retention_at_exam_now,
        "exam_date": exam,
    }


def user_topics(db: Session, user: User) -> list[Topic]:
    return [t for c in user.courses for t in c.topics]


_SPLIT = re.compile(r"[\n;,•]+|\s+-\s+|\.\s+")


def topics_from_text(text: str, limit: int = 15) -> list[str]:
    """Split 'Covers: trees, heaps; sorting. Hashing' into short topic names (no AI needed)."""
    text = re.sub(r"^\s*(covers|topics|material|chapters?)\s*:?", "", text or "", flags=re.I)
    out: list[str] = []
    for part in _SPLIT.split(text):
        name = part.strip(" .:-*\t")
        if 2 <= len(name) <= 120 and name.lower() not in {n.lower() for n in out}:
            out.append(name)
    return out[:limit]


def reviews_due(user: User, today: date, horizon_end: date) -> list[ReviewDue]:
    """Topic reviews for the scheduler, batched per exam (or per course) and day."""
    cfg = default_config().schedule
    batches: dict[tuple[str, date], list[Topic]] = {}
    for c in user.courses:
        for t in c.topics:
            exam = exam_date(t)
            if t.event is not None and exam is None:
                continue  # the exam is over
            plan = plan_reviews(topic_state(t), today, exam)
            for d in plan.dates:
                if d <= horizon_end:
                    key = f"exam:{t.event_id}" if t.event_id else f"course:{c.id}"
                    batches.setdefault((key, d), []).append(t)
    out = []
    for (key, d), ts in sorted(batches.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        first = ts[0]
        what = first.event.title if first.event is not None else first.course.code
        minutes = min(cfg.max_review_minutes, max(cfg.min_review_minutes, cfg.review_minutes_per_topic * len(ts)))
        minutes = -(-minutes // cfg.step_minutes) * cfg.step_minutes
        out.append(
            ReviewDue(f"{key}:{d.isoformat()}", f"Review {len(ts)} topic{'s' if len(ts) != 1 else ''} for {what}", first.course.code, d, minutes, exam_date(first))
        )
    return out


# ---------------------------------------------------------------- the schedule

def build_schedule(user: User, days: int = 14) -> dict:
    today = local_today()
    now = local_now()
    if now.date() != today:  # keep the two clocks consistent
        now = datetime.combine(today, now.time())
    blocks, default_avail = free_blocks(user)
    horizon_end = today + timedelta(days=days - 1)
    busy, sources = busy_mod.busy_times(user, now, datetime.combine(horizon_end + timedelta(days=1), datetime.min.time()))
    cfg = default_config()
    windows = free_windows(blocks, now, days, busy, cfg.schedule.step_minutes)
    tasks, _ = build_tasks(user)
    sched = schedule_study(tasks, windows, today, reviews_due(user, today, horizon_end), cfg, until=horizon_end)
    courses = {t.id: t.course_id for t in tasks}
    return {
        "today": today,
        "days": days,
        "default_availability": default_avail,
        "busy_sources": sources,
        "free_hours": sched.free_hours,
        "planned_hours": sched.planned_hours,
        "blocks": [
            {
                "day": b.day, "start": fmt_minutes(b.start), "end": fmt_minutes(b.end), "minutes": b.minutes, "kind": b.kind,
                "event_id": int(b.ref) if b.kind == "work" else None, "course_id": courses.get(int(b.ref)) if b.kind == "work" else None,
                "review_key": b.ref if b.kind == "review" else None, "title": b.title, "course_code": b.course_code, "due": b.due,
            }
            for b in sched.blocks
        ],
        "shortfalls": [
            {"event_id": s.task_id, "title": s.title, "course_code": s.course_code, "due": s.due, "hours_short": s.hours_short} for s in sched.shortfalls
        ],
        "missed_reviews": sched.missed_reviews,
    }



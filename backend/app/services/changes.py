"""Proposed changes: Canvas vs syllabus reconciliation and changes found in announcements, stored as
ProposedChange rows the student confirms. Applying an option is the only thing that edits deadlines.
"""
from __future__ import annotations

import json
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.changes import Change
from ..ai.reconcile import AUTO_MERGE, Item, reconcile
from ..models import Course, Event, GradeEntry, ProposedChange, StudyItem, TimeLog, Topic, User
from . import gcal
from .insights import local_today

CANVAS_SOURCE_TEXT = "Imported from Canvas"


def canvas_owned(ev: Event) -> bool:
    """Created by the Canvas import (Canvas may change its date freely)."""
    return bool(ev.external_uid) and ev.source_text == CANVAS_SOURCE_TEXT and ev.syllabus_id is None


def nice(d: date | str) -> str:
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    return f"{d:%a}, {d:%b} {d.day}"


def clock(hhmm: str) -> str:
    """'17:00' -> '5 PM', '09:30' -> '9:30 AM'."""
    t = datetime.strptime(hhmm[:5], "%H:%M")
    return t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _add(db: Session, user: User, fp: str, **kw) -> ProposedChange | None:
    if db.scalar(select(ProposedChange.id).where(ProposedChange.user_id == user.id, ProposedChange.fingerprint == fp[:255])):
        return None
    pc = ProposedChange(user_id=user.id, fingerprint=fp[:255], **kw)
    db.add(pc)
    return pc


# ---------------------------------------------------------------- reconciliation

def run_reconcile(db: Session, user: User) -> dict:
    today = local_today()
    canvas_only: list[dict] = []
    syllabus_only: list[dict] = []
    live_fps: set[str] = set()
    merged = 0
    for course in user.courses:
        # School-calendar dates (holidays...) aren't work, so they're never paired.
        events = [e for e in course.events if e.confirmed and e.listing != "calendar"]
        canvas = [e for e in events if canvas_owned(e)]
        planner = [e for e in events if not e.external_uid]
        by_id = {e.id: e for e in events}
        findings = reconcile(
            [Item(e.id, e.title, e.type, e.due_date, e.due_time) for e in canvas],
            [Item(e.id, e.title, e.type, e.due_date, e.due_time) for e in planner],
            today,
        )
        for f in findings:
            if f.kind == "duplicate" and f.score >= AUTO_MERGE:
                # Same date, same number, titles agree: the same deadline twice. Keep the syllabus row.
                merge(db, user, by_id[f.syllabus_id], by_id[f.canvas_id])
                merged += 1
                continue
            if f.kind in ("duplicate", "date", "weight"):
                c, s = by_id[f.canvas_id], by_id[f.syllabus_id]
                fp = f"canvas-pair:{c.id}:{s.id}:{f.kind}:{f.canvas_value}"
                live_fps.add(fp)
                if f.kind == "duplicate":
                    msg = f"“{c.title}” from Canvas looks like “{s.title}” from your syllabus, same date ({nice(s.due_date)})."
                elif f.kind == "date":
                    msg = f"Canvas says “{c.title}” is due {nice(f.canvas_value)}{_at(f.canvas_value)}; your syllabus says {nice(f.syllabus_value)}{_at(f.syllabus_value)}."
                else:
                    msg = f"Canvas weighs “{c.title}” at {f.canvas_value}; your syllabus says {f.syllabus_value}."
                _add(db, user, fp, course_id=course.id, event_id=s.id, other_event_id=c.id, source="canvas", kind=f.kind,
                     old_value=f.syllabus_value, new_value=f.canvas_value, message=msg, confidence=min(1.0, f.score))
            elif f.kind == "canvas_only":
                e = by_id[f.canvas_id]
                canvas_only.append({"event_id": e.id, "course_code": course.code, "title": e.title, "due": e.due_date})
            elif f.kind == "syllabus_only":
                e = by_id[f.syllabus_id]
                syllabus_only.append({"event_id": e.id, "course_code": course.code, "title": e.title, "due": e.due_date})
        # Syllabus deadlines already linked to Canvas: Canvas reported a different date since.
        for e in events:
            if e.external_uid and not canvas_owned(e) and e.canvas_due and e.canvas_due not in (e.due_date, e.canvas_due_ack):
                fp = f"canvas-date:{e.id}:{e.canvas_due.isoformat()}"
                live_fps.add(fp)
                _add(db, user, fp, course_id=course.id, event_id=e.id, source="canvas", kind="date",
                     old_value=e.due_date.isoformat(), new_value=e.canvas_due.isoformat(), confidence=1.0,
                     message=f"Canvas now says “{e.title}” is due {nice(e.canvas_due)}; your planner says {nice(e.due_date)}.")
    db.flush()
    for pc in db.scalars(select(ProposedChange).where(ProposedChange.user_id == user.id, ProposedChange.source == "canvas", ProposedChange.status == "pending")).all():
        if pc.fingerprint not in live_fps:
            pc.status = "stale"  # the data changed since (e.g. the date was fixed by hand)
    db.commit()
    pending = db.scalars(select(ProposedChange).where(ProposedChange.user_id == user.id, ProposedChange.status == "pending")).all()
    if merged:
        from . import metrics
        metrics.record("reconcile", "matcher", db=db, merged=merged)
        db.commit()
    return {"to_check": len(pending), "merged": merged, "canvas_only": canvas_only, "syllabus_only": syllabus_only}


def _at(v: str) -> str:
    return f" at {v[11:16]}" if len(v) > 10 else ""


# ---------------------------------------------------------------- changes from a message

def propose_detected(db: Session, user: User, changes: list[Change], course_hint: int | None) -> list[ProposedChange]:
    events = {e.id: e for c in user.courses for e in c.events}
    out = []
    for ch in changes:
        ev = events.get(ch.event_id) if ch.event_id else None
        course_id = ev.course_id if ev else (ch.course_id or course_hint or (user.courses[0].id if len(user.courses) == 1 else None))
        fp = f"msg:{ch.kind}:{ch.event_id}:{ch.new_date}:{ch.new_time}:{ch.new_weight}:{ch.new_location.lower()}:{ch.item.lower() if ch.kind == 'new_item' else ''}"
        old, new, payload = "", "", {}
        if ch.kind == "date_change":
            old, new = ev.due_date.isoformat(), ch.new_date.isoformat()
            msg = f"“{ev.title}” moves from {nice(ev.due_date)} to {nice(ch.new_date)}" + (f" at {clock(ch.new_time)}" if ch.new_time else "") + "."
            if new == old and not ch.new_time:
                continue
        elif ch.kind == "time_change":
            old, new = ev.due_time.strftime("%H:%M") if ev.due_time else "", ch.new_time
            msg = f"“{ev.title}” is now due at {clock(ch.new_time)}."
        elif ch.kind == "cancelled":
            msg = f"“{ev.title}” ({nice(ev.due_date)}) is cancelled."
        elif ch.kind == "weight_change":
            old, new = ev.weight, ch.new_weight
            msg = f"“{ev.title}” is now worth {ch.new_weight}" + (f" (was {ev.weight})." if ev.weight else ".")
        elif ch.kind == "location_change":
            new = ch.new_location
            msg = f"“{ev.title}” is now in {ch.new_location}."
        else:  # new_item
            new = ch.new_date.isoformat()
            payload = {"title": ch.item, "type": ch.item_type, "time": ch.new_time}
            msg = f"New: “{ch.item}” on {nice(ch.new_date)}" + (f" at {clock(ch.new_time)}" if ch.new_time else "") + "."
        kind = ch.kind.replace("_change", "") if ch.kind != "new_item" else "new_item"
        if ch.kind == "date_change" and ch.new_time:
            payload["time"] = ch.new_time
        pc = _add(db, user, fp, course_id=course_id, event_id=ev.id if ev else None, source="message", kind=kind,
                  old_value=old, new_value=new, payload=json.dumps(payload) if payload else "", message=msg,
                  evidence=ch.evidence, confidence=ch.confidence)
        if pc:
            out.append(pc)
    db.commit()
    return out


# ---------------------------------------------------------------- options and applying them

def options(pc: ProposedChange) -> list[dict]:
    if pc.source == "canvas" and pc.other_event_id:
        if pc.kind == "duplicate":
            return [{"key": "merge", "label": "Same deadline, keep one"}, {"key": "keep_both", "label": "They're different"}]
        if pc.kind == "date":
            return [
                {"key": "use_canvas", "label": f"Use Canvas date ({nice(pc.new_value)})"},
                {"key": "use_syllabus", "label": f"Keep {nice(pc.old_value)}"},
                {"key": "keep_both", "label": "They're different"},
            ]
        return [{"key": "use_canvas", "label": f"Use {pc.new_value}"}, {"key": "use_syllabus", "label": f"Keep {pc.old_value}"}]
    if pc.source == "canvas":
        return [{"key": "use_canvas", "label": f"Change to {nice(pc.new_value)}"}, {"key": "keep", "label": f"Keep {nice(pc.old_value)}"}]
    labels = {
        "date": lambda: f"Move to {nice(pc.new_value)}",
        "time": lambda: f"Change to {clock(pc.new_value)}",
        "cancelled": lambda: "Remove it",
        "weight": lambda: f"Set to {pc.new_value}",
        "location": lambda: "Add the new room",
        "new_item": lambda: "Add it",
    }
    apply_label = labels[pc.kind]()  # only this kind's label: its value may not be a date
    return [{"key": "apply", "label": apply_label}, {"key": "ignore", "label": "Ignore"}]


def _sync(user: User, ev: Event, db: Session) -> None:
    if ev.google_event_id and user.google_access_token:
        try:
            gcal.push_event(user, ev, db)
        except gcal.GoogleError:
            pass


def merge(db: Session, user: User, keep: Event, drop: Event) -> None:
    """Fold a Canvas copy into the syllabus deadline: one row, linked to Canvas for future syncs."""
    keep.external_uid, keep.canvas_due = drop.external_uid, drop.due_date
    keep.due_time = keep.due_time or drop.due_time
    keep.description = keep.description or drop.description
    keep.completed = keep.completed or drop.completed
    if drop.listing == "deadline" and keep.listing == "earlier":
        keep.listing = "deadline"  # one copy was still being tracked: keep tracking it
    for model in (GradeEntry, TimeLog, Topic, StudyItem):
        for row in db.scalars(select(model).where(model.event_id == drop.id)).all():
            row.event_id = keep.id
    for pc in db.scalars(select(ProposedChange).where((ProposedChange.event_id == drop.id) | (ProposedChange.other_event_id == drop.id))).all():
        if pc.status == "pending":
            pc.status = "stale"
    drop.external_uid = None
    db.flush()
    gcal.delete_event(user, drop, db)
    db.delete(drop)


def apply(db: Session, user: User, pc: ProposedChange, option: str, course_id: int | None = None) -> ProposedChange:
    if pc.status != "pending":
        raise HTTPException(409, "This change was already handled.")
    if option not in {o["key"] for o in options(pc)}:
        raise HTTPException(422, f"Pick one of: {', '.join(o['key'] for o in options(pc))}")
    ev = db.get(Event, pc.event_id) if pc.event_id else None
    other = db.get(Event, pc.other_event_id) if pc.other_event_id else None
    if (pc.event_id and ev is None) or (pc.other_event_id and other is None):
        pc.status = "stale"
        db.commit()
        raise HTTPException(409, "The deadline this was about is gone.")

    if option in ("ignore", "keep_both", "keep"):
        if option == "keep" and ev is not None:
            ev.canvas_due_ack = ev.canvas_due  # don't ask about this Canvas date again
        pc.status, pc.resolution = "ignored", option
        db.commit()
        return pc

    if pc.source == "canvas":
        if option == "use_canvas":
            if pc.kind == "date":
                ev.due_date = date.fromisoformat(pc.new_value[:10])
                if len(pc.new_value) > 10:
                    ev.due_time = datetime.strptime(pc.new_value[11:16], "%H:%M").time()
            elif pc.kind == "weight":
                ev.weight = pc.new_value
        if other is not None:
            merge(db, user, ev, other)
        if option == "use_syllabus":
            ev.canvas_due_ack = ev.canvas_due  # the student chose their date over this Canvas date
        _sync(user, ev, db)
    elif pc.kind == "cancelled":
        for model in (GradeEntry, TimeLog, Topic, StudyItem):
            for row in db.scalars(select(model).where(model.event_id == ev.id)).all():
                row.event_id = None
        gcal.delete_event(user, ev, db)
        db.delete(ev)
        pc.event_id = None
    elif pc.kind == "new_item":
        cid = course_id or pc.course_id
        if cid is None:
            raise HTTPException(422, "Which course is it for? Send course_id.")
        course = db.get(Course, cid)
        if course is None or course.user_id != user.id:
            raise HTTPException(404, "Course not found")
        p = json.loads(pc.payload or "{}")
        t = datetime.strptime(p["time"], "%H:%M").time() if p.get("time") else None
        new = Event(course_id=cid, title=p.get("title", "New item")[:255], type=p.get("type", "other"), due_date=date.fromisoformat(pc.new_value),
                    due_time=t, confirmed=True, confidence=pc.confidence, source_text="From an announcement")
        db.add(new)
        db.flush()
        pc.event_id, pc.course_id = new.id, cid
    else:
        if pc.kind == "date":
            ev.due_date = date.fromisoformat(pc.new_value)
            p = json.loads(pc.payload or "{}")
            if p.get("time"):
                ev.due_time = datetime.strptime(p["time"], "%H:%M").time()
        elif pc.kind == "time":
            ev.due_time = datetime.strptime(pc.new_value, "%H:%M").time()
        elif pc.kind == "weight":
            ev.weight = pc.new_value
        elif pc.kind == "location":
            ev.description = (f"Location: {pc.new_value}. " + (ev.description or ""))[:4000]
        ev.confidence = 1.0
        _sync(user, ev, db)
    pc.status, pc.resolution = "done", option
    db.commit()
    return pc


def proposal_out(db: Session, pc: ProposedChange) -> dict:
    ev = db.get(Event, pc.event_id) if pc.event_id else None
    course = db.get(Course, pc.course_id) if pc.course_id else None
    return {
        "id": pc.id, "source": pc.source, "kind": pc.kind, "status": pc.status, "resolution": pc.resolution,
        "message": pc.message, "evidence": pc.evidence or "", "confidence": round(pc.confidence, 2),
        "old_value": pc.old_value, "new_value": pc.new_value,
        "event_id": pc.event_id, "event_title": ev.title if ev else None,
        "course_id": pc.course_id, "course_code": course.code if course else None,
        "options": options(pc) if pc.status == "pending" else [], "created_at": pc.created_at,
    }


def db_course_missing(db: Session, pc: ProposedChange) -> bool:
    return db.get(Course, pc.course_id) is None


def reconcile_everyone() -> None:
    """Startup: pair Canvas and syllabus copies for every student with Canvas deadlines, so copies
    made before automatic merging existed get folded together. Deterministic and cheap."""
    import logging

    from ..database import SessionLocal

    db = SessionLocal()
    try:
        ids = db.scalars(select(Course.user_id).join(Event).where(Event.external_uid.is_not(None)).distinct()).all()
        for uid in ids:
            user = db.get(User, uid)
            if user is not None:
                run_reconcile(db, user)
    except Exception as exc:  # never block startup; only the error type is logged (FERPA)
        db.rollback()
        logging.getLogger(__name__).error("Startup reconcile failed (%s)", type(exc).__name__)
    finally:
        db.close()

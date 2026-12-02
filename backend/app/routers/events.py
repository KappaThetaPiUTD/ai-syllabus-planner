from datetime import date, timedelta

import json
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models import Course, Event, GradeEntry, ProposedChange, StudyItem, Syllabus, TimeLog, Topic, User
from ..schemas import EventIn, EventOut, EventUpdate
from ..quant import weekly_load
from ..services import gcal, limits, llm, metrics, study
from ..services.insights import build_tasks, local_today
from .common import event_out, get_course, get_event

router = APIRouter(prefix="/api/events", tags=["events"])
settings = get_settings()

# Things that simply happen on their date. Homework is NOT here: it can really be overdue.
AUTO_CHECK_TYPES = ("exam", "quiz", "presentation")


def auto_check(db: Session, user: User) -> None:
    """Mark past exams/quizzes/presentations done, once. If the student unticks one, it stays unticked."""
    q = (
        select(Event)
        .join(Course)
        .where(
            Course.user_id == user.id,
            Event.confirmed == True,  # noqa: E712
            Event.completed == False,  # noqa: E712
            Event.auto_checked == False,  # noqa: E712
            Event.type.in_(AUTO_CHECK_TYPES),
            Event.due_date < local_today(),
        )
    )
    changed = False
    for ev in db.scalars(q).all():
        ev.completed = True
        ev.auto_checked = True
        changed = True
    if changed:
        db.commit()


@router.get("", response_model=list[EventOut])
def list_events(
    start: date | None = None,
    end: date | None = None,
    course_id: int | None = None,
    type: str | None = None,
    confirmed: bool | None = None,
    completed: bool | None = None,
    deadlines: bool = False,  # only the deadlines list, not calendar-only dates (Event.listing)
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    auto_check(db, user)
    q = select(Event).join(Course).where(Course.user_id == user.id)
    if start:
        q = q.where(Event.due_date >= start)
    if end:
        q = q.where(Event.due_date <= end)
    if course_id:
        q = q.where(Event.course_id == course_id)
    if type:
        q = q.where(Event.type == type)
    if confirmed is not None:
        q = q.where(Event.confirmed == confirmed)
    if completed is not None:
        q = q.where(Event.completed == completed)
    if deadlines:
        q = q.where(Event.listing == "deadline")
    events = db.scalars(q.order_by(Event.due_date, Event.due_time)).all()
    return [event_out(e) for e in events]


@router.get("/stats")
def stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Dashboard numbers + the 'workload view' (events per week)."""
    auto_check(db, user)
    events = db.scalars(select(Event).join(Course).where(Course.user_id == user.id, Event.confirmed == True, Event.listing == "deadline")).all()  # noqa: E712
    today = local_today()
    week_end = today + timedelta(days=7)
    tasks, _ = build_tasks(user)
    weeks = [
        {
            "week_start": w.week_start.isoformat(),
            "count": len(w.tasks),
            "exams": sum(1 for c in w.tasks if any(t.id == c.task_id and t.type == "exam" for t in tasks)),
            "load": w.score,
            "hours": w.hours,
            "heat": w.heat,
        }
        for w in weekly_load(tasks, local_today())
    ]
    pending = db.scalar(
        select(Event.id).join(Course).where(Course.user_id == user.id, Event.confirmed == False).limit(1)  # noqa: E712
    )
    return {
        "total": len(events),
        "completed": sum(e.completed for e in events),
        "due_this_week": sum(today <= e.due_date <= week_end and not e.completed for e in events),
        "overdue": sum(e.due_date < today and not e.completed for e in events),
        "upcoming_exams": sum(e.type == "exam" and e.due_date >= today and not e.completed for e in events),
        "needs_review": pending is not None,
        "weeks": weeks,
    }


@router.post("", response_model=EventOut)
def create_event(body: EventIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_course(db, user, body.course_id)
    ev = Event(**body.model_dump(), confidence=1.0, source_text="Added manually")
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return event_out(ev)


@router.patch("/{event_id}", response_model=EventOut)
def update_event(
    event_id: int, body: EventUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    ev = get_event(db, user, event_id)
    changes = body.model_dump(exclude_unset=True)
    if "course_id" in changes:
        get_course(db, user, changes["course_id"])
    # The student changing what the AI read counts against the extraction's accuracy (admin dashboard).
    read_fields = {"title", "type", "due_date", "due_time", "weight"}
    if ev.ai_confidence is not None and any(k in read_fields and getattr(ev, k) != v for k, v in changes.items()):
        ev.corrected = True
    for k, v in changes.items():
        setattr(ev, k, v)
    if "completed" in changes:
        ev.auto_checked = True  # the student decided; don't auto-tick it again
    # An edit by the student counts as a review.
    if set(changes) - {"completed", "confirmed"}:
        ev.confidence = 1.0
    db.commit()
    db.refresh(ev)
    # Keep Google Calendar in sync if this event was already pushed.
    if ev.google_event_id and user.google_access_token:
        try:
            gcal.push_event(user, ev, db)
            db.commit()
        except gcal.GoogleError:
            pass
    return event_out(ev)


@router.delete("/{event_id}")
def delete_event(event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = get_event(db, user, event_id)
    for model in (GradeEntry, TimeLog, Topic, StudyItem):  # grades, time answers, topics and cards stay; only the link goes
        for row in db.scalars(select(model).where(model.event_id == ev.id)).all():
            row.event_id = None
    for pc in db.scalars(select(ProposedChange).where((ProposedChange.event_id == ev.id) | (ProposedChange.other_event_id == ev.id))).all():
        pc.event_id = None if pc.event_id == ev.id else pc.event_id
        pc.other_event_id = None if pc.other_event_id == ev.id else pc.other_event_id
        if pc.status == "pending":
            pc.status = "stale"
    if ev.ai_confidence is not None and ev.confirmed and ev.listing == "deadline":
        metrics.record("extraction_deleted", db=db, confidence=round(ev.ai_confidence, 3))  # kept, then found wrong
    gcal.delete_event(user, ev, db)
    db.delete(ev)
    db.commit()
    return {"ok": True}


def _sheet(ev: Event) -> tuple[dict | None, str]:
    """(structured sheet, legacy markdown). Sheets made before the JSON format are plain markdown."""
    raw = (ev.study_sheet or "").strip()
    if raw.startswith("{"):
        try:
            return json.loads(raw), ""
        except ValueError:
            return None, ""
    return None, raw


@router.get("/{event_id}/study-sheet")
def get_study_sheet(event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = get_event(db, user, event_id)
    sheet, markdown = _sheet(ev)
    return {"sheet": sheet, "markdown": markdown, "event": event_out(ev)}


@router.post("/{event_id}/study-sheet")
def make_study_sheet(event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Write a study sheet for an exam/quiz from what the syllabus says it covers."""
    ev = get_event(db, user, event_id)
    if not settings.ai_enabled:
        raise HTTPException(400, "Study sheets need AI. Add a free GEMINI_API_KEY to the backend.")
    limits.take("study", user.id, settings.study_sheets_per_day, "study sheets")
    syl = ev.syllabus or db.scalar(
        select(Syllabus).where(Syllabus.course_id == ev.course_id, Syllabus.text != "").order_by(Syllabus.uploaded_at.desc()).limit(1)
    )
    try:
        data, _ = llm.generate_json(study.SYSTEM, study.prompt(ev, syl.text if syl else ""), study.SCHEMA)
    except llm.QuotaError as exc:
        raise HTTPException(429, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, f"The AI couldn't write the study sheet right now. Try again in a minute. ({str(exc)[:120]})") from exc
    sheet = study.clean(data, ev)
    ev.study_sheet = json.dumps(sheet)
    db.commit()
    return {"sheet": sheet, "markdown": "", "event": event_out(ev)}


@router.get("/{event_id}/study-sheet.tex")
def study_sheet_tex(event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The study sheet as a LaTeX document (compiles in Overleaf or any TeX install)."""
    ev = get_event(db, user, event_id)
    sheet, _ = _sheet(ev)
    if sheet is None:
        raise HTTPException(404, "Make the study sheet first.")
    name = re.sub(r"[^A-Za-z0-9]+", "-", f"{ev.course.code} {ev.title}").strip("-").lower() or "study-sheet"
    return Response(
        study.to_latex(sheet, ev),
        media_type="application/x-tex; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.tex"'},
    )

"""Proposed changes: Canvas vs syllabus reconciliation, and changes found in pasted announcements."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.changes import Deadline, detect
from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models import ProposedChange, User
from ..services import changes, limits
from ..services.insights import local_today
from .common import get_course

router = APIRouter(prefix="/api", tags=["changes"])
settings = get_settings()


class DetectIn(BaseModel):
    text: str = Field(min_length=10, max_length=20_000)
    course_id: int | None = None  # where it came from, if the student knows
    received: date | None = None  # when it was sent (default today); "Thursday" is read relative to this


class ApplyIn(BaseModel):
    option: str
    course_id: int | None = None  # for new items whose course isn't known


def _get(db: Session, user: User, pc_id: int) -> ProposedChange:
    pc = db.get(ProposedChange, pc_id)
    if pc is None or pc.user_id != user.id:
        raise HTTPException(404, "Change not found")
    return pc


@router.post("/reconcile")
def reconcile_now(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Pair Canvas items with syllabus deadlines; mismatches and duplicates become proposed changes."""
    return changes.run_reconcile(db, user)


@router.get("/changes")
def list_changes(status: str = "pending", user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(ProposedChange).where(ProposedChange.user_id == user.id)
    if status != "all":
        q = q.where(ProposedChange.status == status)
    rows = db.scalars(q.order_by(ProposedChange.created_at.desc(), ProposedChange.id.desc()).limit(100)).all()
    out = []
    for pc in rows:
        if pc.status == "pending" and pc.course_id is not None and changes.db_course_missing(db, pc):
            pc.status = "stale"
            continue
        out.append(changes.proposal_out(db, pc))
    db.commit()
    return {"changes": out}


@router.post("/changes/detect")
def detect_changes(body: DetectIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Read an announcement or email and propose the changes it states. Nothing is applied yet.
    The text is used for this request only: never stored or logged (only short quotes are kept)."""
    if body.course_id is not None:
        get_course(db, user, body.course_id)
    limits.take("messages", user.id, settings.messages_per_day, "announcements checked")
    today = local_today()
    deadlines = [
        Deadline(e.id, c.id, c.code, e.title, e.type, e.due_date)
        for c in user.courses
        if body.course_id is None or c.id == body.course_id
        for e in c.events
        if e.confirmed and not e.completed and e.due_date >= today
    ]
    found = detect(body.text, deadlines, body.received or today)
    created = changes.propose_detected(db, user, found.changes, body.course_id)
    return {
        "method": found.method,
        "found": len(found.changes),
        "changes": [changes.proposal_out(db, pc) for pc in created],
        "already_known": len(found.changes) - len(created),
        "unconfirmed": found.unconfirmed,
    }


@router.post("/changes/{pc_id}")
def apply_change(pc_id: int, body: ApplyIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    pc = changes.apply(db, user, _get(db, user, pc_id), body.option, body.course_id)
    return changes.proposal_out(db, pc)

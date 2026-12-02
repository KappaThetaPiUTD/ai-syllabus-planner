"""Flashcards and practice questions made from the student's notes for an exam."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import materials
from ..ai.provider import LLMError, QuotaError, get_provider
from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models import StudyItem, Topic, User
from ..quant import TopicState, next_due, review
from ..quant.memory import GRADES
from ..services import limits, metrics
from ..services.insights import local_today
from ..services.pdf import BadFile, check_upload, extract_text
from .common import get_event

router = APIRouter(prefix="/api", tags=["materials"])
settings = get_settings()


class ReviewIn(BaseModel):
    grade: str


def item_out(it: StudyItem, today=None) -> dict:
    today = today or local_today()
    state = TopicState(it.stability, it.last_reviewed)
    return {
        "id": it.id, "kind": it.kind, "prompt": it.prompt, "answer": it.answer,
        "choices": json.loads(it.choices) if it.choices else [], "explanation": it.explanation, "source": it.source,
        "topic_id": it.topic_id, "topic": it.topic.name if it.topic else None,
        "reviews": it.reviews, "next_review": next_due(state, today), "due": next_due(state, today) <= today,
    }


def _item(db: Session, user: User, item_id: int) -> StudyItem:
    it = db.get(StudyItem, item_id)
    if it is None or it.course.user_id != user.id:
        raise HTTPException(404, "Card not found")
    return it


async def _read_notes(file: UploadFile | None, text: str) -> str:
    notes = (text or "").strip()
    if file is not None and file.filename:
        suffix = Path(file.filename).suffix.lower()
        if suffix not in (".pdf", ".txt"):
            raise HTTPException(400, "Upload notes as a PDF or .txt file, or paste them.")
        data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"That file is over {settings.max_upload_mb} MB.")
        try:
            check_upload(data, suffix, settings.max_pdf_pages)
        except BadFile as exc:
            raise HTTPException(400, str(exc).replace("A syllabus is rarely", "Notes for one exam are rarely")) from exc
        # The notes only live for this request: a temp file that's deleted right away.
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / f"notes{suffix}"
            path.write_bytes(data)
            notes = (notes + "\n\n" + extract_text(path)).strip()
        if not notes:
            raise HTTPException(400, "Couldn't read any text in that file (it may be scanned images). Paste the text instead.")
    if len(notes) < 80:
        raise HTTPException(400, "Add a bit more of your notes (at least a few sentences).")
    return notes


@router.get("/events/{event_id}/materials")
def list_materials(event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = get_event(db, user, event_id)
    today = local_today()
    rows = db.scalars(select(StudyItem).where(StudyItem.event_id == ev.id).order_by(StudyItem.id)).all()
    items = [item_out(r, today) for r in rows]
    return {"items": items, "due_cards": sum(i["due"] for i in items if i["kind"] == "card")}


@router.post("/events/{event_id}/materials")
async def make_materials(
    event_id: int,
    file: UploadFile | None = File(None),
    text: str = Form(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Make flashcards and practice questions from uploaded or pasted notes, tied to the exam's topics."""
    ev = get_event(db, user, event_id)
    if not get_provider().available():
        raise HTTPException(400, "Flashcards need AI. Add a free GEMINI_API_KEY to the backend.")
    notes = await _read_notes(file, text)
    limits.take("materials", user.id, settings.materials_per_day, "flashcard sets")
    topics = db.scalars(select(Topic).where(Topic.event_id == ev.id)).all()
    try:
        gen = materials.generate(notes, ev.title, [t.name for t in topics])
        metrics.record("materials", gen.method, db=db, made=len(gen.items), dropped=gen.dropped)
    except QuotaError as exc:
        raise HTTPException(429, str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(502, "The AI couldn't make cards right now. Try again in a minute.") from exc
    by_name = {t.name.lower(): t for t in topics}
    rows = []
    for m in gen.items:
        t = by_name.get(m.topic.lower()) if m.topic else None
        row = StudyItem(
            course_id=ev.course_id, event_id=ev.id, topic_id=t.id if t else None, kind=m.kind, prompt=m.prompt, answer=m.answer,
            choices=json.dumps(m.choices) if m.choices else "", explanation=m.explanation, source=m.source,
        )
        db.add(row)
        rows.append(row)
    db.commit()
    today = local_today()
    return {
        "items": [item_out(r, today) for r in rows], "dropped": gen.dropped, "suggested_topics": gen.new_topics,
        "notes_truncated": gen.truncated, "method": gen.method,
    }


@router.post("/materials/{item_id}/review")
def review_item(item_id: int, body: ReviewIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Rate a flashcard (forgot, hard, good, easy). Its topic counts as reviewed too, once a day."""
    if body.grade not in GRADES:
        raise HTTPException(422, f"grade must be one of {', '.join(GRADES)}")
    it = _item(db, user, item_id)
    today = local_today()
    s = review(TopicState(it.stability, it.last_reviewed), today, body.grade)
    it.stability, it.last_reviewed = s.stability, s.last_review
    it.reviews += 1
    t = it.topic
    if t is not None and t.last_reviewed != today:
        ts = review(TopicState(t.stability, t.last_reviewed), today, body.grade)
        t.stability, t.last_reviewed = ts.stability, ts.last_review
        t.reviews += 1
        t.lapses += body.grade == "forgot"
    db.commit()
    return item_out(it, today)


@router.delete("/materials/{item_id}")
def delete_item(item_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_item(db, user, item_id))
    db.commit()
    return {"ok": True}

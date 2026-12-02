from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models import Course, Event, User
from ..schemas import AskIn, AskOut
from ..services import assistant, limits
from .common import event_out

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/ask", response_model=AskOut)
def ask(body: AskIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    events = db.scalars(
        select(Event).join(Course).where(Course.user_id == user.id, Event.confirmed == True)  # noqa: E712
    ).all()
    allow_ai, note = True, ""
    try:
        limits.take("ask", user.id, get_settings().questions_per_day, "AI questions")
    except HTTPException as exc:
        allow_ai, note = False, str(exc.detail) + " Here is a simpler answer from the built-in rules."
    text, method, related = assistant.answer(body.question, list(events), allow_ai=allow_ai, note=note)
    return AskOut(answer=text, method=method, events=[event_out(e) for e in related[:15]])

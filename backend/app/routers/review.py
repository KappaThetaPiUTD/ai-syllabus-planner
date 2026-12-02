"""Review queue: low-confidence extracted fields and anomalies for the student to check."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import review as rq
from ..auth import get_current_user
from ..database import get_db
from ..models import Course, ReviewItem, User
from .common import get_syllabus

router = APIRouter(tags=["review"])


class ReviewAction(BaseModel):
    action: Literal["confirm", "edit", "remove"]
    value: str | None = Field(None, max_length=2000)


def _get_item(db: Session, user: User, item_id: int) -> ReviewItem:
    r = db.get(ReviewItem, item_id)
    if r is None or r.course.user_id != user.id:
        raise HTTPException(404, "Review item not found")
    return r


@router.get("/api/syllabi/{syllabus_id}/review")
def syllabus_review(syllabus_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_syllabus(db, user, syllabus_id)
    items = sorted(s.review_items, key=lambda r: (r.status != "pending", r.kind != "anomaly", r.confidence, r.id))
    return {"items": [rq.item_out(r) for r in items], "pending": sum(r.status == "pending" for r in items)}


@router.get("/api/review")
def my_review(status: str = "pending", user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything still waiting for the student, across courses (for badges and reminders)."""
    q = select(ReviewItem).join(Course).where(Course.user_id == user.id)
    if status != "all":
        q = q.where(ReviewItem.status == status)
    rows = db.scalars(q.order_by(ReviewItem.created_at.desc())).all()
    return {"items": [rq.item_out(r) for r in rows]}


@router.post("/api/review/{item_id}")
def act(item_id: int, body: ReviewAction, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = _get_item(db, user, item_id)
    rq.apply(db, item, body.action, body.value)
    db.commit()
    db.refresh(item)
    return rq.item_out(item)

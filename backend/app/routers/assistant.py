"""Ask Paige: the planner chat agent (ai/agent.py) over the student's own data."""
import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..ai.agent import answer_by_rules, run_agent
from ..ai.tools import AgentContext
from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models import User
from ..schemas import AskIn, AskOut
from ..services import limits, metrics
from ..services.insights import local_today
from .common import event_out

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/ask", response_model=AskOut)
def ask(body: AskIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = AgentContext(user=user, db=db, today=local_today(), share_grades=bool(user.share_grades_with_ai))
    history = [h.model_dump() for h in body.history]
    started = time.monotonic()
    try:
        limits.take("ask", user.id, get_settings().questions_per_day, "AI questions")
        result = run_agent(ctx, body.question, history)
    except HTTPException as exc:  # daily limit: still answer, from the data
        result = answer_by_rules(ctx, body.question, note=str(exc.detail))
        result.outcome = "limit"
    metrics.record("agent", result.method, outcome=result.outcome or "?", tools=len(result.tools),
                   ms=int((time.monotonic() - started) * 1000), db=db)
    db.commit()
    events = [ctx.events[i] for i in result.event_ids if i in ctx.events]
    return AskOut(
        answer=result.answer, method=result.method, events=[event_out(e) for e in events],
        tools=result.tools, verified=result.verified,
    )

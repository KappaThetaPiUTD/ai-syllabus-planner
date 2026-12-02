"""Planner insights: weekly load + heatmap, crunch weeks, points per hour, per-task estimates."""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, Query

from ..auth import get_current_user
from ..models import User
from ..quant import detect_crunches, points_per_hour, start_dates, task_hours, weekly_load
from ..services.insights import build_tasks, local_today

router = APIRouter(prefix="/api/insights", tags=["insights"])


@router.get("/load")
def load(weeks: int | None = Query(None, ge=1, le=52), user: User = Depends(get_current_user)):
    """Score, expected study hours and 0-100 heat for each week from this one to the last deadline."""
    tasks, _ = build_tasks(user)
    rows = weekly_load(tasks, local_today(), weeks=weeks)
    return {
        "today": local_today(),
        "weeks": [{**asdict(r), "tasks": [asdict(c) for c in r.tasks[:5]]} for r in rows],
    }


@router.get("/crunch")
def crunch(user: User = Depends(get_current_user)):
    """Clusters of high-weight deadlines, each with a start-by date per task."""
    tasks, _ = build_tasks(user)
    titles = {t.id: (t.title, t.course_code) for t in tasks}
    out = []
    for c in detect_crunches(tasks, local_today()):
        d = asdict(c)
        d["tasks"] = [{"id": i, "title": titles[i][0], "course_code": titles[i][1]} for i in c.task_ids]
        out.append(d)
    return {"crunches": out}


@router.get("/priorities")
def priorities(limit: int = Query(10, ge=1, le=100), user: User = Depends(get_current_user)):
    """Upcoming tasks ranked by % of grade per estimated hour."""
    tasks, _ = build_tasks(user)
    return {"priorities": [asdict(p) for p in points_per_hour(tasks, local_today(), limit=limit)]}


@router.get("/tasks")
def task_estimates(user: User = Depends(get_current_user)):
    """For every deadline: resolved weight (and where it came from), estimated hours, start-by date."""
    tasks, resolved = build_tasks(user)
    starts = start_dates(tasks, local_today())
    out = []
    for t in tasks:
        r = resolved[t.id]
        s = starts.get(t.id)
        out.append(
            {
                "id": t.id,
                "weight": r.weight,
                "weight_source": r.source,
                "category": r.category,
                "hours": task_hours(t),
                "hours_source": "student" if t.hours_override else "estimate",
                "start_by": s.start_by if s else None,
                "late_by_days": s.late_by_days if s else 0,
            }
        )
    return {"tasks": out}

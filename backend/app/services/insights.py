"""Bridge between the database and the pure `quant` functions."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from ..config import get_settings
from ..models import Course, User
from ..quant import Category, ResolvedWeight, Task, WeightInput, parse_categories, resolve_weights


def local_today() -> date:
    """Today in the students' timezone (the server itself runs in UTC)."""
    try:
        return datetime.now(ZoneInfo(get_settings().default_timezone)).date()
    except Exception:
        return datetime.now(timezone.utc).date()


def course_categories(course: Course) -> list[Category]:
    try:
        return parse_categories(json.loads(course.grading or "[]"))
    except (ValueError, TypeError):
        return []


def build_tasks(user: User) -> tuple[list[Task], dict[int, ResolvedWeight]]:
    """Every confirmed deadline of the student as a Task, with its weight resolved per course and
    the student's learned pace for its type."""
    tasks: list[Task] = []
    pace = {m.task_type: m.multiplier for m in user.time_multipliers}  # learned by services/calibration
    resolved_all: dict[int, ResolvedWeight] = {}
    for course in user.courses:
        events = [e for e in course.events if e.confirmed and e.listing == "deadline"]  # not calendar-only dates
        resolved = resolve_weights([WeightInput(e.id, e.title, e.type, e.weight or "") for e in events], course_categories(course))
        resolved_all.update(resolved)
        for e in events:
            tasks.append(
                Task(
                    id=e.id,
                    title=e.title,
                    type=e.type,
                    due=e.due_date,
                    weight=resolved[e.id].weight,
                    hours_override=e.est_hours,
                    completed=e.completed,
                    course_id=course.id,
                    course_code=course.code,
                    hours_multiplier=pace.get(e.type, 1.0),
                )
            )
    return tasks, resolved_all

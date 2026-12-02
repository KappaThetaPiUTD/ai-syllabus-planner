"""Tools the planner agent can call. Each is a plain function over the student's own data and the
`quant` math, with arguments validated by a Pydantic model; results are small JSON-able dicts.

Grade tools (`grades=True`) are only offered to the model when the student turned on "let the AI
see my grades": the free Gemini tier may use prompts to improve Google's models, so grades stay
on our server unless the student opts in. Grade questions are still answered locally (agent.py).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from functools import cached_property
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from ..models import Course, Event, User
from ..quant import default_config, detect_crunches, forecast, points_per_hour, start_dates, summarize, task_hours, weekly_load, what_if
from ..quant.plan import plan_session
from ..services.extractor import normalize_code
from ..services.grades import ensure_categories, prior, to_quant
from ..services.insights import build_tasks

MAX_ITEMS = 40


@dataclass
class AgentContext:
    user: User
    db: Session
    today: date
    share_grades: bool = False
    seen_event_ids: list[int] = field(default_factory=list)

    @cached_property
    def tasks_resolved(self):
        return build_tasks(self.user)

    @property
    def tasks(self):
        return self.tasks_resolved[0]

    @cached_property
    def events(self) -> dict[int, Event]:
        return {e.id: e for c in self.user.courses for e in c.events if e.confirmed and e.listing == "deadline"}

    def course(self, ref: str) -> Course:
        """Find a course by code ('cs3345', 'CS 3345'), number ('3345') or part of its name."""
        ref = (ref or "").strip()
        courses = list(self.user.courses)
        code = normalize_code(ref)
        hits = [c for c in courses if code and normalize_code(c.code) == code]
        hits = hits or [c for c in courses if ref and ref.replace(" ", "") in c.code.replace(" ", "")]
        hits = hits or [c for c in courses if ref and len(ref) > 3 and ref.lower() in (c.name or "").lower()]
        if len(hits) != 1:
            raise ToolError(f"Couldn't tell which course '{ref}' means. The student's courses are: {', '.join(c.code for c in courses) or 'none'}.")
        return hits[0]


class ToolError(Exception):
    """Shown to the model as {"error": ...} so it can correct itself."""


def _deadline(ctx: AgentContext, t) -> dict:
    e = ctx.events.get(t.id)
    ctx.seen_event_ids.append(t.id)
    return {
        "id": t.id,
        "course": t.course_code,
        "title": t.title,
        "type": t.type,
        "due": t.due.isoformat(),
        "weekday": t.due.strftime("%A"),
        "time": e.due_time.strftime("%H:%M") if e and e.due_time else "",
        "weight_pct": round(t.weight or 0.0, 2),
        "est_hours": round(task_hours(t), 1),
        "done": t.completed,
        "covers": (e.description if e else "")[:200],
    }


# ---------------------------------------------------------------- arguments

class NoArgs(BaseModel):
    pass


class DeadlinesArgs(BaseModel):
    start: date | None = Field(None, description="first due date to include (default: today)")
    end: date | None = Field(None, description="last due date to include")
    course: str | None = Field(None, description="course code, e.g. CS 3345")
    type: str | None = Field(None, description="exam, quiz, homework, project, reading, lab, presentation or other")
    include_done: bool = False
    overdue_only: bool = False
    limit: int = Field(25, ge=1, le=MAX_ITEMS)


class WeeksArgs(BaseModel):
    weeks: int = Field(6, ge=1, le=16)


class LimitArgs(BaseModel):
    limit: int = Field(8, ge=1, le=20)


class SessionArgs(BaseModel):
    hours: float = Field(3.0, ge=0.5, le=12)


class ScheduleArgs(BaseModel):
    days: int = Field(7, ge=1, le=21)


class CourseArgs(BaseModel):
    course: str


class WhatIfArgs(BaseModel):
    course: str
    target: float = Field(..., ge=0, le=150, description="target final grade in %")


# ---------------------------------------------------------------- tools

def get_courses(ctx: AgentContext, a: NoArgs) -> dict:
    return {"courses": [{"code": c.code, "name": c.name, "instructor": c.instructor, "meets": c.meeting_times, "room": c.location} for c in ctx.user.courses]}


def get_deadlines(ctx: AgentContext, a: DeadlinesArgs) -> dict:
    rows = ctx.tasks
    if a.overdue_only:
        rows = [t for t in rows if t.due < ctx.today and not t.completed]
    else:
        start = a.start or ctx.today
        rows = [t for t in rows if t.due >= start and (a.end is None or t.due <= a.end)]
        if not a.include_done:
            rows = [t for t in rows if not t.completed]
    if a.course:
        code = ctx.course(a.course).code
        rows = [t for t in rows if t.course_code == code]
    if a.type:
        rows = [t for t in rows if t.type == a.type]
    rows = sorted(rows, key=lambda t: (t.due, t.id))
    return {"count": len(rows), "deadlines": [_deadline(ctx, t) for t in rows[: a.limit]]}


def get_week_load(ctx: AgentContext, a: WeeksArgs) -> dict:
    return {"weeks": [{"week_of": w.week_start.isoformat(), "heat_0_to_100": w.heat, "study_hours": w.hours} for w in weekly_load(ctx.tasks, ctx.today, weeks=a.weeks)]}


def get_crunches(ctx: AgentContext, a: NoArgs) -> dict:
    out = []
    titles = {t.id: (t.course_code, t.title) for t in ctx.tasks}
    for c in detect_crunches(ctx.tasks, ctx.today):
        out.append(
            {
                "from": c.start.isoformat(), "to": c.end.isoformat(), "total_weight_pct": c.total_weight, "total_hours": c.total_hours,
                "tasks": [{"course": titles[s.task_id][0], "title": s.title, "due": s.due.isoformat(), "start_by": s.start_by.isoformat(), "days_behind": s.late_by_days} for s in c.suggestions],
            }
        )
    return {"crunches": out}


def get_priorities(ctx: AgentContext, a: LimitArgs) -> dict:
    return {"ranked_by_grade_per_hour": [{**asdict(p), "due": p.due.isoformat()} for p in points_per_hour(ctx.tasks, ctx.today, limit=a.limit)]}


def get_start_dates(ctx: AgentContext, a: LimitArgs) -> dict:
    s = sorted(start_dates(ctx.tasks, ctx.today).values(), key=lambda x: x.start_by)[: a.limit]
    return {"start_by": [{"title": x.title, "due": x.due.isoformat(), "start_by": x.start_by.isoformat(), "est_hours": x.hours, "days_behind": x.late_by_days} for x in s]}


def plan_tonight(ctx: AgentContext, a: SessionArgs) -> dict:
    items = plan_session(ctx.tasks, ctx.today, a.hours)
    for i in items:
        ctx.seen_event_ids.append(i.task_id)
    return {"hours_available": a.hours, "plan": [{**asdict(i), "due": i.due.isoformat()} for i in items]}


def get_study_schedule(ctx: AgentContext, a: ScheduleArgs) -> dict:
    from ..services.planner import build_schedule  # late import: planner imports insights, like this module

    s = build_schedule(ctx.user, a.days)
    for b in s["blocks"]:
        if b["event_id"]:
            ctx.seen_event_ids.append(b["event_id"])
    keep = ("day", "start", "end", "kind", "title", "course_code", "due")
    return {
        "free_hours": s["free_hours"], "planned_hours": s["planned_hours"], "using_default_free_time": s["default_availability"],
        "blocks": [{k: b[k] for k in keep} for b in s["blocks"][:MAX_ITEMS]],
        "will_not_fit": s["shortfalls"],
    }


def _graded_course(ctx: AgentContext, ref: str):
    c = ctx.course(ref)
    cats = to_quant(c, ensure_categories(ctx.db, c))
    if not cats:
        raise ToolError(f"{c.code} has no grading breakdown yet; the student can add one in the course's Grades panel.")
    return c, cats


def get_grades(ctx: AgentContext, a: CourseArgs) -> dict:
    c, cats = _graded_course(ctx, a.course)
    s = summarize(cats)
    return {"course": c.code, "current_pct": s.current, "categories": [asdict(x) for x in s.categories], "warnings": s.warnings}


def grade_what_if(ctx: AgentContext, a: WhatIfArgs) -> dict:
    c, cats = _graded_course(ctx, a.course)
    return {"course": c.code, **asdict(what_if(cats, a.target))}


def grade_forecast(ctx: AgentContext, a: CourseArgs) -> dict:
    c, cats = _graded_course(ctx, a.course)
    g = default_config().grades
    f = forecast(cats, prior=prior(), sims=g.simulations, seed=c.id, letters=g.letters)
    return {"course": c.code, "median_pct": f.p50, "likely_range_pct": [f.p10, f.p90], "letter_probabilities": f.letters}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[AgentContext, Any], dict]
    grades: bool = False


TOOLS: list[Tool] = [
    Tool("get_courses", "The student's courses (code, name, instructor, meeting times, room).", NoArgs, get_courses),
    Tool("get_deadlines", "Deadlines with due date, weekday, time, type, % of grade, estimated hours and what they cover. Filter by dates, course, type, overdue.", DeadlinesArgs, get_deadlines),
    Tool("get_week_load", "How heavy each upcoming week is (0-100) and expected study hours.", WeeksArgs, get_week_load),
    Tool("get_crunches", "Clusters of big deadlines close together, with a start-by date for each.", NoArgs, get_crunches),
    Tool("get_priorities", "Upcoming work ranked by % of grade per estimated hour.", LimitArgs, get_priorities),
    Tool("get_start_dates", "When to start each upcoming task to finish on time (working backward from deadlines).", LimitArgs, get_start_dates),
    Tool("plan_tonight", "A study plan for the next N hours: overdue first, then due soon, then behind schedule, then best value.", SessionArgs, plan_tonight),
    Tool("get_study_schedule", "Study blocks placed in the student's free time for the next N days (earliest deadline first, plus spaced reviews before exams), and work that won't fit.", ScheduleArgs, get_study_schedule),
    Tool("get_grades", "Current grade and category averages for one course.", CourseArgs, get_grades, grades=True),
    Tool("grade_what_if", "Score needed on all remaining work in a course to reach a target final grade.", WhatIfArgs, grade_what_if, grades=True),
    Tool("grade_forecast", "Likely final grade range and letter-grade probabilities for a course.", CourseArgs, grade_forecast, grades=True),
]


def available_tools(share_grades: bool) -> list[Tool]:
    return [t for t in TOOLS if share_grades or not t.grades]


def describe(tools: list[Tool]) -> str:
    lines = []
    for t in tools:
        props = t.args.model_json_schema().get("properties", {})
        args = ", ".join(f"{k}: {v.get('type', v.get('anyOf', [{}])[0].get('type', 'any'))}" for k, v in props.items()) or "no arguments"
        lines.append(f"- {t.name}({args}): {t.description}")
    return "\n".join(lines)


def run_tool(ctx: AgentContext, name: str, args: dict, share_grades: bool) -> dict:
    tool = next((t for t in available_tools(share_grades) if t.name == name), None)
    if tool is None:
        hidden = any(t.name == name and t.grades for t in TOOLS)
        return {"error": "The student hasn't allowed the AI to see grades." if hidden else f"Unknown tool '{name}'."}
    try:
        parsed = tool.args.model_validate(args or {})
    except ValidationError as exc:
        return {"error": f"Bad arguments: {exc.errors()[0].get('msg', 'invalid')} ({exc.errors()[0].get('loc')})"}
    try:
        return json.loads(json.dumps(tool.fn(ctx, parsed), default=str))
    except ToolError as exc:
        return {"error": str(exc)}


def week_bounds(today: date, which: str) -> tuple[date, date]:
    monday = today - timedelta(days=today.weekday())
    if which == "next":
        monday += timedelta(days=7)
    return monday, monday + timedelta(days=6)

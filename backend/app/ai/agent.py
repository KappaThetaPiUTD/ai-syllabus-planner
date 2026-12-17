"""The planner chat agent ("Ask Paige").

Loop (provider-neutral, so it works with any model that can return JSON):
  1. Send the question, recent conversation, the tool list and any tool results so far.
  2. The model answers with JSON: either {"action": "call_tool", "tool", "args_json"} or
     {"action": "answer", "answer"}.
  3. Tool calls run against the student's data and the quant math (tools.py); results go back in.
  4. At most MAX_STEPS tool calls, then the model must answer.

Never invent dates or grades: every date and percentage in the answer is checked against the tool
results (guard.py). If something isn't backed by data, the model gets one chance to fix it; if it
still can't, the student gets an answer built directly from their data instead.

Grades stay on our server unless the student opts in: with sharing off, grade questions are
answered locally from quant (no model call) and grade tools aren't offered to the model.

Nothing here logs the question, the answer or any tool result.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta

from ..quant import default_config, forecast, summarize, what_if
from ..quant.plan import plan_session
from ..services import llm
from ..services.grades import ensure_categories, prior, to_quant
from . import guard
from .provider import LLMError, LLMProvider, QuotaError, get_provider
from .tools import AgentContext, ToolError, available_tools, describe, run_tool

log = logging.getLogger(__name__)
MAX_STEPS = 6  # tool results per answer, counting the preloaded deadlines
PRELOAD_DAYS = 14  # deadlines handed to the model up front, so most questions take one call
TIME_BUDGET = 25.0  # seconds for the whole answer; after that, answer from the planner data
RESULT_CHARS = 6000

AGENT_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["call_tool", "answer"]},
        "tool": {"type": "string", "description": "tool name when action is call_tool, else empty"},
        "args_json": {"type": "string", "description": "the tool's arguments as a JSON object, e.g. {\"hours\": 3}; \"{}\" if none"},
        "answer": {"type": "string", "description": "the reply to the student when action is answer, else empty"},
    },
    "required": ["action", "tool", "args_json", "answer"],
    "additionalProperties": False,
}

SYSTEM = """You are Paige, the study-planner assistant inside Syllasync, a student's syllabus planner app.

You answer questions about the student's deadlines, workload, study plan and (if available) grades.
You have tools that read the student's real data. Rules:
- Get every fact from a tool. Never state a date, deadline, score, grade or percentage that is not in
  a tool result or in the student's own message. If the data doesn't have it, say so.
- Write dates like "Tue, Oct 8" (weekday, month name, day). Don't compute new dates yourself.
- For "what should I do tonight / now / today?", call plan_tonight (use the hours the student gives,
  else 3). Explain the order briefly: overdue, due soon, behind schedule, best grade per hour.
- Tool result [1] is loaded for you before you start: the deadlines for the next 14 days. If it
  answers the question, reply right away without calling a tool. Otherwise call the tool you need.
- For "what's due ...", use result [1] when its dates cover the range; otherwise call get_deadlines
  with the right date range. "This week" runs Monday to Sunday; "next week" is the following Monday
  to Sunday.
- Be brief and friendly: a sentence or two, then short "- " bullets. **bold** for course codes.
- Each step, reply with JSON: {"action": "call_tool", "tool": ..., "args_json": "{...}", "answer": ""}
  to use a tool, or {"action": "answer", "tool": "", "args_json": "{}", "answer": "..."} to reply.
  Call one tool at a time; you'll see its result next step."""

# Questions about the student's own grades. "Worth 20%" (a deadline's weight) is NOT a grade question.
GRADE_WORDS = re.compile(
    r"\b(grade|grades|gpa|my scores?|passing|failing|letter grade|curve|what do i need|need to get|need on)\b"
    r"|\b(get|getting|end up with|finish with|make)\s+an?\s+[abcdf][+-]?(?=\s|$|[?.!,])"
    r"|\ban?\s+[abcdf][+-]?\s+(in|for)\b"  # "an A in CS 3345"
    r"|\b(chances?|odds|probability)\s+(of|to|for)\b",
    re.I,
)
TONIGHT_WORDS = re.compile(r"\b(tonight|right now|today|this evening|what should i (do|work on|study)|where (do|should) i start|next)\b", re.I)


@dataclass
class AgentResult:
    answer: str
    method: str  # provider name, "local" (computed here) or "rules"
    tools: list[str] = field(default_factory=list)
    verified: bool = True
    event_ids: list[int] = field(default_factory=list)
    # How the answer came about (anonymous admin metrics): local | no_ai | verified | repaired |
    # guard_fallback | quota | error
    outcome: str = ""


def _tag(r: AgentResult, outcome: str) -> AgentResult:
    r.outcome = outcome
    return r


# ---------------------------------------------------------------- answers built from data (no model)

def _fmt_day(d) -> str:
    return f"{d:%a}, {d:%b} {d.day}"


def answer_plan(ctx: AgentContext, hours: float = 3.0) -> AgentResult:
    items = plan_session(ctx.tasks, ctx.today, hours)
    if not items:
        return AgentResult("Nothing needs your time right now. You're all caught up!", "local", ["plan_tonight"])
    why = {
        "overdue": lambda i: f"overdue since {_fmt_day(i.due)}",
        "due_soon": lambda i: "due today" if i.due == ctx.today else "due tomorrow",
        "behind": lambda i: f"due {_fmt_day(i.due)}; you're {i.late_by_days} day{'s' if i.late_by_days != 1 else ''} behind" if i.late_by_days else f"due {_fmt_day(i.due)}; start today to stay on track",
        "best_value": lambda i: f"due {_fmt_day(i.due)}; good grade-per-hour",
    }
    lines = [f"Here's a plan for the next {hours:g} hours:"]
    for i in items:
        part = "" if i.hours >= i.total_hours else f" of about {i.total_hours:g}h"
        lines.append(f"- **{i.course_code}** {i.title}: {i.hours:g}h{part} ({why[i.reason](i)})")
    return AgentResult("\n".join(lines), "local", ["plan_tonight"], True, [i.task_id for i in items])


def _target_from(question: str, letters: dict[str, float]) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", question)
    if m:
        return float(m.group(1))
    m = re.search(r"\b(?:an?|get|getting)\s+([abcdf])[+-]?\b", question, re.I)
    if m:
        return letters.get(m.group(1).upper())
    return None


def answer_grades_locally(ctx: AgentContext, question: str) -> AgentResult:
    """Grade questions answered with quant on our server; grades never reach the model."""
    courses = list(ctx.user.courses)
    if not courses:
        return AgentResult("You don't have any courses yet.", "local")
    try:
        mentioned = [c for c in courses if c.code and re.search(rf"\b{re.escape(c.code.split()[-1])}\b", question)]
        course = mentioned[0] if len(mentioned) == 1 else (courses[0] if len(courses) == 1 else None)
    except (ToolError, IndexError):
        course = None
    if course is None:
        return AgentResult(f"Which course do you mean? You have {', '.join(f'**{c.code}**' for c in courses)}.", "local")
    cats = to_quant(course, ensure_categories(ctx.db, course))
    if not cats:
        return AgentResult(
            f"I don't have a grading breakdown for **{course.code}** yet, so I can't work out grades. "
            "Add it in the Grades panel on the course page (for example, Exams 50%, Homework 30%).",
            "local", ["get_grades"],
        )
    letters = default_config().grades.letters
    s = summarize(cats)
    now = f"Your current grade in **{course.code}** is **{s.current:g}%**." if s.current is not None else f"You haven't entered any scores for **{course.code}** yet."
    q = question.lower()
    target = _target_from(question, letters)
    if target is not None and re.search(r"need|get|reach|make|keep", q):
        w = what_if(cats, target)
        if w.already_secured:
            tail = f"You've already locked in {target:g}%, even with 0 on everything left."
        elif not w.reachable:
            tail = f"{target:g}% is out of reach: the most you can finish with is {w.ceiling:g}%."
        elif w.required is None:
            tail = "There's nothing left to grade."
        else:
            tail = f"To finish with {target:g}%, you need about **{w.required:g}%** on all remaining work."
        return AgentResult(f"{now} {tail}", "local", ["grade_what_if"])
    if re.search(r"chance|likely|probab|odds|forecast|predict|end up", q):
        g = default_config().grades
        f = forecast(cats, prior=prior(), sims=g.simulations, seed=course.id, letters=g.letters)
        best = sorted(f.letters.items(), key=lambda kv: kv[1], reverse=True)
        odds = ", ".join(f"{k} {round(v * 100):g}%" for k, v in best if v >= 0.01)
        return AgentResult(f"{now} You'll most likely finish around **{f.p50:g}%** (between {f.p10:g}% and {f.p90:g}%). Chances: {odds}.", "local", ["grade_forecast"])
    return AgentResult(now, "local", ["get_grades"])


def answer_by_rules(ctx: AgentContext, question: str, note: str = "") -> AgentResult:
    """When no model is available: plan, grade, or deadline-list answers straight from the data."""
    if GRADE_WORDS.search(question):
        r = answer_grades_locally(ctx, question)
    elif TONIGHT_WORDS.search(question):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hours?)\b", question, re.I)
        r = answer_plan(ctx, float(m.group(1)) if m else 3.0)
    else:
        from ..services.assistant import _rules_answer

        events = [e for e in ctx.events.values()]
        text, related = _rules_answer(question, events, ctx.today)
        r = AgentResult(text, "rules", ["get_deadlines"], True, [e.id for e in related])
    if r.method == "local":
        r.method = "rules" if note else "local"
    if note:
        r.answer = f"{r.answer}\n\n{note}"
    return r


# ---------------------------------------------------------------- the model loop

def _render(question: str, history: list[dict], ctx: AgentContext, steps: list[dict], tools_text: str, extra: str = "") -> str:
    parts = [
        f"Today: {_fmt_day(ctx.today)}, {ctx.today.year} ({ctx.today.isoformat()}). Tomorrow: {_fmt_day(ctx.today + timedelta(days=1))}.",
        f"Student's courses: {', '.join(c.code for c in ctx.user.courses) or 'none'}.",
        f"Grades available to you: {'yes' if ctx.share_grades else 'no (the student keeps grades private; say grade questions are answered without AI)'}.",
        "Tools:\n" + tools_text,
    ]
    if history:
        convo = "\n".join(f"{'Student' if h['role'] == 'user' else 'Paige'}: {h['text'][:800]}" for h in history[-6:])
        parts.append("Conversation so far:\n" + convo)
    parts.append(f"Student's question: {question}")
    if steps:
        parts.append(
            "Tool results so far:\n"
            + "\n".join(f"[{i + 1}] {s['tool']}({json.dumps(s['args'])}) -> {json.dumps(s['result'], default=str)[:RESULT_CHARS]}" for i, s in enumerate(steps))
        )
    if extra:
        parts.append(extra)
    parts.append("Reply with the next step as JSON.")
    return "\n\n".join(parts)


def _ask(provider: LLMProvider, user: str, used: list[str]) -> dict:
    data, name = provider.generate_json(SYSTEM, user, AGENT_SCHEMA, fast=True)
    used.append(name)
    return data if isinstance(data, dict) else {}


def run_agent(ctx: AgentContext, question: str, history: list[dict] | None = None, provider: LLMProvider | None = None) -> AgentResult:
    history = history or []
    provider = provider or get_provider()

    # Grade questions never go to the model unless the student allowed it.
    if not ctx.share_grades and GRADE_WORDS.search(question):
        return _tag(answer_grades_locally(ctx, question), "local")
    if not provider.available():
        return _tag(answer_by_rules(ctx, question), "no_ai")

    tools = available_tools(ctx.share_grades)
    tools_text = describe(tools)
    steps: list[dict] = [_preload(ctx)]
    used: list[str] = []  # which provider answered each step
    try:
        with llm.time_budget(TIME_BUDGET):
            return _run(ctx, question, history, provider, tools_text, steps, used)
    except QuotaError:
        return _tag(answer_by_rules(ctx, question, note="The free AI limit for today has been reached, so this answer comes straight from your planner."), "quota")
    except Exception as exc:  # any model failure or a slow model: answer from the data instead
        log.warning("Agent failed (%s); answering from the data", type(exc).__name__)
        return _tag(answer_by_rules(ctx, question), "error")


def _preload(ctx: AgentContext) -> dict:
    """The next two weeks of deadlines, as if the model had asked for them. Most questions are about
    these, so the model can usually answer in one call instead of calling a tool first."""
    args = {"start": ctx.today.isoformat(), "end": (ctx.today + timedelta(days=PRELOAD_DAYS - 1)).isoformat()}
    seen = len(ctx.seen_event_ids)
    result = run_tool(ctx, "get_deadlines", args, ctx.share_grades)
    del ctx.seen_event_ids[seen:]  # shown as cards only if the answer names them (_named)
    return {"tool": "get_deadlines", "args": args, "result": result}


def _named(answer: str, preloaded: dict) -> list[int]:
    low = answer.lower()
    return [d["id"] for d in preloaded.get("deadlines", []) if d.get("title") and d["title"].lower() in low]


def _run(ctx: AgentContext, question: str, history: list[dict], provider: LLMProvider, tools_text: str,
         steps: list[dict], used: list[str]) -> AgentResult:
    answer = ""
    for _ in range(MAX_STEPS + 1):
        force = "You've used all your tool calls: answer now." if len(steps) >= MAX_STEPS else ""
        out = _ask(provider, _render(question, history, ctx, steps, tools_text, force), used)
        if out.get("action") == "call_tool" and not force:
            name = str(out.get("tool", ""))
            try:
                args = json.loads(out.get("args_json") or "{}")
                if not isinstance(args, dict):
                    raise ValueError
            except ValueError:
                steps.append({"tool": name, "args": {}, "result": {"error": "args_json must be a JSON object"}})
                continue
            steps.append({"tool": name, "args": args, "result": run_tool(ctx, name, args, ctx.share_grades)})
            continue
        answer = str(out.get("answer", "")).strip()
        break
    if not answer:
        raise LLMError("the model gave no answer")
    if "\n" not in answer:  # bullets written on one line: put each on its own line
        answer = re.sub(r"\s+-\s+(?=\*\*)", "\n- ", answer)

    user_text = question + " " + " ".join(h["text"] for h in history if h.get("role") == "user")
    dates, nums = guard.allowed_facts([s["result"] for s in steps], user_text, ctx.today)
    bad = guard.violations(answer, dates, nums)
    repaired = bool(bad)
    if bad:
        fix = (
            f"Your answer mentions {', '.join(bad)}, which isn't in the tool results. Rewrite it using only facts from the "
            "tool results (call another tool if you need to). Reply with action \"answer\"."
        )
        out = _ask(provider, _render(question, history, ctx, steps, tools_text, fix), used)
        answer = str(out.get("answer", "")).strip() or answer
        bad = guard.violations(answer, dates, nums)
    if bad:
        r = answer_by_rules(ctx, question)
        r.answer = r.answer + "\n\n(I couldn't double-check the AI's answer against your data, so this one comes straight from your planner.)"
        r.verified = True
        r.tools = [s["tool"] for s in steps[1:]] + r.tools
        return _tag(r, "guard_fallback")
    method = used[-1] if used else "ai"
    ids = list(dict.fromkeys(ctx.seen_event_ids + _named(answer, steps[0]["result"])))[:8]
    return _tag(AgentResult(answer, method, [s["tool"] for s in steps[1:]], True, ids), "repaired" if repaired else "verified")

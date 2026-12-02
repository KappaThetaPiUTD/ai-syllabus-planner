"""Rule-based deadline answers ("what's due next week?"), the fallback when no AI is available.

The chat agent itself lives in app/ai/agent.py.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..models import Event


def _window(question: str, today: date) -> tuple[date, date] | None:
    q = question.lower()
    monday = today - timedelta(days=today.weekday())
    if "next week" in q:
        return monday + timedelta(days=7), monday + timedelta(days=13)
    if "this week" in q:
        return today, monday + timedelta(days=6)
    if "tomorrow" in q:
        return today + timedelta(days=1), today + timedelta(days=1)
    if "today" in q:
        return today, today
    if "this month" in q:
        nxt = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        return today, nxt - timedelta(days=1)
    m = re.search(r"next (\d+) days", q)
    if m:
        return today, today + timedelta(days=int(m.group(1)))
    return None


def _rules_answer(question: str, events: list[Event], today: date) -> tuple[str, list[Event]]:
    q = question.lower()
    window = _window(question, today)
    pool = [e for e in events if not e.completed]
    for t in ["exam", "quiz", "project", "homework", "reading", "lab"]:
        if t in q:
            pool = [e for e in pool if e.type == t]
            break
    if window:
        start, end = window
        pool = [e for e in pool if start <= e.due_date <= end]
        label = f"between {start:%a %b %d} and {end:%a %b %d}"
    else:
        pool = [e for e in pool if e.due_date >= today][:10]
        label = "coming up next"
    if not pool:
        return f"You have nothing {label}.", []
    lines = [f"Here's what you have {label}:"]
    for e in pool:
        when = e.due_date.strftime("%a %b %d") + (f" at {e.due_time:%I:%M %p}" if e.due_time else "")
        lines.append(f"• {when} - {e.course.code}: {e.title} ({e.type})")
    return "\n".join(lines), pool

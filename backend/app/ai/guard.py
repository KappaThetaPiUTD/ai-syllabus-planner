"""Guard against invented facts: every date and percentage in the agent's answer must come from a
tool result (or the student's own message).

Dates are recognized as month-name dates ("Oct 8", "October 8th", "Dec. 4") and ISO dates
("2026-10-08"); the model is told to write dates that way. A date is allowed if the same
month and day appears in any tool result (as an ISO date), the conversation, or is today/tomorrow.

Percentages ("85%", "96.5 %") are allowed if they're within 0.6 of a number in the tool results
(rounding), or of such a number times 100 (probabilities 0-1 shown as %), or appear in the
student's message. 0% and 100% are always allowed.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
NAMED_DATE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def dates_in(text: str) -> set[tuple[int, int]]:
    out = {(MONTHS[m.group(1).lower()[:3]], int(m.group(2))) for m in NAMED_DATE.finditer(text)}
    out |= {(int(m.group(2)), int(m.group(3))) for m in ISO_DATE.finditer(text)}
    return {(mo, d) for mo, d in out if 1 <= mo <= 12 and 1 <= d <= 31}


def _walk(x: Any, dates: set, nums: set) -> None:
    if isinstance(x, dict):
        for v in x.values():
            _walk(v, dates, nums)
    elif isinstance(x, list):
        for v in x:
            _walk(v, dates, nums)
    elif isinstance(x, bool):
        return
    elif isinstance(x, (int, float)):
        nums.add(float(x))
        if 0 <= x <= 1:
            nums.add(float(x) * 100)
    elif isinstance(x, str):
        dates |= dates_in(x)
        nums |= {float(m.group(1)) for m in PERCENT.finditer(x)}


def allowed_facts(results: list[Any], user_text: str, today: date) -> tuple[set[tuple[int, int]], set[float]]:
    dates: set[tuple[int, int]] = set()
    nums: set[float] = {0.0, 100.0}
    _walk(results, dates, nums)
    dates |= dates_in(user_text)
    nums |= {float(m.group(1)) for m in PERCENT.finditer(user_text)}
    for d in (today, today + timedelta(days=1)):
        dates.add((d.month, d.day))
    return dates, nums


def violations(answer: str, dates: set[tuple[int, int]], nums: set[float], tol: float = 0.6) -> list[str]:
    bad = []
    names = list(MONTHS)
    for mo, d in sorted(dates_in(answer) - dates):
        bad.append(f"date {names[mo - 1].title()} {d}")
    for m in PERCENT.finditer(answer):
        v = float(m.group(1))
        if not any(abs(v - n) <= tol for n in nums):
            bad.append(f"{m.group(0).strip()}")
    return bad

"""Change detection: read an announcement or email the student pasted and propose changes to their
deadlines ("Midterm 2 is moved to Thursday, Oct 10", "no quiz this week", "HW 7 is now due at 5pm").

Pipeline:
  1. The model lists candidate changes as JSON (CHANGES_SCHEMA), each with an exact quote from the
     message as evidence. It sees the student's upcoming deadlines (titles and dates, never grades)
     so it can name the item the message refers to.
  2. Every candidate is *grounded* here, in code, before the student sees it:
       - the evidence quote must really be in the message (whitespace and case ignored);
       - the item must match one of the student's deadlines by title (same matcher as Canvas
         reconciliation: numbers must agree), except for brand-new items;
       - a new date must be written in the message: "Oct 10", "10/10", "2026-10-10", or a weekday
         name ("Thursday") that lands within 14 days after the message was sent (then confidence
         is lowered a little, since "Thursday" could mean either week);
       - a new weight must appear in the message as a percentage.
     Anything that fails is dropped and reported as "couldn't confirm", never proposed.
  3. Without AI (or if it fails), a small rule-based reader catches the common phrasings:
     moved/postponed/rescheduled/pushed/extended ... to <date>, and cancelled.
Nothing here writes to the database: the router turns grounded changes into ProposedChange rows.
The message itself is never stored or logged; only the short evidence quote is kept (encrypted).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .guard import MONTHS, NAMED_DATE
from .provider import LLMError, LLMProvider, QuotaError, get_provider
from .reconcile import numbers, tokens

KINDS = ("date_change", "time_change", "cancelled", "new_item", "weight_change", "location_change")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MAX_CHARS = 8000

CHANGES_SCHEMA = {
    "type": "object",
    "properties": {
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "course": {"type": "string"},
                    "item": {"type": "string"},
                    "item_type": {"type": "string"},
                    "new_date": {"type": "string"},
                    "new_time": {"type": "string"},
                    "new_weight": {"type": "string"},
                    "new_location": {"type": "string"},
                    "evidence": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["kind", "course", "item", "item_type", "new_date", "new_time", "new_weight", "new_location", "evidence", "confidence"],
            },
        }
    },
    "required": ["changes"],
}

SYSTEM = """You read a course announcement or email a student received and list changes to their deadlines.
Only list changes the message actually states. Do not guess. If nothing changes, return an empty list.
For each change:
- kind: date_change, time_change, cancelled, new_item, weight_change or location_change
- course: the course code if the message says it, else ""
- item: the deadline it is about, using the student's own title from the list when it matches
- item_type (only for new_item): exam, quiz, homework, project, reading, lab, presentation or other
- new_date: YYYY-MM-DD, resolved using the message date; "" if not a date change or new item
- new_time: HH:MM 24-hour, or ""
- new_weight: like "15%", or ""
- new_location: room or building, or ""
- evidence: copy the exact sentence from the message that says this, word for word
- confidence: 0 to 1"""


@dataclass(frozen=True)
class Deadline:
    id: int
    course_id: int
    course_code: str
    title: str
    type: str
    due: date


@dataclass
class Change:
    kind: str
    event_id: int | None
    course_id: int | None
    item: str
    new_date: date | None = None
    new_time: str = ""
    new_weight: str = ""
    new_location: str = ""
    item_type: str = "other"
    evidence: str = ""
    confidence: float = 0.0


@dataclass
class Detected:
    changes: list[Change] = field(default_factory=list)
    unconfirmed: list[str] = field(default_factory=list)  # short reasons, for the student
    method: str = "rules"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def quote_in(evidence: str, message: str) -> bool:
    e = _norm(evidence).strip(" .\"'")
    return len(e) >= 6 and e in _norm(message)


def match_item(name: str, course_code: str, deadlines: list[Deadline]) -> Deadline | None:
    """Best title match (numbers must agree); ties broken by course code if the message gave one."""
    tn, nn = tokens(name), numbers(name)
    best, best_score = None, 0.0
    for d in deadlines:
        nd = numbers(d.title)
        if nn and nd and not (nn & nd):
            continue
        td = tokens(d.title)
        sc = len(tn & td) / len(tn | td) if tn | td else 0.0
        if course_code and _norm(course_code).replace(" ", "") == _norm(d.course_code).replace(" ", ""):
            sc += 0.15
        if sc > best_score:
            best, best_score = d, sc
    return best if best_score >= 0.5 else None


def date_supported(d: date, message: str, sent: date) -> float | None:
    """1.0 if the date is written out in the message, 0.85 if only its weekday is (and it falls in
    the next two weeks), else None."""
    text = message.lower()
    if (d.month, d.day) in {(MONTHS[m.group(1).lower()[:3]], int(m.group(2))) for m in NAMED_DATE.finditer(message)}:
        return 1.0
    if d.isoformat() in text or re.search(rf"(?<!\d){d.month}/0?{d.day}(?!\d)|(?<!\d)0{d.month}/0?{d.day}(?!\d)", text):
        return 1.0
    if 0 < (d - sent).days <= 14 and re.search(rf"\b{WEEKDAYS[d.weekday()]}\b", text):
        return 0.85
    if (d - sent).days == 1 and "tomorrow" in text:
        return 0.9
    return None


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime((s or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def ground(raw: dict, message: str, deadlines: list[Deadline], sent: date) -> tuple[Change | None, str]:
    kind = raw.get("kind")
    if kind not in KINDS:
        return None, "unknown kind of change"
    evidence = str(raw.get("evidence") or "")[:300]
    if not quote_in(evidence, message):
        return None, "its quote isn't in the message"
    conf = max(0.0, min(1.0, float(raw.get("confidence") or 0.0)))
    item = str(raw.get("item") or "").strip()[:200]
    course = str(raw.get("course") or "")
    match = match_item(item, course, deadlines) if item else None
    if kind != "new_item" and match is None:
        return None, f"couldn't tell which deadline “{item or 'it'}” is"
    ch = Change(kind, match.id if match else None, match.course_id if match else None, item, evidence=evidence, confidence=conf)
    if kind in ("date_change", "new_item"):
        d = _parse_date(raw.get("new_date", ""))
        support = date_supported(d, message, sent) if d else None
        if support is None:
            return None, f"the new date for “{item}” isn't written in the message"
        ch.new_date, ch.confidence = d, round(conf * support, 3)
    if kind == "time_change" or raw.get("new_time"):
        t = str(raw.get("new_time") or "")
        if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", t):
            if kind == "time_change":
                return None, "no readable new time"
            t = ""
        ch.new_time = t
    if kind == "weight_change":
        w = re.match(r"\s*(\d+(?:\.\d+)?)\s*%?", str(raw.get("new_weight") or ""))
        if not w or not re.search(rf"(?<![\d.]){re.escape(w.group(1))}\s*%", message):
            return None, "the new weight isn't in the message"
        ch.new_weight = f"{w.group(1)}%"
    if kind == "location_change":
        loc = str(raw.get("new_location") or "").strip()[:120]
        if not loc or _norm(loc) not in _norm(message):
            return None, "the new room isn't in the message"
        ch.new_location = loc
    if kind == "new_item":
        ch.item_type = raw.get("item_type") if raw.get("item_type") in ("exam", "quiz", "homework", "project", "reading", "lab", "presentation") else "other"
        code = re.sub(r"\s+", "", course.lower())
        ch.course_id = next((d.course_id for d in deadlines if code and d.course_code.replace(" ", "").lower() == code), None)
    return ch, ""


# ---------------------------------------------------------------- rule-based fallback

_MOVE = re.compile(r"\b(moved|postponed|rescheduled|pushed( back)?|delayed|extended|now due|will be due|is due)\b", re.I)
_CANCEL = re.compile(r"\b(cancel+ed|no longer|will not (be|have)|won'?t (be|have)|there is no|there will be no)\b", re.I)


def _sentences(message: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", message) if s.strip()]


def _first_date(sentence: str, sent: date) -> date | None:
    m = NAMED_DATE.search(sentence)
    if m:
        d = date(sent.year, MONTHS[m.group(1).lower()[:3]], int(m.group(2)))
        return d if d >= sent - timedelta(days=30) else date(sent.year + 1, d.month, d.day)
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b", sentence, re.I):
            ahead = (i - sent.weekday()) % 7 or 7
            return sent + timedelta(days=ahead)
    return None


def rules(message: str, deadlines: list[Deadline], sent: date) -> list[dict]:
    out = []
    for s in _sentences(message):
        ts = tokens(s)
        named = [d for d in deadlines if tokens(d.title) and tokens(d.title) <= ts]  # every word of the title is in the sentence
        if not named:
            continue
        match = max(named, key=lambda d: (len(tokens(d.title)), d.due))
        if _CANCEL.search(s):
            out.append({"kind": "cancelled", "item": match.title, "course": match.course_code, "evidence": s, "confidence": 0.6})
        elif _MOVE.search(s):
            d = _first_date(s.split(_MOVE.search(s).group(0), 1)[-1], sent)
            if d:
                out.append({"kind": "date_change", "item": match.title, "course": match.course_code, "new_date": d.isoformat(), "evidence": s, "confidence": 0.6})
    return out


# ---------------------------------------------------------------- entry point

def detect(message: str, deadlines: list[Deadline], sent: date, provider: LLMProvider | None = None) -> Detected:
    message = (message or "")[:MAX_CHARS]
    provider = provider or get_provider()
    result = Detected()
    raw: list[dict] = []
    if provider.available():
        listing = "\n".join(f"- {d.course_code}: {d.title} ({d.type}, due {d.due.isoformat()})" for d in deadlines[:80]) or "(none)"
        prompt = f"Message date: {sent.isoformat()} ({sent:%A})\n\nThe student's upcoming deadlines:\n{listing}\n\nMessage:\n\"\"\"\n{message}\n\"\"\""
        try:
            data, result.method = provider.generate_json(SYSTEM, prompt, CHANGES_SCHEMA)
            raw = list(data.get("changes") or [])[:20]
        except (QuotaError, LLMError, ValueError, TypeError):
            raw = []
            result.method = "rules"
    if result.method == "rules":
        raw = rules(message, deadlines, sent)
    seen = set()
    for r in raw:
        ch, why = ground(r, message, deadlines, sent)
        if ch is None:
            result.unconfirmed.append(why)
            continue
        key = (ch.kind, ch.event_id, ch.new_date, ch.new_time, ch.new_weight, ch.new_location, ch.item.lower() if ch.kind == "new_item" else "")
        if key not in seen:
            seen.add(key)
            result.changes.append(ch)
    return result

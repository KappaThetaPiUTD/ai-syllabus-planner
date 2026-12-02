"""Rule-based syllabus parsing and shared extraction types.

The AI path lives in app/ai/extraction.py; this module keeps what doesn't need a model: the
dataclasses the pipeline uses, the regex/keyword parser (the fallback when no AI is available),
"is this a syllabus?" and "is this a school-calendar date?" checks, and course-code normalizing.

"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time

from dateutil import parser as dateparser

from ..config import get_settings
from . import llm

log = logging.getLogger(__name__)
settings = get_settings()

EVENT_TYPES = ["exam", "quiz", "homework", "project", "reading", "lab", "presentation", "other"]


@dataclass
class ExtractedEvent:
    title: str
    type: str
    due_date: date
    due_time: time | None = None
    description: str = ""
    weight: str = ""
    source_text: str = ""
    confidence: float = 0.5


@dataclass
class ExtractionResult:
    method: str
    events: list[ExtractedEvent] = field(default_factory=list)
    summary: str = ""
    course: dict = field(default_factory=dict)
    grading: list[dict] = field(default_factory=list)
    is_syllabus: bool = True
    not_syllabus_reason: str = ""
    raw: dict | None = None  # the AI's JSON, cached so the same file is never sent twice


class NotASyllabus(Exception):
    pass


class LLMOutputInvalid(Exception):
    """The model answered, but not in the required format."""


COURSE_FIELDS = ["code", "name", "instructor", "semester", "school", "instructor_email", "location", "meeting_times", "office_hours", "description"]


# ---------------------------------------------------------------------------
# Rule-based fallback (no API key needed)
# ---------------------------------------------------------------------------

MONTHS = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE_PATTERNS = [
    re.compile(rf"\b{MONTHS}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?\b", re.I),
    re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
]
TIME_PATTERN = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", re.I)
KEYWORDS = [  # order matters: "Final Project" is a project, "Final Exam" is an exam
    ("project", r"\b(project|milestone|proposal)\b"),
    ("exam", r"\b(exam|midterm|final|test)\b"),
    ("quiz", r"\bquiz"),
    ("presentation", r"\bpresentation"),
    ("lab", r"\blab\b"),
    ("homework", r"\b(homework|hw\s?\d|assignment|problem set|pset|essay|paper)\b"),
    ("reading", r"\b(read|reading|chapter)\b"),
]

# School-calendar dates that are not work for the student. Used to drop them from AI and rule results.
CALENDAR_ONLY = re.compile(
    r"\b(last|first) (day|week) of (class|classes|instruction|semester|term)\b|\bno class(es)?\b|\bclass(es)? (cancel+ed|begins?|ends?|resumes?)\b"
    r"|\bholiday\b|\b(spring|fall|winter|thanksgiving|mid-?term|semester) break\b|\bthanksgiving\b|\blabor day\b"
    r"|\b(martin luther king|mlk) (jr\.? )?day\b|\bmemorial day\b|\bcensus (day|date)\b|\breading (day|days|period)\b"
    r"|\b(add|drop|add/drop|withdraw(al)?)\s*(/\s*drop)?\s*(deadline|date|period|day)\b|\blast day to (add|drop|withdraw)\b"
    r"|\boffice hours?\b|\bgrades? (are )?(posted|due from instructors)\b|\bcommencement\b|\bgraduation\b|\buniversity closed\b",
    re.I,
)
WORK_WORDS = re.compile(r"\b(exam|midterm|final|quiz|test|homework|hw|assignment|project|paper|essay|lab|presentation|due|submit|reading)\b", re.I)


COURSE_CODE = re.compile(r"\b([A-Za-z]{2,5})[\s\-_]?(\d{3,4}[A-Za-z]?)\b")


def normalize_code(s: str) -> str:
    """'cs3345', 'CS-3345.001' and 'CS 3345' all become 'CS 3345'."""
    m = COURSE_CODE.search(s or "")
    return f"{m.group(1).upper()} {m.group(2).upper()}" if m else ""


def _rule_course(text: str) -> dict:
    """Best-effort course details without AI: code, instructor, semester, email."""
    head = text[:4000]
    info = {k: "" for k in COURSE_FIELDS}
    info["code"] = normalize_code(head)
    m = re.search(r"\b(?:Instructor|Professor|Lecturer|Faculty)\s*:?\s*((?:Dr\.|Prof\.)?\s*[A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+){0,2})", head)
    if not m:
        m = re.search(r"\b((?:Dr|Prof)\.\s+[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?)", head)
    if m:
        info["instructor"] = m.group(1).strip()
    m = re.search(r"\b(Spring|Summer|Fall|Autumn|Winter)\s+(20\d{2})\b", head, re.I)
    if m:
        info["semester"] = f"{m.group(1).title()} {m.group(2)}"
    m = re.search(r"[\w.+-]+@[\w-]+\.(?:edu|com|org|net)\b", head)
    if m:
        info["instructor_email"] = m.group(0)
    return info


def is_calendar_only(title: str, source: str = "") -> bool:
    """True for dates like 'Last day of classes' or 'Spring Break' that aren't assignments."""
    if not CALENDAR_ONLY.search(title):
        return False
    # "Final exam (last day of class)" is still an exam: keep anything that names real work.
    return not WORK_WORDS.search(CALENDAR_ONLY.sub(" ", title))


def _detect_year(text: str, reference_date: date) -> int:
    m = re.search(r"\b(Spring|Summer|Fall|Autumn|Winter)\s+(20\d{2})\b", text, re.I)
    if m:
        return int(m.group(2))
    m = re.search(r"\b(20\d{2})\b", text)
    return int(m.group(1)) if m else reference_date.year


SYLLABUS_WORDS = re.compile(
    r"\b(syllabus|course|instructor|professor|office hours|grading|grade|exam|midterm|quiz|homework|"
    r"assignment|schedule|semester|credit|attendance|prerequisite|textbook|lecture)\b",
    re.I,
)


def looks_like_syllabus(text: str) -> tuple[bool, str]:
    """Cheap check used when no AI is available (the AI makes its own call when it is)."""
    words = {m.group(0).lower() for m in SYLLABUS_WORDS.finditer(text[:60_000])}
    has_date = any(p.search(text) for p in DATE_PATTERNS)
    if len(words) >= 3 and has_date:
        return True, ""
    if not has_date:
        return False, "No dates were found in this file, so it doesn't look like a syllabus."
    return False, "This file doesn't mention things a syllabus usually has (instructor, grading, exams, schedule)."


def _rule_extract(text: str, reference_date: date) -> ExtractionResult:
    year = _detect_year(text, reference_date)
    default = datetime(year, 1, 1)
    events: list[ExtractedEvent] = []
    seen: set[tuple[str, date]] = set()

    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if len(line) < 4:
            continue
        etype = next((t for t, pat in KEYWORDS if re.search(pat, line, re.I)), None)
        if etype is None:
            continue
        for pat in DATE_PATTERNS:
            m = pat.search(line)
            if not m:
                continue
            try:
                d = dateparser.parse(m.group(0).replace(".", ""), default=default, fuzzy=True).date()
            except (ValueError, OverflowError):
                continue
            # Title = the line with the date removed, tidied up.
            title = (line[: m.start()] + line[m.end():]).strip(" -–—:|,\t")
            title = re.sub(r"\s{2,}", " ", title)[:120] or etype.title()
            t = None
            tm = TIME_PATTERN.search(line)
            if tm:
                hour = int(tm.group(1)) % 12 + (12 if tm.group(3).lower().startswith("p") else 0)
                t = time(hour, int(tm.group(2) or 0))
            key = (title.lower(), d)
            if key in seen:
                break
            seen.add(key)
            events.append(
                ExtractedEvent(
                    title=title,
                    type=etype,
                    due_date=d,
                    due_time=t,
                    source_text=line[:500],
                    confidence=0.55 if m.re is DATE_PATTERNS[0] else 0.4,
                )
            )
            break

    events.sort(key=lambda e: e.due_date)
    return ExtractionResult(
        method="rules",
        events=events,
        course=_rule_course(text),
        summary="Extracted with the built-in rule-based parser (add a free GEMINI_API_KEY for AI extraction). "
        "Please review every item carefully.",
    )


# ---------------------------------------------------------------- course names and schools

TERM_LABEL = re.compile(
    r"^\s*(?:(?:fall|spring|summer|winter|autumn)\s*'?\d{2,4}|\d{2,4}\s*(?:fall|spring|summer|winter|[fsuw])|[fsuw]\s*\d{2,4})\s*$",
    re.I,
)


def is_term_label(s: str) -> bool:
    """'F26', '26F', 'Fall 2026', 'S 2027': a term, not a course name (Canvas labels end with one)."""
    return bool(TERM_LABEL.match(s or ""))


def canvas_course_name(label: str) -> str:
    """'MATH 2418.001 - Linear Algebra - F26' -> 'Linear Algebra'; 'MATH 2418.001 - F26' -> ''."""
    parts = [p.strip() for p in (label or "").split(" - ")][1:]
    return " - ".join(p for p in parts if p and not is_term_label(p) and not normalize_code(p) == p.upper())


_SCHOOL_ALIASES = {
    "utd": "university of texas at dallas",
    "ut dallas": "university of texas at dallas",
    "univ of texas at dallas": "university of texas at dallas",
    "the university of texas at dallas": "university of texas at dallas",
}


def school_key(s: str) -> str:
    """Spelling-insensitive key: 'The University of Texas at Dallas', 'University of Texas at Dallas'
    and 'UTD' are the same school."""
    k = re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower())
    k = re.sub(r"\s+", " ", k).strip()
    k = _SCHOOL_ALIASES.get(k, k)
    return re.sub(r"^the ", "", k)


def same_school_spelling(existing: list[str], school: str) -> str:
    """Reuse the spelling the student already has for this school, so courses group together."""
    key = school_key(school)
    return next((s for s in existing if s and school_key(s) == key), school)

"""Step 2 of the pipeline: turn syllabus text into structured events.

Two strategies:
  * AI - free Google Gemini (or Groq / optional Claude, see llm.py). Returns
    structured JSON matching a schema: event type, date, time, material covered,
    the source line, and a confidence score.
  * Rules - a regex fallback so the app still works with no API key.

Either way the results are saved as *unconfirmed* events that the student
reviews before they show up as final or get sent to Google Calendar.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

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


COURSE_FIELDS = ["code", "name", "instructor", "semester", "school", "instructor_email", "location", "meeting_times", "office_hours", "description"]


# ---------------------------------------------------------------------------
# AI extraction with Claude
# ---------------------------------------------------------------------------

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "is_syllabus": {"type": "boolean"},
        "not_syllabus_reason": {"type": "string"},
        "course": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "name": {"type": "string"},
                "instructor": {"type": "string"},
                "semester": {"type": "string"},
                "school": {"type": "string"},
                "instructor_email": {"type": "string"},
                "location": {"type": "string"},
                "meeting_times": {"type": "string"},
                "office_hours": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": COURSE_FIELDS,
            "additionalProperties": False,
        },
        "grading": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"category": {"type": "string"}, "weight": {"type": "string"}},
                "required": ["category", "weight"],
                "additionalProperties": False,
            },
        },
        "summary": {"type": "string"},
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "type": {"type": "string", "enum": EVENT_TYPES},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "time": {"type": "string", "description": "HH:MM 24h, or empty string if not stated"},
                    "description": {"type": "string"},
                    "weight": {"type": "string"},
                    "source_text": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["title", "type", "date", "time", "description", "weight", "source_text", "confidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["is_syllabus", "not_syllabus_reason", "course", "grading", "summary", "events"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You extract a structured semester schedule from a college course syllabus.

First decide whether the document is actually a course syllabus or course schedule. If it is \
something else (a resume, lecture notes, a textbook chapter, a receipt, an essay, a blank or \
unreadable file...), set is_syllabus to false, give a short not_syllabus_reason such as \
"This looks like lecture slides about recursion", and return empty course/grading/events. \
Otherwise set is_syllabus to true and not_syllabus_reason to "".

Return every dated, gradeable or important item: exams, midterms, finals, quizzes, homework, \
problem sets, projects and their milestones, labs, presentations, papers, and assigned readings \
that have a specific date. Use "other" only for graded work that fits no other type (e.g. a \
participation log or a peer review).

Do NOT include school calendar dates that are not work for the student: first or last day of \
classes, holidays, breaks (spring break, Thanksgiving), "no class" days, reading days, add/drop or \
withdrawal deadlines, census day, office hours, regular lectures, or when grades are posted.

Rules:
- Return structured data, not a summary of the PDF.
- date must be an ISO date (YYYY-MM-DD). If the syllabus omits the year, infer it from the \
semester/term stated in the syllabus or from the reference date you are given.
- If a schedule table gives "Week N" with no explicit date, only include it when the syllabus \
gives enough information (e.g. a semester start date) to compute the date; lower the confidence.
- time is 24-hour HH:MM if a due time is stated, otherwise an empty string.
- description holds what the item covers, e.g. "Chapters 1 through 5", or submission details.
- weight is the grade weight if stated (e.g. "20%"), otherwise an empty string.
- source_text is the exact short line or phrase from the syllabus the item came from.
- confidence is between 0 and 1: 0.9+ when the date is explicit and unambiguous, lower when \
you inferred the year, computed a date from a week number, or the text is unclear.
- Do not invent items. If something has no date, leave it out.
- summary: 2-3 sentences describing the course and how it is graded.
- course: fill in what the syllabus states; use empty strings for anything not stated. \
school is the college or university name. location is the classroom (building and room). \
meeting_times is when class meets, e.g. "Tue/Thu 10:00-11:15 AM". description is one or two \
sentences on what the course covers.
- grading: the grade breakdown as stated, e.g. [{"category": "Exams", "weight": "40%"}]. \
Empty list if not stated."""


def _ai_extract(
    text: str, pdf_path: Path | None, reference_date: date, course_hint: str, assume_syllabus: bool = False
) -> ExtractionResult:
    pdf = pdf_path.read_bytes() if pdf_path is not None and pdf_path.suffix.lower() == ".pdf" else None
    prompt = (
        f"Reference date (today): {reference_date.isoformat()}\n"
        f"Course as entered by the student: {course_hint}\n\n"
        "Extract the schedule from this syllabus."
    )
    if assume_syllabus:
        prompt += (
            "\nThe student confirmed this document is their course syllabus or schedule: set is_syllabus "
            "to true and extract every dated item you can find."
        )
    if pdf is None:  # .txt upload
        prompt = f"<syllabus>\n{text}\n</syllabus>\n\n" + prompt
    data, provider = llm.generate_json(SYSTEM_PROMPT, prompt, EXTRACTION_SCHEMA, pdf=pdf, pdf_text=text)
    return result_from_ai(data, provider)


def result_from_ai(data: dict, provider: str) -> ExtractionResult:
    """Turn the AI's JSON (fresh or cached) into an ExtractionResult."""
    events: list[ExtractedEvent] = []
    for item in data.get("events", []) or []:
        try:
            d = date.fromisoformat(str(item["date"])[:10])
        except (ValueError, KeyError, TypeError):
            continue
        t = None
        if item.get("time"):
            try:
                t = time.fromisoformat(str(item["time"])[:5])
            except ValueError:
                t = None
        etype = item.get("type") if item.get("type") in EVENT_TYPES else "other"
        try:
            conf = max(0.0, min(1.0, float(item.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        events.append(
            ExtractedEvent(
                title=str(item.get("title", "")).strip()[:255] or "Untitled",
                type=etype,
                due_date=d,
                due_time=t,
                description=str(item.get("description", "") or ""),
                weight=str(item.get("weight", "") or "")[:50],
                source_text=str(item.get("source_text", "") or ""),
                confidence=conf,
            )
        )
    course = data.get("course") if isinstance(data.get("course"), dict) else {}
    course = {k: str(course.get(k, "") or "").strip() for k in COURSE_FIELDS}
    grading = [
        {"category": str(g.get("category", "")).strip()[:100], "weight": str(g.get("weight", "")).strip()[:20]}
        for g in (data.get("grading") or [])
        if isinstance(g, dict) and g.get("category")
    ]
    return ExtractionResult(
        method=provider,
        events=events,
        summary=str(data.get("summary", "")),
        course=course,
        grading=grading,
        # Older cached answers have no is_syllabus key: treat them as syllabi.
        is_syllabus=data.get("is_syllabus", True) is not False,
        not_syllabus_reason=str(data.get("not_syllabus_reason", "") or ""),
        raw={"provider": provider, "data": data},
    )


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


def _rules_checked(text: str, reference_date: date, check: bool) -> ExtractionResult:
    if check:
        ok, reason = looks_like_syllabus(text)
        if not ok:
            raise NotASyllabus(reason)
    return _rule_extract(text, reference_date)


def extract_events(
    text: str, pdf_path: Path | None, reference_date: date, course_hint: str = "", check_syllabus: bool = True
) -> ExtractionResult:
    """Raises NotASyllabus when the file clearly isn't one (unless check_syllabus=False)."""
    if settings.ai_enabled:
        try:
            result = _ai_extract(text, pdf_path, reference_date, course_hint, assume_syllabus=not check_syllabus)
        except Exception as exc:  # fall back rather than fail the upload
            log.warning("AI extraction failed (%s), falling back to rules", type(exc).__name__)
            if not text.strip():
                raise RuntimeError(f"AI extraction failed and the PDF has no selectable text: {exc}") from exc
            result = _rules_checked(text, reference_date, check_syllabus)
            why = llm.QUOTA_MESSAGE if isinstance(exc, llm.QuotaError) else f"AI extraction failed ({exc})."
            result.summary = f"{why} The rule-based parser was used instead. " + result.summary
            return result
        if check_syllabus and not result.is_syllabus:
            raise NotASyllabus(result.not_syllabus_reason or "This doesn't look like a course syllabus.")
        return result
    if not text.strip():
        raise RuntimeError(
            "This PDF has no selectable text (it may be scanned). Add a free GEMINI_API_KEY so the AI can read scanned PDFs."
        )
    return _rules_checked(text, reference_date, check_syllabus)

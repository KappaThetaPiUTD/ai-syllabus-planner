"""Syllabus -> structured, schema-validated JSON with a confidence on every field.

Flow: (cached answer for the same file) or (provider.generate_json with EXTRACTION_SCHEMA and the PDF)
-> validate with `schema.Extraction` -> run `checks.check`. Without an AI provider, or if every
provider fails, the rule-based parser runs and its output is wrapped in the same format with low
confidences, so everything it found lands in the review queue.

Nothing here logs syllabus text: only error types.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from pydantic import ValidationError

from ..services import extractor as legacy
from .checks import Anomaly, check
from .provider import LLMProvider, QuotaError, get_provider
from .schema import COURSE_FIELDS, EXTRACTION_SCHEMA, Extraction

log = logging.getLogger(__name__)
FORMAT_VERSION = 2

SYSTEM_PROMPT = """You extract structured data from a college course syllabus, as JSON.

First decide whether the document is a course syllabus or course schedule. If it is something \
else (a resume, lecture notes, a textbook chapter, a receipt...), set is_syllabus to false, give a \
short not_syllabus_reason, and return empty course/grading/events.

Every field has a "value" and a "confidence" from 0 to 1. Confidence means: how likely is this \
value exactly right? Use 0.9+ only when the syllabus states it plainly. Use 0.6-0.8 when you had to \
interpret (a date computed from "Week 5", a year inferred from the term, a weight read off a messy \
table). Use below 0.5 when you are guessing. Use value "" with confidence 1 when the syllabus \
clearly doesn't mention something, and with low confidence when you're unsure whether it does.

course: code, name, instructor, instructor_email, semester, school (college or university), \
location (building and room), meeting_times (e.g. "Tue/Thu 10:00-11:15 AM"), office_hours, \
description (one or two sentences on what the course covers).

grading: categories exactly as the grading breakdown lists them, with weight as written ("40%") or \
"" if not given, drop_lowest = how many lowest scores are dropped (0 if not stated), and a confidence \
per category. letter_scale: lowest % for each letter if the syllabus gives a scale, highest letter \
first. late_policy and other_policies: one short sentence each, "" if absent.

events: every dated, graded or important item: exams, midterms, finals, quizzes, homework, problem \
sets, projects and milestones, labs, presentations, papers, and assigned readings with a date. \
date is YYYY-MM-DD (infer the year from the term or the reference date, lowering confidence). \
time is 24-hour HH:MM if a due time is stated, else "". weight as written ("20%") or "". \
type is one of exam, quiz, homework, project, reading, lab, presentation, other. \
description: what it covers. source_text: the short exact line it came from.
Do NOT include school-calendar dates that aren't work (first/last day of class, holidays, breaks, \
no-class days, add/drop or withdrawal deadlines, office hours). Never invent items or dates.

summary: 2-3 sentences on the course and how it is graded."""


@dataclass
class Extracted:
    extraction: Extraction
    result: legacy.ExtractionResult  # flat form the rest of the pipeline uses
    anomalies: list[Anomaly]
    weights_total: float | None
    provider: str
    raw: dict | None = None  # what gets cached for the same file
    notes: list[str] = field(default_factory=list)


def parse(data: dict) -> Extraction:
    """Validate a model answer (current or older cached format)."""
    try:
        return Extraction.model_validate(data or {})
    except ValidationError as exc:
        raise legacy.LLMOutputInvalid(f"The AI's answer didn't match the expected format ({exc.error_count()} problems).") from exc


def to_result(ex: Extraction, provider: str) -> legacy.ExtractionResult:
    events = []
    for e in ex.events:
        try:
            d = date.fromisoformat(e.date.value[:10])
        except ValueError:
            continue  # reported by checks as bad_date
        t = None
        if e.time.value:
            try:
                t = time.fromisoformat(e.time.value[:5])
            except ValueError:
                t = None
        events.append(
            legacy.ExtractedEvent(
                title=e.title.value[:255] or "Untitled",
                type=e.type.value,
                due_date=d,
                due_time=t,
                description=e.description,
                weight=e.weight.value[:50],
                source_text=e.source_text,
                confidence=round(e.min_confidence, 3),
            )
        )
    return legacy.ExtractionResult(
        method=provider,
        events=events,
        summary=ex.summary,
        course={k: getattr(ex.course, k).value for k in COURSE_FIELDS},
        grading=[{"category": c.name, "weight": c.weight, "drop_lowest": c.drop_lowest} for c in ex.grading.categories],
        is_syllabus=ex.is_syllabus,
        not_syllabus_reason=ex.not_syllabus_reason,
    )


def from_rules(text: str, reference_date: date) -> Extraction:
    """The regex parser's findings in the same format, with honest (low) confidences."""
    r = legacy._rule_extract(text, reference_date)
    return Extraction(
        course={k: {"value": v, "confidence": 0.5 if v else 0.3} for k, v in r.course.items()},
        summary=r.summary,
        events=[
            {
                "title": {"value": e.title, "confidence": 0.5},
                "type": {"value": e.type, "confidence": 0.6},
                "date": {"value": e.due_date.isoformat(), "confidence": e.confidence},
                "time": {"value": e.due_time.strftime("%H:%M") if e.due_time else "", "confidence": 0.5},
                "weight": {"value": "", "confidence": 0.3},
                "source_text": e.source_text,
            }
            for e in r.events
        ],
    )


def _finish(ex: Extraction, provider: str, raw: dict | None, notes: list[str] | None = None) -> Extracted:
    anomalies, total = check(ex)
    result = to_result(ex, provider)
    result.raw = raw
    if notes:
        result.summary = " ".join(notes + [result.summary]).strip()
    return Extracted(ex, result, anomalies, total, provider, raw, notes or [])


def extract_syllabus(
    text: str,
    pdf_path: Path | None,
    reference_date: date,
    course_hint: str = "",
    check_syllabus: bool = True,
    cached: dict | None = None,
    provider: LLMProvider | None = None,
) -> Extracted:
    """Raises legacy.NotASyllabus when the file clearly isn't one (unless check_syllabus=False)."""
    provider = provider or get_provider()

    def reject_if_needed(ex: Extraction) -> None:
        if check_syllabus and not ex.is_syllabus:
            raise legacy.NotASyllabus(ex.not_syllabus_reason or "This doesn't look like a course syllabus.")

    if cached and isinstance(cached.get("data"), dict):
        ex = parse(cached["data"])
        reject_if_needed(ex)
        return _finish(ex, str(cached.get("provider", "ai")), cached)

    if provider.available():
        pdf = pdf_path.read_bytes() if pdf_path is not None and pdf_path.suffix.lower() == ".pdf" else None
        prompt = f"Reference date (today): {reference_date.isoformat()}\nCourse as entered by the student: {course_hint}\n\nExtract this syllabus."
        if not check_syllabus:
            prompt += "\nThe student confirmed this document is their syllabus: set is_syllabus to true and extract everything you can."
        if pdf is None:
            prompt = f"<syllabus>\n{text}\n</syllabus>\n\n" + prompt
        try:
            data, name = provider.generate_json(SYSTEM_PROMPT, prompt, EXTRACTION_SCHEMA, pdf=pdf, pdf_text=text)
            ex = parse(data)
        except Exception as exc:  # fall back to rules rather than fail the upload
            log.warning("AI extraction failed (%s); using the rule-based parser", type(exc).__name__)
            if not text.strip():
                raise RuntimeError("AI extraction failed and the PDF has no selectable text, so it can't be read without AI.") from exc
            why = legacy.llm.QUOTA_MESSAGE if isinstance(exc, QuotaError) else "AI extraction failed."
            return _finish(_rules(text, reference_date, check_syllabus), "rules", None, [why, "The rule-based parser was used instead."])
        reject_if_needed(ex)
        return _finish(ex, name, {"version": FORMAT_VERSION, "provider": name, "data": data})

    if not text.strip():
        raise RuntimeError("This PDF has no selectable text (it may be scanned). Add a free GEMINI_API_KEY so the AI can read scanned PDFs.")
    return _finish(_rules(text, reference_date, check_syllabus), "rules", None)


def _rules(text: str, reference_date: date, check_syllabus: bool) -> Extraction:
    if check_syllabus:
        ok, reason = legacy.looks_like_syllabus(text)
        if not ok:
            raise legacy.NotASyllabus(reason)
    return from_rules(text, reference_date)

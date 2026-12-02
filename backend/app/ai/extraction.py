"""Syllabus -> structured, schema-validated JSON with a confidence on every field.

Flow: (cached answer for the same file) or (provider.generate_json with EXTRACTION_SCHEMA and the PDF)
-> validate with `schema.Extraction` -> run `checks.check`. Without an AI provider, or if every
provider fails, the rule-based parser runs and its output is wrapped in the same format with low
confidences, so everything it found lands in the review queue.

Nothing here logs syllabus text: only error types.
"""
from __future__ import annotations

import logging
import time as time_
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from pydantic import ValidationError

from ..services import extractor as legacy
from . import coverage
from .checks import Anomaly, check
from .reconcile import tokens
from .provider import LLMProvider, QuotaError, get_provider
from .schema import COURSE_FIELDS, EXTRACTION_SCHEMA, Extraction

log = logging.getLogger(__name__)
FORMAT_VERSION = 3  # 3: the answer went through the accuracy passes (_improve)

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

events: every dated, graded or important item: exams, midterms, finals, quizzes, homework (graded \
or not), problem sets, projects and milestones, labs, presentations, papers, and assigned readings \
with a date. Be exhaustive: most items live in the course schedule or calendar table, often a \
weekly grid flattened into text, where "17th 15 / Exam I Review, HW4 due" means HW4 is due on the \
17th of the month heading above it. Walk that table row by row and cell by cell, carrying the \
current month forward, and output one event per item (HW4; Q3 means Quiz 3). If the same item is \
listed on two days (e.g. a quiz in both the Friday and the Monday problem section), output it once \
on the first day and mention the other day in description. Items whose date is TBA or not given: \
output them with date "" so the student knows they exist.
date is YYYY-MM-DD (infer the year from the term or the reference date, lowering confidence). \
time is 24-hour HH:MM if a due time is stated, else "". weight as written ("20%") or "". \
type is one of exam, quiz, homework, project, reading, lab, presentation, other. \
description: what it covers. source_text: the short exact line or table cell it came from.
Also include school-calendar dates (holidays, breaks, no-class days, last day of classes) as type \
"other": they go on the student's calendar, not their to-do list. Skip office hours and the weekly \
class meetings themselves. Never invent items or dates.

summary: 2-3 sentences on the course and how it is graded."""

SECOND_PASS_SCHEMA = {
    "type": "object",
    "properties": {"events": EXTRACTION_SCHEMA["properties"]["events"]},
    "required": ["events"],
    "additionalProperties": False,
}

SECOND_PASS = """You are double-checking a syllabus extraction. The syllabus names the items listed \
below, but the first read missed them. Find each one in the syllabus, usually in the course schedule \
or calendar table (often a weekly grid flattened into text: carry the month heading forward and \
read the day number in front of each cell). Return one event per item that has a date, with the \
same fields and confidence rules as a normal extraction; source_text is the exact cell or line it \
came from. If an item appears on two days, use the first and mention the other in description. \
Skip any item you can't find or that has no date. Never invent dates. Use the year of the term."""


@dataclass
class Extracted:
    extraction: Extraction
    result: legacy.ExtractionResult  # flat form the rest of the pipeline uses
    anomalies: list[Anomaly]
    weights_total: float | None
    provider: str
    raw: dict | None = None  # what gets cached for the same file
    notes: list[str] = field(default_factory=list)
    quality: dict = field(default_factory=dict)  # anonymous accuracy numbers for the admin dashboard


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


def _finish(ex: Extraction, provider: str, raw: dict | None, notes: list[str] | None = None, quality: dict | None = None) -> Extracted:
    anomalies, total = check(ex)
    result = to_result(ex, provider)
    result.raw = raw
    notes = list(notes or [])
    undated = [e.title.value for e in ex.events if e.title.value and not _parses(e.date.value)]
    if undated:
        names = ", ".join(undated[:4]) + ("…" if len(undated) > 4 else "")
        notes.append(f"No date yet for {names}: add {'it' if len(undated) == 1 else 'them'} when announced.")
    if notes:
        result.summary = " ".join([result.summary] + notes).strip()
    q = dict(quality or {})
    q.update(
        events=len(result.events),
        undated=len(undated),
        anomalies=len(anomalies),
        avg_confidence=round(sum(e.confidence for e in result.events) / len(result.events), 3) if result.events else None,
    )
    return Extracted(ex, result, anomalies, total, provider, raw, notes, q)


def _parses(v: str) -> bool:
    try:
        date.fromisoformat((v or "")[:10])
        return True
    except ValueError:
        return False


def _title(e: dict) -> str:
    t = e.get("title")
    return str(t.get("value", "")) if isinstance(t, dict) else str(t or "")


def _date(e: dict) -> str:
    d = e.get("date")
    return (str(d.get("value", "")) if isinstance(d, dict) else str(d or ""))[:10]


def _key(title: str) -> frozenset[str]:
    return frozenset(tokens(title))


def _merge_repeats(events: list[dict]) -> tuple[list[dict], int]:
    """The same numbered item listed on two nearby days ("Q3" in the Friday and the Monday problem
    section) becomes one event on the first day, with the other day in its description."""
    out: list[dict] = []
    merged = 0
    for e in sorted(events, key=_date):
        title, d = _title(e), _date(e)
        twin = None
        if coverage.anchors(title) and _parses(d):
            for o in out:
                od = _date(o)
                if _key(_title(o)) == _key(title) and _parses(od) and 0 <= (date.fromisoformat(d) - date.fromisoformat(od)).days <= 4:
                    twin = o
                    break
        if twin is None:
            out.append(e)
            continue
        merged += 1
        d2 = date.fromisoformat(d)
        twin["description"] = f"{twin.get('description') or ''} Also listed on {d2:%a}, {d2:%b} {d2.day}.".strip()
    return out, merged


def _improve(data: dict, text: str, pdf: bytes | None, provider: LLMProvider | None, reference_date: date) -> tuple[dict, dict]:
    """Accuracy passes over a model answer, all in code plus at most one focused model call:
    a recall check against the numbered items the text names, a second pass for the missing ones,
    merging of repeated listings, and grounding of each item's quoted source line."""
    data = dict(data)
    events = [e for e in data.get("events") or [] if isinstance(e, dict)]
    first = coverage.check(text, [_title(e) for e in events])
    q: dict = {"anchors": len(first.anchors), "recall_first": round(first.recall, 3), "second_pass": False, "second_pass_added": 0}
    if text and first.missing and (len(first.missing) >= 2 or first.recall < 0.9) and provider is not None and provider.available():
        q["second_pass"] = True
        wanted = ", ".join(coverage.label(a) for a in first.missing)
        prompt = f"Reference date (today): {reference_date.isoformat()}\nItems to find: {wanted}"
        if pdf is None:
            prompt = f"<syllabus>\n{text}\n</syllabus>\n\n" + prompt
        try:
            more, _ = provider.generate_json(SECOND_PASS, prompt, SECOND_PASS_SCHEMA, pdf=pdf, pdf_text=text)
            have = {(_key(_title(e)), _date(e)) for e in events}
            for e in Extraction.model_validate({"events": (more or {}).get("events") or []}).events:
                k = (_key(e.title.value), e.date.value[:10])
                if e.title.value and k not in have:
                    events.append(e.model_dump())
                    have.add(k)
                    q["second_pass_added"] += 1
        except Exception as exc:  # the first answer still stands
            log.warning("Second extraction pass failed (%s)", type(exc).__name__)
    events, q["repeats_merged"] = _merge_repeats(events)
    ungrounded = 0
    for e in events:
        src = str(e.get("source_text") or "")
        if src and not coverage.grounded(src, text):
            ungrounded += 1
            for k in ("title", "date"):
                f = e.get(k)
                if isinstance(f, dict):
                    f["confidence"] = min(float(f.get("confidence") or 0.5), 0.6)  # lands in the review queue
            e["source_text"] = ""  # never show a "quote" that isn't in the syllabus
    final = coverage.check(text, [_title(e) for e in events])
    q.update(
        recall_final=round(final.recall, 3),
        missing_final=len(final.missing),
        ungrounded=ungrounded,
        grounded_rate=round(1 - ungrounded / len(events), 3) if events else None,
    )
    data["events"] = events
    return data, q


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
    started = time_.monotonic()

    def reject_if_needed(ex: Extraction) -> None:
        if check_syllabus and not ex.is_syllabus:
            raise legacy.NotASyllabus(ex.not_syllabus_reason or "This doesn't look like a course syllabus.")

    def pdf_bytes() -> bytes | None:
        if pdf_path is None or pdf_path.suffix.lower() != ".pdf" or not pdf_path.exists():
            return None
        return pdf_path.read_bytes()

    if cached and isinstance(cached.get("data"), dict):
        ex = parse(cached["data"])
        reject_if_needed(ex)
        name = str(cached.get("provider", "ai"))
        if int(cached.get("version") or 1) >= FORMAT_VERSION:
            return _finish(ex, name, cached, quality={"cached": True})
        # Cached before the accuracy passes existed: run them now (at most one focused model call).
        data, q = _improve(cached["data"], text, pdf_bytes(), provider, reference_date)
        q.update(cached=True, ms=int((time_.monotonic() - started) * 1000))
        return _finish(parse(data), name, {"version": FORMAT_VERSION, "provider": name, "data": data}, quality=q)

    if provider.available():
        pdf = pdf_bytes()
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
            return _finish(_rules(text, reference_date, check_syllabus), "rules", None,
                           [why, "The rule-based parser was used instead."], quality={"fallback": True})
        reject_if_needed(ex)
        data, q = _improve(data, text, pdf, provider, reference_date)
        q["ms"] = int((time_.monotonic() - started) * 1000)
        return _finish(parse(data), name, {"version": FORMAT_VERSION, "provider": name, "data": data}, quality=q)

    if not text.strip():
        raise RuntimeError("This PDF has no selectable text (it may be scanned). Add a free GEMINI_API_KEY so the AI can read scanned PDFs.")
    ex = _rules(text, reference_date, check_syllabus)
    cov = coverage.check(text, [e.title.value for e in ex.events])
    return _finish(ex, "rules", None, quality={"anchors": len(cov.anchors), "recall_first": round(cov.recall, 3), "recall_final": round(cov.recall, 3)})


def _rules(text: str, reference_date: date, check_syllabus: bool) -> Extraction:
    if check_syllabus:
        ok, reason = legacy.looks_like_syllabus(text)
        if not ok:
            raise legacy.NotASyllabus(reason)
    return from_rules(text, reference_date)

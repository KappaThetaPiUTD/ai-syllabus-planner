"""Upload a syllabus -> extract text -> AI extraction -> student review -> confirm."""
import hashlib
import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..config import get_settings
from ..database import SessionLocal, get_db
from ..models import Course, Event, Syllabus, User
from ..schemas import ConfirmIn, SyllabusDetail, SyllabusOut
from ..ai import review as review_queue
from ..ai.extraction import extract_syllabus
from ..ai.reconcile import tokens
from ..services import changes, metrics
from ..services.extractor import NotASyllabus, is_calendar_only, is_term_label, normalize_code, same_school_spelling
from ..services.pdf import BadFile, check_upload, extract_text
from .common import event_out, get_course, get_syllabus

router = APIRouter(prefix="/api/syllabi", tags=["syllabi"])
settings = get_settings()
log = logging.getLogger(__name__)
MAX_BYTES = settings.max_upload_mb * 1024 * 1024
MAX_PROCESSING = 2  # syllabi one student can have in the queue at once
COLORS = ["#2440C9", "#D93A2B", "#E0A100", "#1F8A5B", "#0E8A9A", "#7A3FD1", "#C2307A", "#18203A"]
PLACEHOLDER_CODE = "New course"


def _settle_course(db: Session, s: Syllabus, found: dict) -> Course:
    """For a course made by the upload itself: name it from the syllabus, or merge it into the
    student's existing course with the same code (so CS 3345 doesn't show up twice)."""
    course = s.course
    if not course.auto_created:
        return course
    code = normalize_code(found.get("code", "")) or found.get("code", "").strip() or normalize_code(s.filename)
    if code:
        twin = next(
            (c for c in course.user.courses if c.id != course.id and not c.auto_created and normalize_code(c.code) == normalize_code(code)),
            None,
        )
        if twin:
            placeholder = course
            s.course = twin
            db.flush()
            db.delete(placeholder)
            return twin
    course.code = (code or Path(s.filename).stem.replace("_", " "))[:50]
    course.auto_created = False
    return course


def syllabus_out(s: Syllabus) -> SyllabusOut:
    out = SyllabusOut.model_validate(s)
    out.text_length = len(s.text or "")
    out.event_count = len(s.events)
    return out


def _cached_extraction(db: Session, s: Syllabus) -> dict | None:
    """An earlier AI answer for the exact same file, so it isn't sent to the AI again."""
    if not s.file_hash:
        return None
    prev = db.scalar(
        select(Syllabus)
        .where(Syllabus.file_hash == s.file_hash, Syllabus.id != s.id, Syllabus.extraction != "")
        .order_by(Syllabus.uploaded_at.desc())
        .limit(1)
    )
    try:
        return json.loads(prev.extraction) if prev else None
    except ValueError:
        return None


def _source_indices(ex, flat_events) -> dict[int, int]:
    """Position of each flat (date-readable) event in the full extraction's event list."""
    out, j = {}, 0
    for i, e in enumerate(ex.events):
        try:
            date.fromisoformat(e.date.value[:10])
        except ValueError:
            continue
        if j < len(flat_events):
            out[j] = i
            j += 1
    return out


def _local_date(utc: datetime) -> date:
    """The student's calendar date for a UTC timestamp (the server runs in UTC)."""
    try:
        tz = ZoneInfo(settings.default_timezone)
    except Exception:
        tz = timezone.utc
    return utc.replace(tzinfo=timezone.utc).astimezone(tz).date()


def process_syllabus(syllabus_id: int, fresh: bool = False, check_syllabus: bool = True) -> None:
    """Background job: read the PDF and extract events (own DB session).

    fresh=True skips the cache (the student asked to run it again).
    check_syllabus=False skips the "is this a syllabus?" check (the student said "use it anyway").
    """
    db = SessionLocal()
    try:
        s = db.get(Syllabus, syllabus_id)
        if s is None:
            return
        s.status = "processing"
        db.commit()
        path = Path(s.stored_path)
        try:
            if not path.exists():
                raise RuntimeError("The uploaded file is no longer on the server (free hosting clears it on restart). Upload it again.")
            s.text = extract_text(path)
            db.commit()
            course = s.course
            cached = None if fresh else _cached_extraction(db, s)
            hint = "" if course.auto_created else f"{course.code} {course.name}".strip()
            extracted = extract_syllabus(s.text, path, _local_date(s.uploaded_at or datetime.utcnow()), hint, check_syllabus, cached)
            result = extracted.result
            if extracted.raw:
                s.extraction = json.dumps(extracted.raw)
        except NotASyllabus as exc:
            s.status, s.error, s.method = "rejected", str(exc), ""
            db.commit()
            return
        except Exception as exc:
            # Only the error type: messages and tracebacks can quote syllabus text (FERPA).
            log.error("Syllabus %s processing failed (%s)", s.id, type(exc).__name__)
            s.status, s.error = "failed", str(exc)
            db.commit()
            return

        made_here = s.course.auto_created  # the upload created this course, so its code comes from the syllabus
        placeholder_id = s.course.id
        course = _settle_course(db, s, result.course)
        # Replace any earlier unconfirmed events and open review items from this syllabus (re-processing).
        for old in list(s.events):
            if not old.confirmed:
                db.delete(old)
        for item in list(s.review_items):
            if item.status == "pending":
                db.delete(item)
        # School-calendar dates (holidays, last day of classes...) and anything already due before the
        # student uploaded this syllabus go on the calendar only, not in the deadlines (they would
        # show as overdue). The student can move an earlier item to the deadlines if it's still due.
        cutoff = _local_date(s.uploaded_at or datetime.utcnow())
        def listing(e) -> str:
            if is_calendar_only(e.title, e.source_text):
                return "calendar"
            return "earlier" if e.due_date < cutoff else "deadline"
        kinds = {id(e): listing(e) for e in result.events}
        past = sum(k == "earlier" for k in kinds.values())
        if past:
            note = (f"{past} item{'s' if past != 1 else ''} dated before you uploaded this syllabus "
                    f"{'are' if past != 1 else 'is'} on your calendar but not in your deadlines.")
            result.summary = f"{result.summary} {note}".strip()
        # map each kept event back to its index in the extraction (for per-field review items)
        index_of = {id(e): i for i, e in enumerate(result.events)}
        source_index = _source_indices(extracted.extraction, result.events)
        created: dict[int, Event] = {}
        # Items already in the planner from another syllabus upload or typed in by hand (same title
        # words and date) aren't added twice. Canvas copies are merged by reconciliation instead.
        have = {
            (frozenset(tokens(e.title)), e.due_date)
            for e in course.events
            if e.syllabus_id != s.id and e.confirmed and not changes.canvas_owned(e)
        }
        repeats = 0
        is_ai = result.method not in ("rules", "regex")
        for ev in result.events:
            kind = kinds[id(ev)]
            if (frozenset(tokens(ev.title)), ev.due_date) in have:
                repeats += 1
                continue
            row = Event(
                    course_id=course.id,
                    syllabus_id=s.id,
                    title=ev.title,
                    type=ev.type,
                    due_date=ev.due_date,
                    due_time=ev.due_time,
                    description=ev.description,
                    weight=ev.weight,
                    source_text=ev.source_text,
                    confidence=ev.confidence,
                    ai_confidence=ev.confidence if is_ai else None,
                    confirmed=False,
                    listing=kind,
                )
            db.add(row)
            if kind == "deadline":  # only deadlines get per-field review items
                created[source_index[index_of[id(ev)]]] = row
        db.flush()
        if repeats:
            result.summary = f"{result.summary} {repeats} item{'s were' if repeats != 1 else ' was'} already in your planner and {'weren' if repeats != 1 else 'wasn'}'t added again.".strip()
        metrics.record("extraction", result.method, db=db, **extracted.quality, repeats_skipped=repeats)
        # Fill blank course details from what the AI read in the syllabus (never overwrite the student's).
        applied: set[str] = set()
        if made_here and course.id == placeholder_id and extracted.result.course.get("code"):
            applied.add("code")
        for field in ("name", "instructor", "semester", "school", "instructor_email", "location", "meeting_times", "office_hours"):
            current = getattr(course, field)
            # A Canvas course can be "named" after its term ("F26"): that isn't a real name.
            blank = not current or (field == "name" and is_term_label(current))
            if blank and result.course.get(field):
                value = result.course[field][:255]
                if field == "school":  # same spelling as the student's other courses, so they group together
                    value = same_school_spelling([c.school for c in course.user.courses if c.id != course.id], value)
                setattr(course, field, value)
                applied.add(field)
        if not course.description and result.course.get("description"):
            course.description = result.course["description"][:2000]
            applied.add("description")
        if result.grading and not course.grading:
            course.grading = json.dumps(result.grading)
        g = extracted.extraction.grading
        if not course.policy and (g.late_policy.value or g.other_policies.value or g.letter_scale):
            course.policy = json.dumps({
                "late_policy": g.late_policy.value,
                "other_policies": g.other_policies.value,
                "letter_scale": [{"letter": c.letter, "min": c.min} for c in g.letter_scale],
            })
        for item in review_queue.build_items(
            extracted.extraction, s, course, applied, created, extracted.anomalies, settings.review_confidence_threshold
        ):
            db.add(item)
        s.method, s.summary, s.status, s.error = result.method, result.summary, "review", ""
        db.commit()
    finally:
        db.close()


@router.post("", response_model=SyllabusOut)
async def upload_syllabus(
    background: BackgroundTasks,
    course_id: int | None = Form(None),  # none = make the course from the syllabus
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = get_course(db, user, course_id) if course_id else None
    name = (file.filename or "syllabus.pdf")[:200]
    suffix = Path(name).suffix.lower()
    if suffix not in (".pdf", ".txt"):
        raise HTTPException(400, "Please upload a PDF (or .txt) file.")

    mine = select(func.count(Syllabus.id)).join(Course).where(Course.user_id == user.id)
    busy = db.scalar(mine.where(Syllabus.status.in_(["uploaded", "processing"])))
    if busy >= MAX_PROCESSING:
        raise HTTPException(429, "Two syllabi are already being read. Wait for them to finish, then upload the next one.")
    today = db.scalar(mine.where(Syllabus.uploaded_at >= datetime.utcnow() - timedelta(days=1)))
    if today >= settings.uploads_per_day:
        raise HTTPException(429, f"You've uploaded {settings.uploads_per_day} files in the last 24 hours, which is the limit. Try again tomorrow.")

    # Read in chunks so a huge upload is cut off early instead of filling memory.
    chunks, size = [], 0
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_BYTES:
            raise HTTPException(413, f"That file is over {settings.max_upload_mb} MB. A syllabus is usually under 2 MB.")
        chunks.append(chunk)
    data = b"".join(chunks)
    try:
        check_upload(data, suffix, settings.max_pdf_pages)
    except BadFile as exc:
        raise HTTPException(400, str(exc)) from exc

    if course is None:
        used = {c.color for c in user.courses}
        color = next((c for c in COLORS if c not in used), COLORS[len(user.courses) % len(COLORS)])
        course = Course(user_id=user.id, code=PLACEHOLDER_CODE, color=color, auto_created=True)
        db.add(course)
        db.flush()

    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    stored = settings.upload_dir / f"{uuid.uuid4().hex}{suffix}"
    stored.write_bytes(data)

    s = Syllabus(
        course_id=course.id, filename=name, stored_path=str(stored), status="uploaded",
        file_hash=hashlib.sha256(data).hexdigest(),
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    background.add_task(process_syllabus, s.id)
    return syllabus_out(s)


@router.get("", response_model=list[SyllabusOut])
def list_syllabi(
    course_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    q = select(Syllabus).join(Course).where(Course.user_id == user.id)
    if course_id is not None:
        q = q.where(Syllabus.course_id == course_id)
    return [syllabus_out(s) for s in db.scalars(q.order_by(Syllabus.uploaded_at.desc())).all()]


@router.get("/{syllabus_id}", response_model=SyllabusDetail)
def read_syllabus(syllabus_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_syllabus(db, user, syllabus_id)
    out = SyllabusDetail(**syllabus_out(s).model_dump(), text=s.text)
    out.events = [event_out(e) for e in sorted(s.events, key=lambda e: e.due_date)]
    return out


@router.post("/{syllabus_id}/reprocess", response_model=SyllabusOut)
def reprocess(
    syllabus_id: int,
    background: BackgroundTasks,
    force: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Run extraction again. force=true means "it IS a syllabus, read it anyway"."""
    s = get_syllabus(db, user, syllabus_id)
    if s.status in ("uploaded", "processing"):
        raise HTTPException(409, "This syllabus is already being read.")
    if not Path(s.stored_path).exists():
        raise HTTPException(410, "The original file is gone from the server (free hosting clears files on restart). Upload it again.")
    s.status, s.error = "uploaded", ""
    db.commit()
    # Always ask the AI fresh here; with force it's told the student confirmed this is a syllabus.
    background.add_task(process_syllabus, s.id, True, not force)
    return syllabus_out(s)


@router.post("/{syllabus_id}/confirm", response_model=SyllabusOut)
def confirm(
    syllabus_id: int, body: ConfirmIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    s = get_syllabus(db, user, syllabus_id)
    kept = set()
    for e in s.events:
        # Calendar-only dates aren't in the deadlines table, so they're kept as they are.
        if body.event_ids is None or e.id in body.event_ids or e.listing != "deadline":
            e.confirmed = True
            kept.add(e.id)
    # The student looked over the deadlines table, so its flagged fields count as checked.
    # Course details, weights and anomalies stay in the queue until handled.
    for item in s.review_items:
        if item.kind == "event" and item.status == "pending":
            item.status = "confirmed" if item.event_id in kept else "removed"
    s.status = "confirmed"
    db.commit()
    changes.run_reconcile(db, user)  # fold in Canvas copies of these deadlines
    db.refresh(s)
    return syllabus_out(s)


@router.delete("/{syllabus_id}")
def delete_syllabus(
    syllabus_id: int, delete_events: bool = True, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    s = get_syllabus(db, user, syllabus_id)
    for e in list(s.events):
        if delete_events:
            db.delete(e)
        else:
            e.syllabus_id = None
    Path(s.stored_path).unlink(missing_ok=True)
    db.delete(s)
    db.commit()
    return {"ok": True}

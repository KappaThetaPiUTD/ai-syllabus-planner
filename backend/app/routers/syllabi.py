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
from ..services.extractor import NotASyllabus, extract_events, is_calendar_only, normalize_code, result_from_ai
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
            if cached and isinstance(cached.get("data"), dict):
                result = result_from_ai(cached["data"], str(cached.get("provider", "ai")))
                if check_syllabus and not result.is_syllabus:
                    raise NotASyllabus(result.not_syllabus_reason or "This doesn't look like a course syllabus.")
            else:
                result = extract_events(
                    s.text, path, date.today(), f"{course.code} {course.name}".strip(), check_syllabus=check_syllabus
                )
            if result.raw:
                s.extraction = json.dumps(result.raw)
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

        course = _settle_course(db, s, result.course)
        # Replace any earlier unconfirmed events from this syllabus (re-processing).
        for old in list(s.events):
            if not old.confirmed:
                db.delete(old)
        # Leave out school-calendar dates (holidays, last day of classes...) and anything that was
        # already due before the student uploaded this syllabus.
        cutoff = _local_date(s.uploaded_at or datetime.utcnow())
        calendar = [e for e in result.events if is_calendar_only(e.title, e.source_text)]
        work = [e for e in result.events if e not in calendar]
        past = [e for e in work if e.due_date < cutoff]
        keep = [e for e in work if e.due_date >= cutoff]
        if past:
            n = len(past)
            note = f"Left out {n} item{'s' if n != 1 else ''} dated before you uploaded this syllabus."
            result.summary = f"{result.summary} {note}".strip()
        for ev in keep:
            db.add(
                Event(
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
                    confirmed=False,
                )
            )
        # Fill blank course details from what the AI read in the syllabus (never overwrite the student's).
        for field in ("name", "instructor", "semester", "school", "instructor_email", "location", "meeting_times", "office_hours"):
            if not getattr(course, field) and result.course.get(field):
                setattr(course, field, result.course[field][:255])
        if not course.description and result.course.get("description"):
            course.description = result.course["description"][:2000]
        if result.grading and not course.grading:
            course.grading = json.dumps(result.grading)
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
    for e in s.events:
        if body.event_ids is None or e.id in body.event_ids:
            e.confirmed = True
    s.status = "confirmed"
    db.commit()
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

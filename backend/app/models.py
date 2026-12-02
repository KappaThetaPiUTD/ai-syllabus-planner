"""Database tables. Mirrors section 10 of the planning document."""
from datetime import date, datetime, time

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .security import EncryptedFloat, EncryptedText


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Google Calendar OAuth tokens (encrypted at rest)
    google_access_token: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    google_refresh_token: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    google_token_expiry: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    google_email: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Private token in the subscribe-able calendar feed URL (Apple Calendar, Outlook, ...).
    # Stored encrypted (to show the link again) plus a keyed hash (to look the feed up).
    calendar_token_enc: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    calendar_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    calendar_token: Mapped[str | None] = mapped_column(String(64), nullable=True)  # legacy plain column, emptied on startup
    # The student's own Canvas calendar feed (its URL contains a private token: encrypted)
    canvas_feed_url: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    # Off by default: grades are only sent to the AI provider if the student opts in.
    share_grades_with_ai: Mapped[bool] = mapped_column(Boolean, default=False)

    courses: Mapped[list["Course"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    time_logs: Mapped[list["TimeLog"]] = relationship(cascade="all, delete-orphan")
    time_multipliers: Mapped[list["TimeMultiplier"]] = relationship(cascade="all, delete-orphan")
    proposed_changes: Mapped[list["ProposedChange"]] = relationship(cascade="all, delete-orphan")
    availability: Mapped[list["Availability"]] = relationship(cascade="all, delete-orphan", order_by=lambda: [Availability.weekday, Availability.start_minute])


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    code: Mapped[str] = mapped_column(String(50))  # e.g. "CS 3345"
    name: Mapped[str] = mapped_column(String(255), default="")
    instructor: Mapped[str] = mapped_column(String(255), default="")
    semester: Mapped[str] = mapped_column(String(100), default="")
    school: Mapped[str] = mapped_column(String(255), default="")  # students can mix colleges
    instructor_email: Mapped[str] = mapped_column(String(255), default="")
    location: Mapped[str] = mapped_column(String(255), default="")  # building / room
    meeting_times: Mapped[str] = mapped_column(String(255), default="")  # e.g. "Tue/Thu 10:00-11:15"
    office_hours: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    grading: Mapped[str] = mapped_column(Text, default="")  # JSON list of {"category", "weight", "drop_lowest"}
    policy: Mapped[str] = mapped_column(Text, default="")  # JSON: late_policy, other_policies, letter_scale
    color: Mapped[str] = mapped_column(String(20), default="#6366f1")
    # Made by uploading a syllabus with no course picked: details get filled in from the syllabus.
    auto_created: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped[User] = relationship(back_populates="courses")
    syllabi: Mapped[list["Syllabus"]] = relationship(back_populates="course", cascade="all, delete-orphan")
    events: Mapped[list["Event"]] = relationship(back_populates="course", cascade="all, delete-orphan")
    grading_categories: Mapped[list["GradingCategory"]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="GradingCategory.position"
    )
    grade_entries: Mapped[list["GradeEntry"]] = relationship(back_populates="course", cascade="all, delete-orphan")
    review_items: Mapped[list["ReviewItem"]] = relationship(cascade="all, delete-orphan", overlaps="course")
    topics: Mapped[list["Topic"]] = relationship(back_populates="course", cascade="all, delete-orphan")
    study_items: Mapped[list["StudyItem"]] = relationship(cascade="all, delete-orphan", overlaps="course")


class Syllabus(Base):
    __tablename__ = "syllabi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(Text, default="")
    # uploaded -> processing -> review -> confirmed | failed | rejected (not a syllabus)
    status: Mapped[str] = mapped_column(String(20), default="uploaded")
    method: Mapped[str] = mapped_column(String(20), default="")  # "ai" or "rules"
    summary: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # sha256 of the file + the AI's raw answer, so the same PDF is never sent to the AI twice
    file_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    extraction: Mapped[str] = mapped_column(Text, default="")

    course: Mapped[Course] = relationship(back_populates="syllabi")
    events: Mapped[list["Event"]] = relationship(back_populates="syllabus")
    review_items: Mapped[list["ReviewItem"]] = relationship(cascade="all, delete-orphan")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    syllabus_id: Mapped[int | None] = mapped_column(ForeignKey("syllabi.id"), nullable=True)

    title: Mapped[str] = mapped_column(String(255))
    type: Mapped[str] = mapped_column(String(30), default="other")  # exam, quiz, homework, project, reading, other
    due_date: Mapped[date] = mapped_column(Date, index=True)
    due_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    weight: Mapped[str] = mapped_column(String(50), default="")  # e.g. "20%"
    est_hours: Mapped[float | None] = mapped_column(Float, nullable=True)  # the student's own estimate
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    # Where it shows up. "deadline": the deadlines list, dashboard and study plan (and the calendar).
    # "calendar": calendar only, e.g. a holiday or the last day of classes. "earlier": calendar only,
    # because it was due before the student added it; they can move it to the deadlines if it is
    # still not turned in (it then shows as overdue).
    listing: Mapped[str] = mapped_column(String(12), default="deadline")

    source_text: Mapped[str] = mapped_column(Text, default="")  # where it came from in the syllabus
    confidence: Mapped[float] = mapped_column(Float, default=1.0)  # 0..1 from the AI
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # reviewed by student
    # For measuring extraction accuracy (admin dashboard, anonymous aggregates only): the AI's own
    # confidence when it read this item, and whether the student later changed what it read.
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    corrected: Mapped[bool] = mapped_column(Boolean, default=False)

    google_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_uid: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)  # Canvas UID
    # The date Canvas last reported for this deadline. For deadlines that came from a syllabus, a
    # Canvas sync never changes the date silently: a different date here becomes a proposed change.
    canvas_due: Mapped[date | None] = mapped_column(Date, nullable=True)
    canvas_due_ack: Mapped[date | None] = mapped_column(Date, nullable=True)  # a Canvas date the student already decided about
    auto_checked: Mapped[bool] = mapped_column(Boolean, default=False)  # exam auto-marked done once
    study_sheet: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course: Mapped[Course] = relationship(back_populates="events")
    syllabus: Mapped[Syllabus | None] = relationship(back_populates="events")


class GradingCategory(Base):
    """A grading category of a course ("Exams 40%, drop lowest 1"). Seeded from the syllabus."""

    __tablename__ = "grading_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)  # % of final grade; None = not stated
    drop_lowest: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)
    bonus: Mapped[bool] = mapped_column(Boolean, default=False)  # extra credit, on top of 100%

    course: Mapped[Course] = relationship(back_populates="grading_categories")
    entries: Mapped[list["GradeEntry"]] = relationship(back_populates="category")


class GradeEntry(Base):
    """One graded (or not yet graded) item. Storage is independent of how it was entered:
    `source` says where it came from ("manual" today, e.g. "canvas" later) and `external_id`
    lets a sync update the same row instead of duplicating it. The score is encrypted at rest."""

    __tablename__ = "grade_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("grading_categories.id", ondelete="SET NULL"), nullable=True, index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    score: Mapped[float | None] = mapped_column(EncryptedFloat, nullable=True)  # points earned; None = not graded yet
    max_score: Mapped[float] = mapped_column(Float, default=100.0)
    excused: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course: Mapped[Course] = relationship(back_populates="grade_entries")
    category: Mapped[GradingCategory | None] = relationship(back_populates="entries")


class ReviewItem(Base):
    """Something extracted from a syllabus that the student should check: a low-confidence field
    (course detail, category weight, deadline date...) or an anomaly (weights don't add to 100%)."""

    __tablename__ = "review_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    syllabus_id: Mapped[int] = mapped_column(ForeignKey("syllabi.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # course | category | policy | event | anomaly
    field: Mapped[str] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(255), default="")
    value: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | confirmed | edited | removed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    course: Mapped[Course] = relationship()


class TimeLog(Base):
    """'How long did it take?' One answer per finished deadline, compared with the uncalibrated
    estimate at the time (so the learned multiplier never feeds back into its own data)."""

    __tablename__ = "time_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True)
    task_type: Mapped[str] = mapped_column(String(30))
    estimated_hours: Mapped[float] = mapped_column(Float)
    actual_hours: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TimeMultiplier(Base):
    """The student's learned pace per task type (quant.calibrate), refreshed after each TimeLog."""

    __tablename__ = "time_multipliers"
    __table_args__ = (UniqueConstraint("user_id", "task_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    task_type: Mapped[str] = mapped_column(String(30))
    multiplier: Mapped[float] = mapped_column(Float, default=1.0)
    low: Mapped[float] = mapped_column(Float, default=1.0)
    high: Mapped[float] = mapped_column(Float, default=1.0)
    samples: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Availability(Base):
    """A weekly free block for studying (weekday 0 = Monday; minutes after local midnight)."""

    __tablename__ = "availability"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    weekday: Mapped[int] = mapped_column(Integer)
    start_minute: Mapped[int] = mapped_column(Integer)
    end_minute: Mapped[int] = mapped_column(Integer)


class Topic(Base):
    """Something to remember for an exam, with its forgetting-curve state (quant.memory)."""

    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    stability: Mapped[float | None] = mapped_column(Float, nullable=True)  # days; None = not studied yet
    last_reviewed: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviews: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    course: Mapped[Course] = relationship(back_populates="topics")
    event: Mapped[Event | None] = relationship()


class ProposedChange(Base):
    """A change the student confirms or ignores: from Canvas vs syllabus reconciliation, or found in
    an announcement/email they pasted. Nothing is applied until they pick an option."""

    __tablename__ = "proposed_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), nullable=True, index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True)
    other_event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String(20))  # canvas | message
    kind: Mapped[str] = mapped_column(String(20))  # duplicate | date | time | weight | cancelled | new_item | location
    old_value: Mapped[str] = mapped_column(String(255), default="")
    new_value: Mapped[str] = mapped_column(String(255), default="")
    payload: Mapped[str] = mapped_column(Text, default="")  # JSON: details for new items etc.
    message: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)  # short quote from the message
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    fingerprint: Mapped[str] = mapped_column(String(255), index=True)  # never propose the same thing twice
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | ignored | stale
    resolution: Mapped[str] = mapped_column(String(30), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StudyItem(Base):
    """A flashcard or practice question made from the student's notes for an exam, with its own
    forgetting-curve state (quant.memory)."""

    __tablename__ = "study_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10))  # card | question
    prompt: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    choices: Mapped[str] = mapped_column(Text, default="")  # JSON list for multiple choice
    explanation: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(Text, default="")  # the line of the notes it came from
    stability: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_reviewed: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviews: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    course: Mapped[Course] = relationship()
    topic: Mapped[Topic | None] = relationship()


class Metric(Base):
    """One anonymous measurement for the admin dashboard: no user id, no course, no text, only a
    kind, the model or method involved, a day and numbers. See services/metrics.py."""

    __tablename__ = "metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # extraction | ai_call | agent | ...
    source: Mapped[str] = mapped_column(String(60), default="")  # model or method, e.g. gemini-3.5-flash
    day: Mapped[date] = mapped_column(Date, index=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[str] = mapped_column(Text, default="{}")  # JSON of numbers and short labels only

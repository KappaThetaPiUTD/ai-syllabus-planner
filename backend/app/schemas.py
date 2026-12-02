from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EventType = Literal["exam", "quiz", "homework", "project", "reading", "lab", "presentation", "other"]
Listing = Literal["deadline", "calendar", "earlier"]


class SignupIn(BaseModel):
    email: str
    password: str = Field(min_length=6)
    name: str = ""


class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    name: str
    google_connected: bool = False
    google_email: str | None = None
    share_grades_with_ai: bool = False
    is_admin: bool = False


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CourseIn(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = ""
    instructor: str = ""
    semester: str = ""
    school: str = ""
    instructor_email: str = ""
    location: str = ""
    meeting_times: str = ""
    office_hours: str = ""
    description: str = ""
    color: str = "#2440C9"


class GradeItem(BaseModel):
    category: str
    weight: str


class CourseOut(CourseIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    event_count: int = 0
    syllabus_count: int = 0
    grading: list[GradeItem] = []
    auto_created: bool = False  # still being filled in from its syllabus


class EventIn(BaseModel):
    course_id: int
    title: str
    type: EventType = "other"
    due_date: date
    due_time: time | None = None
    description: str = ""
    weight: str = ""
    est_hours: float | None = Field(None, gt=0, le=200)
    completed: bool = False
    confirmed: bool = True


class EventUpdate(BaseModel):
    title: str | None = None
    type: EventType | None = None
    due_date: date | None = None
    due_time: time | None = None
    description: str | None = None
    weight: str | None = None
    est_hours: float | None = Field(None, gt=0, le=200)
    completed: bool | None = None
    confirmed: bool | None = None
    course_id: int | None = None
    listing: Listing | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    course_id: int
    syllabus_id: int | None
    title: str
    type: str
    due_date: date
    due_time: time | None
    description: str
    weight: str
    est_hours: float | None = None
    completed: bool
    listing: str = "deadline"
    source_text: str
    confidence: float
    confirmed: bool
    google_event_id: str | None
    external_uid: str | None = None
    has_study_sheet: bool = False
    course_code: str = ""
    course_color: str = ""


class SyllabusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    course_id: int
    filename: str
    status: str
    method: str
    summary: str
    error: str
    uploaded_at: datetime
    text_length: int = 0
    event_count: int = 0


class SyllabusDetail(SyllabusOut):
    text: str = ""
    events: list[EventOut] = []


class ConfirmIn(BaseModel):
    event_ids: list[int] | None = None  # None = confirm all


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=4000)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class PreferencesIn(BaseModel):
    share_grades_with_ai: bool | None = None


class GradingCategoryIn(BaseModel):
    id: int | None = None  # existing category to update; None = new
    name: str = Field(min_length=1, max_length=120)
    weight: float | None = Field(None, ge=0, le=100)
    drop_lowest: int = Field(0, ge=0, le=50)
    bonus: bool = False


class GradeEntryIn(BaseModel):
    category_id: int | None = None
    event_id: int | None = None
    title: str = Field(min_length=1, max_length=255)
    score: float | None = Field(None, ge=0, le=10_000)  # None = not graded yet
    max_score: float = Field(100.0, ge=0, le=10_000)  # 0 = bonus points
    excused: bool = False


class GradeEntryUpdate(BaseModel):
    category_id: int | None = None
    title: str | None = Field(None, min_length=1, max_length=255)
    score: float | None = Field(None, ge=0, le=10_000)
    max_score: float | None = Field(None, ge=0, le=10_000)
    excused: bool | None = None


class ForgotIn(BaseModel):
    email: str


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=6)


class CanvasIn(BaseModel):
    feed_url: str


class AskOut(BaseModel):
    answer: str
    method: str  # the AI provider, "local" (computed on our server) or "rules"
    events: list[EventOut] = []
    tools: list[str] = []
    verified: bool = True  # every date and % in the answer was checked against the student's data


class SyncIn(BaseModel):
    event_ids: list[int] | None = None  # None = all confirmed, unsynced events


class SyncOut(BaseModel):
    created: int
    updated: int
    failed: int
    errors: list[str] = []

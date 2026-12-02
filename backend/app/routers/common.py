import json

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Course, Event, Syllabus, User
from ..schemas import CourseIn, CourseOut, EventOut, GradeItem, UserOut
from ..services import metrics


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        google_connected=bool(user.google_access_token),
        google_email=user.google_email,
        share_grades_with_ai=bool(user.share_grades_with_ai),
        is_admin=metrics.is_admin(user),
    )


def event_out(e: Event) -> EventOut:
    out = EventOut.model_validate(e)
    out.course_code = e.course.code
    out.course_color = e.course.color
    out.has_study_sheet = bool(e.study_sheet)
    return out


def parse_grading(raw: str) -> list[GradeItem]:
    try:
        items = json.loads(raw or "[]")
        return [GradeItem(category=str(i["category"])[:100], weight=str(i["weight"])[:20]) for i in items if i.get("category")]
    except (ValueError, TypeError, KeyError, AttributeError):
        return []


def course_out(c: Course) -> CourseOut:
    fields = {f: getattr(c, f) or "" for f in CourseIn.model_fields}
    return CourseOut(
        **fields,
        id=c.id,
        event_count=len(c.events),
        syllabus_count=len(c.syllabi),
        grading=parse_grading(c.grading),
        auto_created=bool(c.auto_created),
    )


def get_course(db: Session, user: User, course_id: int) -> Course:
    course = db.get(Course, course_id)
    if course is None or course.user_id != user.id:
        raise HTTPException(404, "Course not found")
    return course


def get_event(db: Session, user: User, event_id: int) -> Event:
    ev = db.get(Event, event_id)
    if ev is None or ev.course.user_id != user.id:
        raise HTTPException(404, "Event not found")
    return ev


def get_syllabus(db: Session, user: User, syllabus_id: int) -> Syllabus:
    s = db.get(Syllabus, syllabus_id)
    if s is None or s.course.user_id != user.id:
        raise HTTPException(404, "Syllabus not found")
    return s

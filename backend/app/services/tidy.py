"""Startup data tidy-ups for rows written before a fix existed. Cheap and idempotent."""
from __future__ import annotations

import json
import logging

from ..database import SessionLocal
from ..models import Course, User
from .extractor import is_term_label, school_key

log = logging.getLogger(__name__)


def _cached_name(course: Course) -> str:
    """The course name the AI read from one of this course's syllabi (cached extraction)."""
    for s in course.syllabi:
        try:
            raw = (json.loads(s.extraction or "{}").get("data") or {}).get("course") or {}
        except ValueError:
            continue
        name = raw.get("name")
        name = name.get("value") if isinstance(name, dict) else name
        if isinstance(name, str) and name.strip() and not is_term_label(name):
            return name.strip()[:255]
    return ""


def tidy_courses() -> None:
    """1. Courses Canvas named after their term ("F26") get their real name from the syllabus (or none).
    2. One spelling per school per student ("The University of Texas at Dallas" vs "University of
       Texas at Dallas"), so the Courses page shows one group."""
    db = SessionLocal()
    try:
        for user in db.query(User).all():
            spelling: dict[str, str] = {}
            for c in sorted(user.courses, key=lambda c: c.id):
                if c.name and is_term_label(c.name):
                    c.name = _cached_name(c)
                if c.school.strip():
                    c.school = spelling.setdefault(school_key(c.school), c.school.strip())
        db.commit()
    except Exception as exc:  # never block startup; only the error type is logged
        db.rollback()
        log.error("Course tidy-up failed (%s)", type(exc).__name__)
    finally:
        db.close()

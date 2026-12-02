"""Calendar feed (Apple Calendar, Outlook, any app that can subscribe to a URL) and Canvas import."""
from __future__ import annotations

import ipaddress
import re
import secrets
import socket
from datetime import date, timedelta
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models import Course, Event, User
from ..schemas import CanvasIn
from ..security import lookup_hash
from ..services import changes, ics
from ..services.extractor import KEYWORDS, canvas_course_name, is_calendar_only, normalize_code
from ..services.insights import local_today

router = APIRouter(prefix="/api/calendars", tags=["calendars"])
settings = get_settings()
COLORS = ["#2440C9", "#D93A2B", "#E0A100", "#1F8A5B", "#0E8A9A", "#7A3FD1", "#C2307A", "#18203A"]


def _base_url(request: Request) -> str:
    if settings.public_api_url:
        return settings.public_api_url.rstrip("/")
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{proto}://{host}"


def _new_token(user: User) -> None:
    token = secrets.token_urlsafe(24)
    user.calendar_token_enc = token
    user.calendar_token_hash = lookup_hash(token)


def _feed_urls(request: Request, user: User) -> dict:
    if not user.calendar_token_enc:
        return {"feed_url": None, "webcal_url": None}
    url = f"{_base_url(request)}/api/calendars/feed/{user.calendar_token_enc}.ics"
    return {"feed_url": url, "webcal_url": re.sub(r"^https?://", "webcal://", url)}


@router.get("")
def status(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.calendar_token_enc:  # create the private link on first visit
        _new_token(user)
        db.commit()
    return {**_feed_urls(request, user), "canvas_connected": bool(user.canvas_feed_url)}


@router.post("/feed/reset")
def reset_feed(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """New private link; anyone subscribed to the old one stops getting updates."""
    _new_token(user)
    db.commit()
    return _feed_urls(request, user)


@router.get("/feed/{token}.ics", include_in_schema=False)
def feed(token: str, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.calendar_token_hash == lookup_hash(token))) if len(token) > 20 else None
    if user is None:
        raise HTTPException(404, "Calendar not found")
    events = db.scalars(
        select(Event).join(Course).where(Course.user_id == user.id, Event.confirmed == True)  # noqa: E712
        .order_by(Event.due_date)
    ).all()
    body = ics.build_feed(list(events), settings.default_timezone)
    return Response(body, media_type="text/calendar; charset=utf-8", headers={"Cache-Control": "private, max-age=900"})


# ---------------------------------------------------------------- Canvas

def _check_canvas_url(url: str) -> str:
    """Only fetch real, public Canvas calendar feeds (no internal addresses)."""
    url = url.strip().replace("webcal://", "https://", 1)
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        raise HTTPException(400, "Paste the full Canvas calendar feed link (it starts with https://).")
    if "/feeds/calendars/" not in p.path or not p.path.endswith(".ics"):
        raise HTTPException(400, "That isn't a Canvas calendar feed link. In Canvas open Calendar, then click Calendar Feed and copy that link.")
    try:
        infos = socket.getaddrinfo(p.hostname, 443)
    except OSError as exc:
        raise HTTPException(400, f"Couldn't find {p.hostname}. Check the link.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise HTTPException(400, "That link points to a private address.")
    return url


def _fetch(url: str) -> str:
    try:
        with httpx.stream("GET", url, timeout=20, follow_redirects=False) as r:
            if r.status_code != 200:
                raise HTTPException(400, f"Canvas answered {r.status_code}. Copy the feed link again from Canvas.")
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf += chunk
                if len(buf) > 5 * 1024 * 1024:
                    raise HTTPException(400, "That calendar feed is too large.")
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Couldn't reach Canvas. Try again in a minute.") from exc
    text = buf.decode("utf-8", errors="ignore")
    if "BEGIN:VCALENDAR" not in text:
        raise HTTPException(400, "That link didn't return a calendar.")
    return text


_norm_code = normalize_code


def _guess_type(title: str) -> str:
    return next((t for t, pat in KEYWORDS if re.search(pat, title, re.I)), "homework")


def _import(user: User, db: Session, text: str) -> dict:
    items = ics.parse_feed(text, settings.default_timezone)
    courses = list(user.courses)
    by_code = {_norm_code(c.code): c for c in courses if _norm_code(c.code)}
    existing = {
        e.external_uid: e
        for e in db.scalars(select(Event).join(Course).where(Course.user_id == user.id, Event.external_uid.is_not(None))).all()
    }
    since = local_today()  # work due before this goes on the calendar only (see Event.listing)
    created = updated = new_courses = skipped = 0
    for it in items:
        # Canvas feeds hold assignments plus calendar events (class meetings). Keep assignments, and
        # calendar events only when they look like an exam/quiz/deadline or a school-calendar date.
        etype = _guess_type(it.summary)
        is_assignment = "assignment" in it.uid
        title_only = re.sub(r"\s*\[[^\]]+\]\s*$", "", it.summary)
        school_date = is_calendar_only(title_only)
        if not school_date and not is_assignment and etype not in ("exam", "quiz", "project", "presentation"):
            skipped += 1
            continue
        listing = "calendar" if school_date else "earlier" if it.day < since else "deadline"
        m = re.search(r"\[([^\]]+)\]\s*$", it.summary)
        label = m.group(1) if m else ""
        title = (it.summary[: m.start()] if m else it.summary).strip() or "Canvas item"
        code = _norm_code(label) or _norm_code(title)
        course = by_code.get(code) if code else None
        if course is None:
            cname = canvas_course_name(label)  # "MATH 2418.001 - F26" has no name, only a term
            course = Course(
                user_id=user.id, code=code or (label[:50] or "Canvas"), name=cname[:255],
                color=COLORS[(len(courses) + new_courses) % len(COLORS)],
            )
            db.add(course)
            db.flush()
            by_code[code or course.code] = course
            new_courses += 1
        uid = f"canvas:{it.uid}"[:255]
        at = None if it.at is None or (it.at.hour == 23 and it.at.minute == 59) else it.at
        desc = re.sub(r"\s+", " ", it.description).strip()[:2000]
        ev = existing.get(uid)
        if ev is not None and not changes.canvas_owned(ev):
            # A syllabus deadline linked to this Canvas item: never change it silently. A new
            # Canvas date is recorded and becomes a proposed change (services/changes.py).
            ev.canvas_due = it.day
            updated += 1
            continue
        if ev is None:
            db.add(Event(
                course_id=course.id, title=title[:255], type=etype, due_date=it.day, due_time=at,
                description=desc, confirmed=True, confidence=1.0, source_text=changes.CANVAS_SOURCE_TEXT, external_uid=uid,
                canvas_due=it.day, listing=listing,
            ))
            created += 1
        else:
            if ev.due_date < since <= it.day and ev.listing == "earlier":
                ev.listing = "deadline"  # Canvas moved it to a future date: it's a live deadline again
            ev.title, ev.due_date, ev.due_time, ev.canvas_due = title[:255], it.day, at, it.day
            updated += 1
    db.commit()
    db.refresh(user)
    rec = changes.run_reconcile(db, user)  # pair Canvas items with syllabus ones; mismatches become proposals
    return {"created": created, "updated": updated, "courses_created": new_courses, "skipped": skipped,
            "merged": rec["merged"], "to_check": rec["to_check"]}


@router.post("/canvas")
def connect_canvas(body: CanvasIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    url = _check_canvas_url(body.feed_url)
    result = _import(user, db, _fetch(url))
    user.canvas_feed_url = url
    db.commit()
    return result


@router.post("/canvas/sync")
def sync_canvas(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.canvas_feed_url:
        raise HTTPException(400, "Connect Canvas first.")
    return _import(user, db, _fetch(_check_canvas_url(user.canvas_feed_url)))


@router.delete("/canvas")
def disconnect_canvas(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Forget the Canvas link. Imported deadlines stay."""
    user.canvas_feed_url = None
    db.commit()
    return {"ok": True}

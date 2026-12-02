"""iCalendar (.ics): build the subscribe feed for Apple Calendar & co, and read Canvas feeds."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from ..models import Event


# ---------------------------------------------------------------- writing

def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545: lines longer than 75 octets continue on the next line after a space."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > 74:
            out.append(cur.decode())
            cur = b" "
        cur += b
    out.append(cur.decode())
    return "\r\n".join(out)


def build_feed(events: list[Event], tz_name: str, cal_name: str = "Syllabus Planner") -> str:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # no tz database: fall back to UTC rather than break the feed
        tz = timezone.utc
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AI Syllabus Planner//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_esc(cal_name)}",
        f"X-WR-TIMEZONE:{tz_name}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        "X-PUBLISHED-TTL:PT6H",
    ]
    for ev in events:
        c = ev.course
        desc = [f"{c.code} {c.name}".strip(), f"Type: {ev.type}"]
        if ev.weight:
            desc.append(f"Weight: {ev.weight}")
        if ev.description:
            desc += ["", ev.description]
        lines += ["BEGIN:VEVENT", f"UID:event-{ev.id}@syllabus-planner", f"DTSTAMP:{stamp}"]
        if ev.due_time:
            start = datetime.combine(ev.due_date, ev.due_time, tzinfo=tz).astimezone(timezone.utc)
            lines.append(f"DTSTART:{start:%Y%m%dT%H%M%SZ}")
            lines.append(f"DTEND:{start + timedelta(hours=1):%Y%m%dT%H%M%SZ}")
        else:
            lines.append(f"DTSTART;VALUE=DATE:{ev.due_date:%Y%m%d}")
            lines.append(f"DTEND;VALUE=DATE:{ev.due_date + timedelta(days=1):%Y%m%d}")
        lines.append(f"SUMMARY:{_esc(f'[{c.code}] {ev.title}')}")
        lines.append(f"DESCRIPTION:{_esc(chr(10).join(desc))}")
        lines.append(f"CATEGORIES:{_esc(ev.type)}")
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_esc(ev.title)}",
            "TRIGGER:-P1D",
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


# ---------------------------------------------------------------- reading (Canvas)

@dataclass
class FeedItem:
    uid: str
    summary: str
    description: str
    day: date
    at: time | None


def _unescape(s: str) -> str:
    return s.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _parse_dt(value: str, params: dict[str, str], tz: ZoneInfo | timezone) -> tuple[date, time | None]:
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d").date(), None
    dt = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        dt = dt.replace(tzinfo=timezone.utc).astimezone(tz)
    elif params.get("TZID"):
        try:
            dt = dt.replace(tzinfo=ZoneInfo(params["TZID"])).astimezone(tz)
        except Exception:
            pass
    # Canvas uses 23:59:59 for "due at end of day"
    return dt.date(), dt.time().replace(second=0, microsecond=0)


def parse_feed(text: str, tz_name: str) -> list[FeedItem]:
    try:
        tz: ZoneInfo | timezone = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    raw = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in raw.split("\n"):  # unfold continuation lines
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    items: list[FeedItem] = []
    cur: dict | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
            continue
        if line == "END:VEVENT":
            if cur and "DTSTART" in cur and cur.get("UID"):
                try:
                    d, t = _parse_dt(cur["DTSTART"][0], cur["DTSTART"][1], tz)
                    items.append(FeedItem(cur["UID"][0], _unescape(cur.get("SUMMARY", ("",))[0]), _unescape(cur.get("DESCRIPTION", ("",))[0]), d, t))
                except ValueError:
                    pass
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, *ps = head.split(";")
        params = dict(p.split("=", 1) for p in ps if "=" in p)
        cur[name.upper()] = (value, params)
    return items

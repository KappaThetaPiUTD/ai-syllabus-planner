"""The "get busy times" interface the study scheduler uses.

The scheduler (quant.schedule) only ever sees plain (start, end) datetimes in the student's local
time. Where they come from is behind `BusySource`, so a new calendar plugs in without touching the
scheduler:

    class GoogleFreeBusy:            # later, once the freebusy permission is requested
        def busy(self, user, start, end):
            # POST https://www.googleapis.com/calendar/v3/freeBusy with the user's token,
            # convert each busy slot to local naive datetimes, return them
            ...

    register(GoogleFreeBusy())

Today only `NoBusy` is registered: students' free time comes from the weekly availability they
enter, which already leaves out classes and work. Busy times are only used to compute free time
and are never stored or logged.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Protocol

from ..models import User

log = logging.getLogger(__name__)

Interval = tuple[datetime, datetime]


class BusySource(Protocol):
    name: str

    def busy(self, user: User, start: datetime, end: datetime) -> list[Interval]:
        """Busy intervals overlapping [start, end), local naive datetimes. May raise; callers
        treat a failing source as 'no busy times' rather than failing the whole schedule."""
        ...


class NoBusy:
    name = "none"

    def busy(self, user: User, start: datetime, end: datetime) -> list[Interval]:
        return []


class StaticBusy:
    """Fixed intervals; for tests and for anything that already has the list."""

    name = "static"

    def __init__(self, intervals: list[Interval]):
        self.intervals = list(intervals)

    def busy(self, user: User, start: datetime, end: datetime) -> list[Interval]:
        return [(a, b) for a, b in self.intervals if b > start and a < end]


_sources: list[BusySource] = [NoBusy()]


def register(source: BusySource) -> None:
    _sources.append(source)


def set_sources(sources: list[BusySource]) -> None:
    """Replace every source (tests)."""
    _sources[:] = list(sources)


def busy_times(user: User, start: datetime, end: datetime) -> tuple[list[Interval], list[str]]:
    """Busy intervals from every source, plus the names of sources that were used."""
    out: list[Interval] = []
    used: list[str] = []
    for s in _sources:
        try:
            out += s.busy(user, start, end)
            used.append(s.name)
        except Exception as exc:  # a flaky calendar shouldn't break planning
            log.warning("busy source %s failed: %s", s.name, type(exc).__name__)
    return out, used

"""The plain data the quant functions work on. No database or network objects in here."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Task:
    """One piece of work.

    weight: % of the final grade (0-100) once resolved; None = unknown (see quant.weights).
    hours_override: the student's own estimate, which beats the model.
    dropped: excused or dropped from the grade; it no longer needs doing.
    hours_multiplier: the student's calibrated pace for this task's type (quant.calibrate);
        1.0 = the default estimate. An explicit `multipliers` dict passed to a function wins.
    """

    id: int
    title: str
    type: str
    due: date
    weight: float | None = None
    hours_override: float | None = None
    completed: bool = False
    dropped: bool = False
    course_id: int | None = None
    course_code: str = ""
    hours_multiplier: float = 1.0

    @property
    def active(self) -> bool:
        return not self.completed and not self.dropped


def monday(d: date) -> date:
    """The Monday starting d's week (weeks run Monday to Sunday)."""
    from datetime import timedelta

    return d - timedelta(days=d.weekday())

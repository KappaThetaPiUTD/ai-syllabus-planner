"""Task effort estimate (hours).

    hours = clip( base(type) * (w / w_ref(type)) ^ e * m ,  min_hours, max_hours )

base(type)   typical hours for that kind of task at its reference weight w_ref(type)
w            the task's weight, % of the final grade
e            elasticity in [0, 1]: how much bigger stakes mean more work. With e = 0.5, a task
             worth 4x the reference takes 2x the hours (square-root growth: big projects take
             longer, but not proportionally longer).
m            the student's personal multiplier for this type (1.0 until quant.calibrate learns it)

Unknown weight -> base(type). Weight 0 (ungraded) -> base(type) * ungraded_factor, since
ungraded work still takes time. A student's own estimate always wins.
"""
from __future__ import annotations

import math

from .config import QuantConfig, default_config
from .task import Task


def estimate_hours(task_type: str, weight: float | None, cfg: QuantConfig | None = None, multiplier: float = 1.0) -> float:
    cfg = cfg or default_config()
    e = cfg.effort
    t = task_type if task_type in e.base_hours else "other"
    base = e.base_hours[t]
    if weight is None or not math.isfinite(weight):
        hours = base
    elif weight <= 0:
        hours = base * e.ungraded_factor
    else:
        hours = base * (weight / e.reference_weight[t]) ** e.weight_elasticity
    if not (multiplier > 0 and math.isfinite(multiplier)):
        multiplier = 1.0
    return round(min(e.max_hours, max(e.min_hours, hours * multiplier)), 2)


def task_hours(task: Task, cfg: QuantConfig | None = None, multipliers: dict[str, float] | None = None) -> float:
    """Hours for a task: the student's override if set, else the model (with their multiplier)."""
    if task.hours_override is not None and task.hours_override > 0:
        return float(task.hours_override)
    m = (multipliers or {}).get(task.type, task.hours_multiplier)
    return estimate_hours(task.type, task.weight, cfg, m)

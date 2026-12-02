"""Estimate calibration: learn how long work really takes *this* student, per task type.

Each "how long did it take?" answer gives a ratio r = actual hours / estimated hours, where the
estimate is the uncalibrated model (effort.estimate_hours with multiplier 1), so the learned
multiplier never feeds back into its own data. We work with x = ln r, clipped to +-ln(max_ratio):
0 means the estimate was right, +0.69 twice as long, -0.69 half as long.

Two-level normal model (a small hierarchical Bayes, all closed form):

    student pace     mu_s ~ N(0, tau_s^2)                     tau_s = student_prior_sd
    type pace        mu_t ~ N(mu_s, tau_t^2)                  tau_t = type_prior_sd
    one answer       x    ~ N(mu_t, sigma^2)                  sigma = obs_sd

Step 1, the student's overall pace from all n answers (each one's spread around mu_s is
sigma^2 + tau_t^2 since its type pace varies too):

    precision_s = 1/tau_s^2 + n/(sigma^2 + tau_t^2)
    m_s         = (sum x / (sigma^2 + tau_t^2)) / precision_s,     v_s = 1/precision_s

Step 2, each type, with the student's pace as its prior (variance tau_t^2 + v_s):

    precision_t = 1/(tau_t^2 + v_s) + n_t/sigma^2
    m_t         = (m_s/(tau_t^2 + v_s) + sum x_t/sigma^2) / precision_t

multiplier_t = exp(m_t), clipped to [min_multiplier, max_multiplier], with an 80% range
exp(m_t +- 1.2816 sqrt(v_t)). With no answers every multiplier is exactly 1. A student who is
slow at everything moves all types (through m_s) after a few answers; a type with its own
answers moves further toward them. Types never answered still get m_s.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import TASK_TYPES, QuantConfig, default_config

Z80 = 1.2816  # 80% two-sided normal interval


@dataclass(frozen=True)
class TimeSample:
    """One answer: the uncalibrated model estimate and the hours the student said it took."""

    type: str
    estimated_hours: float
    actual_hours: float


@dataclass(frozen=True)
class TypePace:
    type: str
    multiplier: float  # estimates for this type get multiplied by this
    low: float  # 80% range of the multiplier
    high: float
    samples: int


@dataclass(frozen=True)
class Calibration:
    overall: float  # the student's overall pace multiplier
    samples: int
    types: dict[str, TypePace]

    def multipliers(self) -> dict[str, float]:
        return {t: p.multiplier for t, p in self.types.items()}


def log_ratio(s: TimeSample, max_ratio: float) -> float | None:
    """ln(actual / estimated), clipped; None for unusable answers (zero, negative, NaN)."""
    if not (s.estimated_hours > 0 and s.actual_hours > 0) or not math.isfinite(s.estimated_hours) or not math.isfinite(s.actual_hours):
        return None
    lim = math.log(max_ratio)
    return max(-lim, min(lim, math.log(s.actual_hours / s.estimated_hours)))


def calibrate(samples: list[TimeSample], cfg: QuantConfig | None = None) -> Calibration:
    k = (cfg or default_config()).calibration
    sigma2, tau_s2, tau_t2 = k.obs_sd**2, k.student_prior_sd**2, k.type_prior_sd**2

    by_type: dict[str, list[float]] = {t: [] for t in TASK_TYPES}
    for s in samples:
        x = log_ratio(s, k.max_ratio)
        if x is not None:
            by_type[s.type if s.type in by_type else "other"].append(x)
    xs = [x for v in by_type.values() for x in v]

    prec_s = 1 / tau_s2 + len(xs) / (sigma2 + tau_t2)
    m_s = (sum(xs) / (sigma2 + tau_t2)) / prec_s
    v_s = 1 / prec_s

    def clip(m: float) -> float:
        return round(min(k.max_multiplier, max(k.min_multiplier, math.exp(m))), 3)

    types: dict[str, TypePace] = {}
    for t, vals in by_type.items():
        prior_var = tau_t2 + v_s
        prec_t = 1 / prior_var + len(vals) / sigma2
        m_t = (m_s / prior_var + sum(vals) / sigma2) / prec_t
        half = Z80 * math.sqrt(1 / prec_t)
        types[t] = TypePace(t, clip(m_t), clip(m_t - half), clip(m_t + half), len(vals))
    return Calibration(overall=clip(m_s), samples=len(xs), types=types)

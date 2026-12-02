"""Planner defaults, read from defaults.toml (or another TOML file with the same shape)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TASK_TYPES = ("reading", "homework", "lab", "project", "presentation", "quiz", "exam", "other")
DEFAULTS_PATH = Path(__file__).with_name("defaults.toml")


@dataclass(frozen=True)
class EffortConfig:
    base_hours: dict[str, float]
    reference_weight: dict[str, float]
    weight_elasticity: float
    ungraded_factor: float
    min_hours: float
    max_hours: float


@dataclass(frozen=True)
class WeightConfig:
    default_weight: dict[str, float]
    complete_breakdown_pct: float
    category_keywords: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class LoadConfig:
    lead_days: dict[str, int]
    ramp: float
    heat_reference: float


@dataclass(frozen=True)
class CrunchConfig:
    high_weight: float
    window_days: int
    min_deadlines: int
    hours_per_day: float
    buffer_days: int


@dataclass(frozen=True)
class GradesConfig:
    prior_mean: float
    prior_sd: float
    prior_strength: float
    simulations: int
    letters: dict[str, float]


@dataclass(frozen=True)
class CalibrationConfig:
    obs_sd: float
    student_prior_sd: float
    type_prior_sd: float
    max_ratio: float
    min_multiplier: float
    max_multiplier: float


@dataclass(frozen=True)
class ScheduleConfig:
    min_block_minutes: int
    max_block_minutes: int
    step_minutes: int
    max_hours_per_day: float
    max_task_hours_per_day: float
    review_minutes_per_topic: int
    min_review_minutes: int
    max_review_minutes: int
    default_availability: tuple[str, ...]


@dataclass(frozen=True)
class MemoryConfig:
    first_stability: dict[str, float]
    growth: dict[str, float]
    lapse: float
    min_stability: float
    max_stability: float
    threshold: float
    exam_target: float
    max_reviews: int


@dataclass(frozen=True)
class QuantConfig:
    effort: EffortConfig
    weights: WeightConfig
    load: LoadConfig
    crunch: CrunchConfig
    grades: GradesConfig
    calibration: CalibrationConfig
    schedule: ScheduleConfig
    memory: MemoryConfig


def _per_type(table: dict, cast=float) -> dict:
    missing = [t for t in TASK_TYPES if t not in table]
    if missing:
        raise ValueError(f"config is missing task types: {missing}")
    return {t: cast(table[t]) for t in TASK_TYPES}


def load_config(path: Path | str | None = None) -> QuantConfig:
    """Parse and validate a config file. Raises ValueError on missing or out-of-range values."""
    raw = tomllib.loads(Path(path or DEFAULTS_PATH).read_text(encoding="utf-8"))
    e, w, ld, c, g = raw["effort"], raw["weights"], raw["load"], raw["crunch"], raw["grades"]
    cal, sch, mem = raw["calibration"], raw["schedule"], raw["memory"]
    cfg = QuantConfig(
        effort=EffortConfig(
            base_hours=_per_type(e["base_hours"]),
            reference_weight=_per_type(e["reference_weight"]),
            weight_elasticity=float(e["weight_elasticity"]),
            ungraded_factor=float(e["ungraded_factor"]),
            min_hours=float(e["min_hours"]),
            max_hours=float(e["max_hours"]),
        ),
        weights=WeightConfig(
            default_weight=_per_type(w["default_weight"]),
            complete_breakdown_pct=float(w["complete_breakdown_pct"]),
            category_keywords={t: tuple(k.lower() for k in v) for t, v in w["category_keywords"].items()},
        ),
        load=LoadConfig(lead_days=_per_type(ld["lead_days"], int), ramp=float(ld["ramp"]), heat_reference=float(ld["heat_reference"])),
        crunch=CrunchConfig(
            high_weight=float(c["high_weight"]),
            window_days=int(c["window_days"]),
            min_deadlines=int(c["min_deadlines"]),
            hours_per_day=float(c["hours_per_day"]),
            buffer_days=int(c["buffer_days"]),
        ),
        grades=GradesConfig(
            prior_mean=float(g["prior_mean"]),
            prior_sd=float(g["prior_sd"]),
            prior_strength=float(g["prior_strength"]),
            simulations=int(g["simulations"]),
            letters={k: float(v) for k, v in g["letters"].items()},
        ),
        calibration=CalibrationConfig(**{k: float(cal[k]) for k in ("obs_sd", "student_prior_sd", "type_prior_sd", "max_ratio", "min_multiplier", "max_multiplier")}),
        schedule=ScheduleConfig(
            min_block_minutes=int(sch["min_block_minutes"]),
            max_block_minutes=int(sch["max_block_minutes"]),
            step_minutes=int(sch["step_minutes"]),
            max_hours_per_day=float(sch["max_hours_per_day"]),
            max_task_hours_per_day=float(sch["max_task_hours_per_day"]),
            review_minutes_per_topic=int(sch["review_minutes_per_topic"]),
            min_review_minutes=int(sch["min_review_minutes"]),
            max_review_minutes=int(sch["max_review_minutes"]),
            default_availability=tuple(sch["default_availability"]),
        ),
        memory=MemoryConfig(
            first_stability={k: float(mem["first_stability"][k]) for k in ("forgot", "hard", "good", "easy")},
            growth={k: float(mem["growth"][k]) for k in ("hard", "good", "easy")},
            lapse=float(mem["lapse"]),
            min_stability=float(mem["min_stability"]),
            max_stability=float(mem["max_stability"]),
            threshold=float(mem["threshold"]),
            exam_target=float(mem["exam_target"]),
            max_reviews=int(mem["max_reviews"]),
        ),
    )
    if not 0 <= cfg.load.ramp <= 1:
        raise ValueError("load.ramp must be between 0 and 1")
    if any(v <= 0 for v in cfg.effort.reference_weight.values()) or any(v < 1 for v in cfg.load.lead_days.values()):
        raise ValueError("reference weights must be > 0 and lead days >= 1")
    if cfg.effort.min_hours <= 0 or cfg.effort.max_hours < cfg.effort.min_hours or cfg.crunch.hours_per_day <= 0:
        raise ValueError("hour limits must be positive and min <= max")
    if not 0 < cfg.grades.prior_mean < 1 or cfg.grades.prior_sd <= 0 or cfg.grades.simulations < 1 or not cfg.grades.letters:
        raise ValueError("grades: prior_mean must be in (0, 1), prior_sd > 0, simulations >= 1, letters not empty")
    k = cfg.calibration
    if min(k.obs_sd, k.student_prior_sd, k.type_prior_sd) <= 0 or k.max_ratio <= 1 or not 0 < k.min_multiplier <= 1 <= k.max_multiplier:
        raise ValueError("calibration: sds must be > 0, max_ratio > 1, min_multiplier <= 1 <= max_multiplier")
    sc = cfg.schedule
    if not 0 < sc.step_minutes <= sc.min_block_minutes <= sc.max_block_minutes or sc.max_hours_per_day <= 0 or sc.max_task_hours_per_day <= 0:
        raise ValueError("schedule: need 0 < step <= min block <= max block and positive daily limits")
    m = cfg.memory
    if not 0 < m.threshold < 1 or not 0 < m.exam_target < 1 or not 0 < m.lapse < 1 or any(v < 1 for v in m.growth.values()):
        raise ValueError("memory: threshold, exam_target and lapse must be in (0, 1); growth >= 1")
    if not 0 < m.min_stability <= m.max_stability:
        raise ValueError("memory: need 0 < min_stability <= max_stability")
    return cfg


@lru_cache
def default_config() -> QuantConfig:
    return load_config()

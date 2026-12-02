"""Pure planner math: no database, no network. Everything takes plain data (see task.Task).

effort    - hours per task from type and weight
weights   - % of the final grade per task, from explicit weights or the grading breakdown
load      - weekly load score and 0-100 heatmap
crunch    - clusters of high-weight deadlines and "start by" dates
priority  - points per hour ranking
grades    - category averages, drop-lowest, missing weights, what-if
forecast  - Monte Carlo grade distribution and letter probabilities
plan      - "what should I do tonight?" for a session of N hours
calibrate - the student's own pace per task type, learned from "how long did it take?"
schedule  - study blocks placed in free time, earliest deadline first
memory    - forgetting curve and spaced reviews before exams
"""
from .calibrate import Calibration, TimeSample, TypePace, calibrate
from .config import QuantConfig, default_config, load_config
from .crunch import Crunch, StartSuggestion, detect_crunches, start_dates
from .effort import estimate_hours, task_hours
from .forecast import Forecast, Prior, forecast
from .grades import GradeCategory, GradeSummary, ScoreItem, WhatIf, summarize, what_if
from .load import WeekLoad, spread, weekly_load
from .memory import ReviewPlan, TopicState, next_due, plan_reviews, retention, review
from .schedule import FreeBlock, ReviewDue, Schedule, StudyBlock, Window, free_windows, parse_block, schedule_study
from .priority import Priority, points_per_hour
from .task import Task, monday
from .weights import Category, ResolvedWeight, WeightInput, parse_categories, parse_weight, resolve_weights

__all__ = [
    "QuantConfig", "default_config", "load_config", "Crunch", "StartSuggestion", "detect_crunches", "start_dates",
    "estimate_hours", "task_hours", "WeekLoad", "spread", "weekly_load", "Priority", "points_per_hour", "Task", "monday",
    "Forecast", "Prior", "forecast", "GradeCategory", "GradeSummary", "ScoreItem", "WhatIf", "summarize", "what_if",
    "Category", "ResolvedWeight", "WeightInput", "parse_categories", "parse_weight", "resolve_weights",
    "Calibration", "TimeSample", "TypePace", "calibrate", "ReviewPlan", "TopicState", "next_due", "plan_reviews", "retention", "review",
    "FreeBlock", "ReviewDue", "Schedule", "StudyBlock", "Window", "free_windows", "parse_block", "schedule_study",
]

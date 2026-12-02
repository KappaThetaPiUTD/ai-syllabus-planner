"""Pure planner math: no database, no network. Everything takes plain data (see task.Task).

effort    - hours per task from type and weight
weights   - % of the final grade per task, from explicit weights or the grading breakdown
load      - weekly load score and 0-100 heatmap
crunch    - clusters of high-weight deadlines and "start by" dates
priority  - points per hour ranking
"""
from .config import QuantConfig, default_config, load_config
from .crunch import Crunch, StartSuggestion, detect_crunches, start_dates
from .effort import estimate_hours, task_hours
from .load import WeekLoad, spread, weekly_load
from .priority import Priority, points_per_hour
from .task import Task, monday
from .weights import Category, ResolvedWeight, WeightInput, parse_categories, parse_weight, resolve_weights

__all__ = [
    "QuantConfig", "default_config", "load_config", "Crunch", "StartSuggestion", "detect_crunches", "start_dates",
    "estimate_hours", "task_hours", "WeekLoad", "spread", "weekly_load", "Priority", "points_per_hour", "Task", "monday",
    "Category", "ResolvedWeight", "WeightInput", "parse_categories", "parse_weight", "resolve_weights",
]

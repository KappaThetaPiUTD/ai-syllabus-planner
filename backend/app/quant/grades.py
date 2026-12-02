"""Grade math: category averages with drop-lowest, missing weights, and "what do I need?".

Notation for one course
    c            a grading category with weight w_c (% of the final grade)
    item i       earned e_i out of possible p_i (points); percent y_i = e_i / p_i
    category %   cat_c = sum(e_i) / sum(p_i) over the items that count (points-based, like most
                 syllabi). Items with p_i = 0 are bonus points: they add to the top only and are
                 never dropped.
    drop lowest  the k items with the lowest percent are removed before summing (never more
                 than all but one). Excused items are left out entirely.

Weights
    Bonus (extra-credit) categories are not part of the 100%: a bonus category worth b% adds
    b * cat_b / 100 points on top of the final grade, and never lowers it.
    Known weights are used as given. If some categories have no weight, they share what's left of
    100% equally (or 0 if the known weights already reach 100%). The final grade divides by the
    total weight in play, so weights that don't add to 100 are rescaled instead of capping the grade.

Current grade
    The weighted average over categories that have graded work, rescaled by their weights
    (what a gradebook shows before the semester is over).

What-if
    Assume one score x (in %) on every remaining item. The projected final grade
        F(x) = sum_c w_c * cat_c(x) / sum_c w_c
    is non-decreasing in x (more points never lower a category, even with drops), so the smallest x
    with F(x) >= target is found by bisection on [0, x_max]. A category with weight but no items at
    all is treated as entirely future work at x.
"""
from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_POSSIBLE = 100.0


@dataclass(frozen=True)
class ScoreItem:
    earned: float | None  # None = not graded yet (remaining work)
    possible: float = DEFAULT_POSSIBLE
    excused: bool = False

    @property
    def graded(self) -> bool:
        return self.earned is not None and not self.excused


@dataclass
class GradeCategory:
    name: str
    weight: float | None  # % of final grade; None = the syllabus didn't say
    items: list[ScoreItem] = field(default_factory=list)
    drop_lowest: int = 0
    bonus: bool = False  # extra credit on top of the 100%


@dataclass
class CategoryResult:
    name: str
    weight: float  # weight actually used (after filling in missing ones)
    percent: float | None  # current category %, None if nothing graded
    graded: int
    remaining: int


@dataclass
class GradeSummary:
    current: float | None  # current grade %, None if nothing graded yet
    weights_total: float  # sum of the syllabus' stated weights
    categories: list[CategoryResult]
    warnings: list[str]


@dataclass
class WhatIf:
    target: float
    required: float | None  # % needed on all remaining work; None if no remaining work
    reachable: bool
    already_secured: bool
    floor: float  # final grade if you get 0 on everything left
    ceiling: float  # final grade if you get x_max on everything left
    current: float | None


def effective_weights(cats: list[GradeCategory]) -> tuple[list[float], list[str]]:
    """Fill in missing weights and report anything odd."""
    warnings: list[str] = []
    known = [c.weight for c in cats if c.weight is not None and not c.bonus]
    missing = [c for c in cats if c.weight is None and not c.bonus]
    total_known = sum(max(0.0, w) for w in known)
    if any(w < 0 for w in known):
        warnings.append("Some category weights are negative; they were treated as 0.")
    share = 0.0
    if missing:
        left = max(0.0, 100.0 - total_known)
        share = left / len(missing)
        if left == 0:
            warnings.append("Some categories have no weight and the others already add to 100%, so they count as 0.")
        else:
            warnings.append(f"{len(missing)} categor{'y has' if len(missing) == 1 else 'ies have'} no weight; assumed {share:.1f}% each.")
    out = [max(0.0, c.weight or 0.0) if c.bonus else (max(0.0, c.weight) if c.weight is not None else share) for c in cats]
    total = sum(w for c, w in zip(cats, out) if not c.bonus)
    if cats and not missing and abs(total - 100) > 1.0:
        warnings.append(f"Category weights add up to {total:g}%, not 100%. Grades are rescaled to that total.")
    if cats and total == 0:
        warnings.append("All category weights are 0, so no grade can be computed.")
    return out, warnings


def _kept(items: list[tuple[float, float]], drop: int) -> list[tuple[float, float]]:
    """Drop the `drop` lowest-percent items (bonus items with 0 possible are never dropped)."""
    normal = [it for it in items if it[1] > 0]
    bonus = [it for it in items if it[1] <= 0]
    k = min(max(drop, 0), max(len(normal) - 1, 0))
    if k:
        normal = sorted(normal, key=lambda it: it[0] / it[1])[k:]
    return normal + bonus


def category_percent(items: list[tuple[float, float]], drop: int) -> float | None:
    kept = _kept(items, drop)
    possible = sum(p for _, p in kept)
    if possible <= 0:
        return None
    return 100.0 * sum(e for e, _ in kept) / possible


def summarize(cats: list[GradeCategory]) -> GradeSummary:
    weights, warnings = effective_weights(cats)
    results, num, den, extra = [], 0.0, 0.0, 0.0
    for c, w in zip(cats, weights):
        graded = [(it.earned, it.possible) for it in c.items if it.graded]
        pct = category_percent(graded, c.drop_lowest) if graded else None
        remaining = sum(1 for it in c.items if it.earned is None and not it.excused)
        results.append(CategoryResult(c.name, round(w, 4), None if pct is None else round(pct, 2), len(graded), remaining))
        if pct is not None and w > 0:
            if c.bonus:
                extra += w * pct / 100.0
            else:
                num += w * pct
                den += w
    current = round(num / den + extra, 2) if den > 0 else None
    return GradeSummary(current, round(sum(c.weight or 0 for c in cats if not c.bonus), 4), results, warnings)


def final_grade(cats: list[GradeCategory], weights: list[float], fill: dict[int, list[float]] | float) -> float:
    """Final % if remaining items score `fill` (one % for all, or a list of % per category index)."""
    num = den = extra = 0.0
    for ci, (c, w) in enumerate(zip(cats, weights)):
        if w <= 0:
            continue
        items: list[tuple[float, float]] = []
        pending = [it for it in c.items if it.earned is None and not it.excused]
        future = fill.get(ci, []) if isinstance(fill, dict) else [fill] * max(len(pending), 0)
        for it in c.items:
            if it.graded:
                items.append((it.earned, it.possible))
        for it, y in zip(pending, future):
            items.append((it.possible * y / 100.0, it.possible))
        if not items:
            # weighted category with no items at all: all of it is still ahead, at the fill score
            if isinstance(fill, dict):
                vals = fill.get(ci) or []
                pct = sum(vals) / len(vals) if vals else None
            else:
                pct = fill
            if pct is None:
                continue
        else:
            pct = category_percent(items, c.drop_lowest)
            if pct is None:
                continue
        if c.bonus:
            extra += w * pct / 100.0
            continue
        num += w * pct
        den += w
    return (num / den if den > 0 else 0.0) + extra


def what_if(cats: list[GradeCategory], target: float, x_max: float = 100.0, tol: float = 0.01) -> WhatIf:
    """Smallest score x (%) on all remaining work that reaches `target` (%), by bisection."""
    weights, _ = effective_weights(cats)
    summary = summarize(cats)
    has_remaining = any(
        (w > 0 and (any(it.earned is None and not it.excused for it in c.items) or not c.items)) for c, w in zip(cats, weights)
    )
    lo_val = final_grade(cats, weights, 0.0)
    hi_val = final_grade(cats, weights, x_max)
    base = dict(target=target, floor=round(lo_val, 2), ceiling=round(hi_val, 2), current=summary.current)
    if not has_remaining:
        done = lo_val >= target - 1e-9
        return WhatIf(required=None, reachable=done, already_secured=done, **base)
    if lo_val >= target - 1e-9:
        return WhatIf(required=0.0, reachable=True, already_secured=True, **base)
    if hi_val < target - 1e-9:
        return WhatIf(required=None, reachable=False, already_secured=False, **base)
    lo, hi = 0.0, x_max
    while hi - lo > tol:
        mid = (lo + hi) / 2
        if final_grade(cats, weights, mid) >= target - 1e-9:
            hi = mid
        else:
            lo = mid
    return WhatIf(required=round(hi, 2), reachable=True, already_secured=False, **base)

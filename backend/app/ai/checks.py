"""Sanity checks on an extraction. Anything odd becomes a review item for the student.

Weights: parse each category's weight. With every weight stated, the total should be 100% give or
take `tolerance` points; with some missing, the stated ones must leave room (< 100%). Also flagged:
duplicate categories, an item that claims more weight than its whole category, item weights that
add up to more than 100%, dates that can't be read or sit far from the rest of the term, and a
letter scale whose cutoffs don't go down.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from datetime import date

from ..quant import default_config, parse_weight
from ..quant.weights import is_bonus
from .schema import Extraction


@dataclass(frozen=True)
class Anomaly:
    code: str
    message: str
    field: str = ""  # what it's about, e.g. "grading.weights" or "events[3].date"


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())


def check(ex: Extraction, tolerance: float = 2.0, outlier_days: int = 180) -> tuple[list[Anomaly], float | None]:
    """(anomalies, total of the stated category weights or None if none were stated)."""
    out: list[Anomaly] = []
    cats = [c for c in ex.grading.categories if not is_bonus(c.name, c.weight)]  # extra credit is on top of 100%
    stated = [(c, parse_weight(c.weight)) for c in cats]
    known = [w for _, w in stated if w is not None]
    missing = [c.name for c, w in stated if w is None]
    total = round(sum(known), 2) if known else None

    if cats and not missing and total is not None and abs(total - 100) > tolerance:
        out.append(Anomaly("weights_sum", f"The grading categories add up to {total:g}%, not 100%. Check the weights.", "grading.weights"))
    if missing and total is not None and total >= 100 - tolerance:
        out.append(Anomaly("weights_sum", f"The stated weights already add up to {total:g}%, but {', '.join(missing)} has no weight.", "grading.weights"))
    for name in missing:
        out.append(Anomaly("missing_weight", f"No weight found for \"{name}\".", f"grading.{name}"))

    seen: dict[str, str] = {}
    for c in cats:
        k = _norm(c.name)
        if k in seen:
            out.append(Anomaly("duplicate_category", f"\"{c.name}\" appears twice in the grading breakdown.", f"grading.{c.name}"))
        seen[k] = c.name

    # items heavier than their category / heavier than the whole grade
    kw = default_config().weights.category_keywords
    item_total = 0.0
    for i, e in enumerate(ex.events):
        w = parse_weight(e.weight.value)
        if w is None:
            continue
        item_total += w
        # It could belong to any category of its type; only flag it if it's heavier than all of them.
        fits = [
            (c, cw) for c, cw in stated
            if cw is not None and any(re.search(rf"\b{re.escape(k)}", c.name.lower()) for k in kw.get(e.type.value, ()))
        ]
        if fits:
            c, cw = max(fits, key=lambda x: x[1])
            if w > cw + tolerance:
                out.append(Anomaly("item_over_category", f"\"{e.title.value}\" is listed at {w:g}%, more than its whole category \"{c.name}\" ({cw:g}%).", f"events[{i}].weight"))
    if item_total > 100 + tolerance:
        out.append(Anomaly("items_over_100", f"Individual item weights add up to {item_total:g}%, more than 100%.", "events.weight"))

    # dates
    dates: list[tuple[int, date]] = []
    for i, e in enumerate(ex.events):
        try:
            dates.append((i, date.fromisoformat(e.date.value[:10])))
        except ValueError:
            if not e.date.value.strip():
                continue  # "TBA": expected, and the summary already says it has no date yet
            out.append(Anomaly("bad_date", f"Couldn't read the date of \"{e.title.value or 'an item'}\" (\"{e.date.value}\").", f"events[{i}].date"))
    if len(dates) >= 3:
        mid = date.fromordinal(int(statistics.median(d.toordinal() for _, d in dates)))
        for i, d in dates:
            if abs((d - mid).days) > outlier_days:
                out.append(Anomaly("date_outlier", f"\"{ex.events[i].title.value}\" is dated {d:%b %d, %Y}, far from the rest of the term. Is the year right?", f"events[{i}].date"))

    # letter scale should go down: A >= B >= C ...
    mins = [c.min for c in ex.grading.letter_scale]
    if any(b > a for a, b in zip(mins, mins[1:])):
        out.append(Anomaly("letter_scale", "The letter-grade cutoffs aren't in order. Check the grading scale.", "grading.letter_scale"))
    return out, total

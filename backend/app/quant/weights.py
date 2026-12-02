"""How much of the final grade a task is worth.

Syllabi rarely give a weight for every item. In order of preference:

1. explicit   - the task says so ("20%").
2. category   - the grading breakdown has a category for it. If the category is the item itself
                ("Final Exam 20%"), the task gets the whole weight. Otherwise the category is shared
                by the n items in it: each is worth  W / n  in expectation.

                With "drop the lowest k", each counted item is worth W / (n - k), but any one item
                is dropped with probability k / n (no item is known to be the lowest in advance), so
                its expected worth is  W / (n - k) * (n - k) / n = W / n : dropping doesn't change
                the expected weight per item. If k >= n everything is dropped and each is worth 0.
3. ungraded   - the breakdown is complete (sums to ~100%) but has no place for this task: 0.
4. default    - nothing to go on: a per-type default from the config.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import QuantConfig, default_config


@dataclass(frozen=True)
class Category:
    name: str
    weight: float  # % of the final grade
    drop_lowest: int = 0
    bonus: bool = False  # extra credit: added on top of the grade, not part of the 100%


BONUS = re.compile(r"\b(bonus|extra[\s-]*credit)\b", re.I)


def is_bonus(name: str, weight_text: str = "") -> bool:
    """'2% Bonus', 'Extra credit', 'Bonus quizzes': points on top of 100%, not a share of it."""
    return bool(BONUS.search(f"{name} {weight_text}"))


@dataclass(frozen=True)
class WeightInput:
    id: int
    title: str
    type: str
    weight_text: str = ""  # whatever the syllabus said, e.g. "20%", "" if nothing


@dataclass(frozen=True)
class ResolvedWeight:
    weight: float
    source: str  # "explicit" | "category" | "ungraded" | "default"
    category: str | None = None


_NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(%|percent)?", re.I)


def parse_weight(text: str | None) -> float | None:
    """'20%', '20', '20 percent' -> 20.0; '0.2' -> 20.0; points ('50 pts') or junk -> None.

    A bare number up to 1 with a decimal point is read as a fraction of the grade.
    """
    if not text or re.search(r"\b(pts?|points?)\b", text, re.I):
        return None
    m = _NUM.search(text)
    if not m:
        return None
    v = float(m.group(1))
    if not m.group(2) and "." in m.group(1) and v <= 1:
        v *= 100
    return v if 0 <= v <= 100 else None


def parse_categories(grading: list[dict]) -> list[Category]:
    """[{"category": "Exams", "weight": "40%", "drop_lowest": 1}, ...] -> Category list (unparseable weights skipped)."""
    out = []
    for g in grading or []:
        w = parse_weight(str(g.get("weight", "")))
        name = str(g.get("category", "")).strip()
        if name and w is not None:
            out.append(Category(name=name, weight=w, drop_lowest=max(0, int(g.get("drop_lowest", 0) or 0)),
                                bonus=is_bonus(name, str(g.get("weight", "")))))
    return out


def _norm(s: str) -> str:
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    s = re.sub(r"\b(\w+?)s\b", r"\1", s)  # crude singular: exams -> exam
    return " ".join(s.split())


def _matches_type(cat: Category, task_type: str, cfg: QuantConfig) -> bool:
    name = cat.name.lower()
    return any(re.search(rf"\b{re.escape(k)}", name) for k in cfg.weights.category_keywords.get(task_type, ()))


def resolve_weights(items: list[WeightInput], categories: list[Category], cfg: QuantConfig | None = None) -> dict[int, ResolvedWeight]:
    """Weights for every item of ONE course (items are needed together to split categories)."""
    cfg = cfg or default_config()
    out: dict[int, ResolvedWeight] = {}
    members: dict[str, list[int]] = {}
    exact: set[str] = set()

    # 1) explicit weights, 2a) items that ARE a category ("Final Exam" vs category "Final Exam")
    cat_by_norm = {_norm(c.name): c for c in categories}
    for it in items:
        w = parse_weight(it.weight_text)
        if w is not None:
            out[it.id] = ResolvedWeight(w, "explicit")
            continue
        c = cat_by_norm.get(_norm(it.title))
        if c is not None:
            members.setdefault(c.name, []).append(it.id)
            exact.add(c.name)

    # 2b) the rest join a category for their type, preferring categories not claimed by an exact item
    for it in items:
        if it.id in out or any(it.id in m for m in members.values()):
            continue
        cands = [c for c in categories if _matches_type(c, it.type, cfg)]
        if not cands:
            continue
        open_cands = [c for c in cands if c.name not in exact] or cands
        title_words = set(_norm(it.title).split())
        best = max(open_cands, key=lambda c: len(title_words & set(_norm(c.name).split())))
        members.setdefault(best.name, []).append(it.id)

    by_name = {c.name: c for c in categories}
    for name, ids in members.items():
        c = by_name[name]
        n, k = len(ids), c.drop_lowest
        share = 0.0 if k >= n else c.weight / n
        for i in ids:
            out[i] = ResolvedWeight(share, "category", c.name)

    # 3) / 4) everything left
    complete = sum(c.weight for c in categories) >= cfg.weights.complete_breakdown_pct
    for it in items:
        if it.id not in out:
            out[it.id] = (
                ResolvedWeight(0.0, "ungraded")
                if complete
                else ResolvedWeight(cfg.weights.default_weight.get(it.type, cfg.weights.default_weight["other"]), "default")
            )
    return out


def weights_total(categories: list[Category]) -> float:
    return sum(c.weight for c in categories)

"""Monte Carlo grade forecast.

For each category c, the student's past item percents y_1..y_n (as fractions in [0, 1]) are combined
with a prior (mean mu0, sd sigma0, worth k0 pseudo-items) so a category with little data leans on
the prior and one with lots of data leans on the student:

    m_c = (k0 * mu0 + sum y_i) / (k0 + n)                       shrunk mean
    v_c = (k0 * sigma0^2 + sum (y_i - m_c)^2) / (k0 + n)        shrunk item variance

Each simulation run then
  1. draws the student's "true" level in the category, mu_c ~ Normal(m_c, v_c / (k0 + n)),
     clipped to (0.01, 0.99). This is uncertainty about how good the student is, shared by all of
     that category's remaining items, so good and bad runs stay realistically correlated;
  2. draws every remaining item's percent from a Beta with mean mu_c and variance v_c
     (method of moments: a = mu * t, b = (1 - mu) * t with t = mu (1 - mu) / v - 1);
  3. computes the final grade with the real rules (weights, drop-lowest) via grades.final_grade.

Output: mean, 10th/50th/90th percentiles, a histogram, and P(letter) for each letter cutoff
(the share of runs that land at or above that letter's cutoff and below the next one up).
Runs are seeded, so the same data gives the same answer.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .grades import GradeCategory, effective_weights, final_grade

DEFAULT_LETTERS = {"A": 90.0, "B": 80.0, "C": 70.0, "D": 60.0, "F": 0.0}


@dataclass(frozen=True)
class Prior:
    mean: float = 0.82  # a typical college item score
    sd: float = 0.12
    strength: float = 3.0  # worth this many observed items


@dataclass
class Forecast:
    sims: int
    mean: float
    p10: float
    p50: float
    p90: float
    letters: dict[str, float]  # letter -> probability
    histogram: list[tuple[float, float]]  # (bin start %, share of runs)
    deterministic: bool  # nothing left to forecast


def category_params(scores: list[float], prior: Prior) -> tuple[float, float, int]:
    """(shrunk mean, shrunk item variance, n) from past item fractions."""
    n = len(scores)
    k0 = max(prior.strength, 1e-6)
    m = (k0 * prior.mean + sum(scores)) / (k0 + n)
    v = (k0 * prior.sd**2 + sum((y - m) ** 2 for y in scores)) / (k0 + n)
    return m, max(v, 1e-5), n


def _beta(rng: random.Random, mu: float, var: float) -> float:
    cap = mu * (1 - mu)
    var = min(var, cap * 0.95)  # a Beta needs var < mu(1 - mu)
    t = cap / var - 1
    return rng.betavariate(max(mu * t, 1e-3), max((1 - mu) * t, 1e-3))


def letter_probabilities(grades: list[float], letters: dict[str, float]) -> dict[str, float]:
    order = sorted(letters.items(), key=lambda kv: kv[1], reverse=True)
    out = {}
    for i, (name, cut) in enumerate(order):
        upper = order[i - 1][1] if i > 0 else math.inf
        out[name] = sum(1 for g in grades if cut <= g < upper) / len(grades)
    return out


def forecast(
    cats: list[GradeCategory],
    prior: Prior | None = None,
    sims: int = 4000,
    seed: int = 7,
    letters: dict[str, float] | None = None,
    bins: int = 20,
) -> Forecast:
    prior = prior or Prior()
    letters = letters or DEFAULT_LETTERS
    rng = random.Random(seed)
    weights, _ = effective_weights(cats)

    plans = []  # per category: (index, slots to fill, mean, var, n)
    for ci, (c, w) in enumerate(zip(cats, weights)):
        if w <= 0:
            continue
        past = [it.earned / it.possible for it in c.items if it.graded and it.possible > 0]
        past = [min(max(y, 0.0), 1.0) for y in past]
        pending = sum(1 for it in c.items if it.earned is None and not it.excused)
        slots = pending if c.items else 1  # weighted but empty category: one draw stands for all of it
        if slots:
            m, v, n = category_params(past, prior)
            plans.append((ci, slots, m, v, n))

    if not plans:
        g = final_grade(cats, weights, {})
        return Forecast(1, round(g, 2), round(g, 2), round(g, 2), round(g, 2), letter_probabilities([g], letters), [(math.floor(g), 1.0)], True)

    k0 = max(prior.strength, 1e-6)
    results = []
    for _ in range(max(sims, 1)):
        fill: dict[int, list[float]] = {}
        for ci, slots, m, v, n in plans:
            mu = min(max(rng.gauss(m, math.sqrt(v / (k0 + n))), 0.01), 0.99)
            fill[ci] = [100.0 * _beta(rng, mu, v) for _ in range(slots)]
        results.append(final_grade(cats, weights, fill))

    results.sort()
    q = lambda p: results[min(len(results) - 1, int(p * len(results)))]  # noqa: E731
    lo, hi = 0.0, 100.0
    width = (hi - lo) / bins
    hist = [0] * bins
    for g in results:
        hist[min(bins - 1, max(0, int((g - lo) / width)))] += 1
    return Forecast(
        sims=len(results),
        mean=round(sum(results) / len(results), 2),
        p10=round(q(0.10), 2),
        p50=round(q(0.50), 2),
        p90=round(q(0.90), 2),
        letters={k: round(v, 4) for k, v in letter_probabilities(results, letters).items()},
        histogram=[(round(lo + i * width, 1), round(c / len(results), 4)) for i, c in enumerate(hist)],
        deterministic=False,
    )

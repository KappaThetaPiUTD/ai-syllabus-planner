"""Extraction accuracy against hand-labelled sample syllabi (backend/tests/eval).

Each case has a syllabus (syllabi/<name>.txt), an answer key (expected/<name>.json) and optionally a
recorded model answer (recorded/<name>.json) so tests can score extraction without calling a model.

Scores per case
    course     share of labelled course fields the extraction got (case/space-insensitive; either
               string containing the other counts, so "Dr. Priya Raman" matches "Priya Raman")
    categories share of labelled categories found with the right weight (and drop count, if labelled)
    events     precision, recall and F1. A predicted item matches a labelled one when the date is
               the same, the type is one of the allowed types and every keyword group matches the
               title ("midterm|exam" = either word). Each prediction can match only once.
    anomalies  share of expected anomaly codes that the checks raised, plus any unexpected ones
    calibration  mean confidence of predicted dates that were right vs wrong (higher for right
               ones means the review threshold is doing its job)

Command line (from backend/):
    python -m app.ai.eval              score the recorded answers (offline, free)
    python -m app.ai.eval --live       ask the configured AI provider (uses 3 free-tier requests)
    python -m app.ai.eval --live --record   ...and save those answers as the new recordings
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from ..quant import parse_weight
from .checks import check
from .schema import Extraction

DATA_DIR = Path(__file__).resolve().parents[2] / "tests" / "eval"
REFERENCE_DATE = date(2026, 12, 1)  # fixed so recordings stay comparable


@dataclass
class Case:
    name: str
    text: str
    expected: dict
    recorded: dict | None


@dataclass
class CaseScore:
    name: str
    course: float
    categories: float
    precision: float
    recall: float
    f1: float
    anomalies: float
    unexpected_anomalies: list[str] = field(default_factory=list)
    conf_right: float | None = None
    conf_wrong: float | None = None
    misses: list[str] = field(default_factory=list)


def load_cases(data_dir: Path = DATA_DIR) -> list[Case]:
    cases = []
    for p in sorted((data_dir / "syllabi").glob("*.txt")):
        rec = data_dir / "recorded" / f"{p.stem}.json"
        cases.append(
            Case(
                name=p.stem,
                text=p.read_text(encoding="utf-8"),
                expected=json.loads((data_dir / "expected" / f"{p.stem}.json").read_text(encoding="utf-8")),
                recorded=json.loads(rec.read_text(encoding="utf-8")) if rec.exists() else None,
            )
        )
    return cases


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9@. ]+", " ", (s or "").lower()).split())


def _keywords_match(groups: list[str], text: str) -> bool:
    words = set(_norm(text).replace(".", " ").split())
    flat = _norm(text)
    for g in groups:
        alts = g.lower().split("|")
        # numbers/roman numerals must be whole tokens; words may be prefixes ("paper" in "papers")
        if not any((a in words) if (a.isdigit() or re.fullmatch(r"[ivx]+", a)) else (a in flat) for a in alts):
            return False
    return True


def score(ex: Extraction, expected: dict) -> CaseScore:
    misses: list[str] = []

    # course fields
    got = 0
    gold_course = expected.get("course", {})
    for k, v in gold_course.items():
        pred = _norm(getattr(ex.course, k).value)
        if pred and (_norm(v) in pred or pred in _norm(v)):
            got += 1
        else:
            misses.append(f"course.{k}: expected {v!r}, got {getattr(ex.course, k).value!r}")
    course = got / len(gold_course) if gold_course else 1.0

    # categories
    cats_ok = 0
    gold_cats = expected.get("categories", [])
    for g in gold_cats:
        found = [c for c in ex.grading.categories if _keywords_match(g["keywords"], c.name)]
        ok = any(
            parse_weight(c.weight) == g.get("weight") and ("drop_lowest" not in g or c.drop_lowest == g["drop_lowest"]) for c in found
        )
        cats_ok += ok
        if not ok:
            misses.append(f"category {g['keywords']} ({g.get('weight')}%): got {[(c.name, c.weight, c.drop_lowest) for c in found] or 'nothing'}")
    categories = cats_ok / len(gold_cats) if gold_cats else 1.0

    # events
    gold_events = expected.get("events", [])
    used: set[int] = set()
    matched = 0
    right_conf, wrong_conf = [], []
    for g in gold_events:
        hit = None
        for i, e in enumerate(ex.events):
            if i in used or e.date.value[:10] != g["date"] or e.type.value not in g["types"] or not _keywords_match(g["keywords"], e.title.value):
                continue
            hit = i
            break
        if hit is None:
            misses.append(f"event {g['keywords']} on {g['date']}: not found")
            title_only = [e for e in ex.events if _keywords_match(g["keywords"], e.title.value)]
            wrong_conf += [e.date.confidence for e in title_only if e.date.value[:10] != g["date"]]
        else:
            used.add(hit)
            matched += 1
            right_conf.append(ex.events[hit].date.confidence)
    precision = matched / len(ex.events) if ex.events else (1.0 if not gold_events else 0.0)
    recall = matched / len(gold_events) if gold_events else 1.0
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    for i, e in enumerate(ex.events):
        if i not in used:
            misses.append(f"extra event: {e.title.value!r} on {e.date.value}")

    # anomalies
    found_codes = {a.code for a in check(ex)[0]}
    want = set(expected.get("anomalies", []))
    anomalies = len(want & found_codes) / len(want) if want else 1.0
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731
    return CaseScore(
        name="", course=round(course, 3), categories=round(categories, 3), precision=round(precision, 3), recall=round(recall, 3),
        f1=round(f1, 3), anomalies=round(anomalies, 3), unexpected_anomalies=sorted(found_codes - want),
        conf_right=mean(right_conf), conf_wrong=mean(wrong_conf), misses=misses,
    )


def run(live: bool = False, record: bool = False, data_dir: Path = DATA_DIR) -> list[CaseScore]:
    from .extraction import SYSTEM_PROMPT  # noqa: F401  (imported so --live uses the production prompt)
    from .extraction import extract_syllabus
    from .provider import get_provider

    out = []
    for case in load_cases(data_dir):
        if live:
            res = extract_syllabus(case.text, None, REFERENCE_DATE, "", check_syllabus=True, provider=get_provider())
            ex = res.extraction
            if record and res.raw:
                (data_dir / "recorded").mkdir(exist_ok=True)
                (data_dir / "recorded" / f"{case.name}.json").write_text(json.dumps(res.raw["data"], indent=2), encoding="utf-8")
        else:
            if case.recorded is None:
                continue
            ex = Extraction.model_validate(case.recorded)
        s = score(ex, case.expected)
        s.name = case.name
        out.append(s)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", action="store_true", help="call the AI provider instead of using recordings")
    ap.add_argument("--record", action="store_true", help="with --live: save the answers as recordings")
    ap.add_argument("--verbose", "-v", action="store_true", help="list every miss")
    a = ap.parse_args(argv)
    scores = run(live=a.live, record=a.record)
    if not scores:
        print("No cases to score (no recordings yet? run with --live --record).")
        return 1
    print(f"{'case':<10} {'course':>7} {'cats':>6} {'P':>6} {'R':>6} {'F1':>6} {'anom':>6} {'conf ok/bad':>12}")
    for s in scores:
        cal = f"{s.conf_right}/{s.conf_wrong}"
        print(f"{s.name:<10} {s.course:>7.2f} {s.categories:>6.2f} {s.precision:>6.2f} {s.recall:>6.2f} {s.f1:>6.2f} {s.anomalies:>6.2f} {cal:>12}")
        if a.verbose:
            for m in s.misses + [f"unexpected anomaly: {u}" for u in s.unexpected_anomalies]:
                print(f"    - {m}")
    n = len(scores)
    avg = {k: round(sum(getattr(s, k) for s in scores) / n, 3) for k in ("course", "categories", "f1", "anomalies")}
    print("mean      ", json.dumps(avg))
    return 0


if __name__ == "__main__":
    sys.exit(main())

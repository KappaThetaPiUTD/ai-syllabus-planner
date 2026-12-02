"""Anonymous accuracy measurements and the admin dashboard's numbers.

What is stored (table `metrics`): a kind, the model or method, the day, and a few numbers. Never a
user id, course, title, date of a deadline, grade or any text. Everything else on the dashboard is
computed on the fly from existing tables and only leaves this module as totals and averages over
everyone (groups smaller than MIN_GROUP are not shown, so one student can't be singled out).

Loss functions reported (lower is better unless noted):

  Extraction
    recall          share of numbered items the syllabus names ("HW4", "Quiz 3") that ended up
                    extracted, before and after the second pass (higher is better).
    acceptance      share of extracted deadlines the student kept without changing (higher is better).
    log loss        −mean[ y ln p + (1 − y) ln(1 − p) ], p = the AI's confidence for an item,
                    y = 1 if the student kept it unchanged. Punishes confident mistakes hardest.
    Brier score     mean (p − y)².
    ECE             expected calibration error: Σ_bins (n_b / n) · |mean p_b − mean y_b|, 5 bins.
  Pace model        prequential (predict each answer from the earlier ones only)
    log-ratio RMSE  sqrt(mean (ln actual − ln(estimate · multiplier))²), the calibrated model
                    against the uncalibrated baseline (multiplier 1).
  Grade model       prequential, per category: predict each new score from the earlier ones
    MAE (points)    shrunk mean (the forecast's model) against the plain running mean.
  Agent             share of answers that passed the fact guard first time, after one repair, or
                    fell back to an answer built from the data.
  Matcher / changes share of proposals the student accepted (a precision proxy).
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import SessionLocal
from ..models import Event, GradeEntry, Metric, ProposedChange, ReviewItem, Syllabus, TimeLog, User
from ..quant.calibrate import TimeSample, calibrate
from ..quant.config import default_config
from .insights import local_today

log = logging.getLogger(__name__)
MIN_GROUP = 3  # don't show a number computed from fewer than this many students' data
BINS = [(0.0, 0.5), (0.5, 0.7), (0.7, 0.85), (0.85, 0.95), (0.95, 1.01)]


def is_admin(user: User) -> bool:
    allowed = {e.strip().lower() for e in get_settings().admin_emails.split(",") if e.strip()}
    return bool(user.email) and user.email.lower() in allowed


def _clean(data: dict) -> dict:
    """Numbers, booleans and short labels only: nothing that could carry student text."""
    out = {}
    for k, v in (data or {}).items():
        if isinstance(v, bool) or v is None:
            out[k] = v
        elif isinstance(v, (int, float)):
            out[k] = v if math.isfinite(v) else None
        elif isinstance(v, str) and len(v) <= 40:
            out[k] = v
    return out


def record(kind: str, source: str = "", value: float | None = None, db: Session | None = None, **data) -> None:
    """Store one measurement. With `db` it joins the caller's transaction (the caller commits; on
    SQLite a second connection would wait on the caller's write lock); otherwise it uses its own
    short transaction. Never raises."""
    if db is not None:
        db.add(Metric(kind=kind[:40], source=(source or "")[:60], day=local_today(), value=value, data=json.dumps(_clean(data))))
        return
    db = SessionLocal()
    try:
        db.add(Metric(kind=kind[:40], source=(source or "")[:60], day=local_today(), value=value, data=json.dumps(_clean(data))))
        db.commit()
    except Exception as exc:
        db.rollback()
        log.warning("Metric not recorded (%s)", type(exc).__name__)
    finally:
        db.close()


# ---------------------------------------------------------------- loss functions

def classification_losses(pairs: list[tuple[float, int]]) -> dict:
    """pairs of (predicted probability p, outcome y in {0, 1})."""
    if not pairs:
        return {"n": 0}
    eps = 1e-6
    n = len(pairs)
    logloss = -sum(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)) for p, y in pairs) / n
    brier = sum((p - y) ** 2 for p, y in pairs) / n
    bins = []
    ece = 0.0
    for lo, hi in BINS:
        b = [(p, y) for p, y in pairs if lo <= p < hi]
        if not b:
            bins.append({"range": f"{lo:.2f}–{min(hi, 1):.2f}", "n": 0, "confidence": None, "accuracy": None})
            continue
        mp, my = sum(p for p, _ in b) / len(b), sum(y for _, y in b) / len(b)
        ece += len(b) / n * abs(mp - my)
        bins.append({"range": f"{lo:.2f}–{min(hi, 1):.2f}", "n": len(b), "confidence": round(mp, 3), "accuracy": round(my, 3)})
    return {"n": n, "accuracy": round(sum(y for _, y in pairs) / n, 3), "log_loss": round(logloss, 4),
            "brier": round(brier, 4), "ece": round(ece, 4), "bins": bins}


def pace_losses(db: Session) -> dict:
    """Prequential test of quant.calibrate: each answer is predicted from that student's earlier
    answers only, exactly as the app would have predicted it at the time."""
    cfg = default_config()
    by_user: dict[int, list[TimeLog]] = defaultdict(list)
    for t in db.scalars(select(TimeLog).order_by(TimeLog.created_at, TimeLog.id)).all():
        by_user[t.user_id].append(t)
    base, model, abs_pct_base, abs_pct_model = [], [], [], []
    for logs in by_user.values():
        seen: list[TimeSample] = []
        for t in logs:
            s = TimeSample(t.task_type, t.estimated_hours, t.actual_hours)
            if t.estimated_hours > 0 and t.actual_hours > 0:
                m = calibrate(seen, cfg).multipliers().get(t.task_type, 1.0) if seen else 1.0
                x = math.log(t.actual_hours / t.estimated_hours)
                base.append(x ** 2)
                model.append((x - math.log(m)) ** 2)
                abs_pct_base.append(abs(t.estimated_hours - t.actual_hours) / t.actual_hours)
                abs_pct_model.append(abs(t.estimated_hours * m - t.actual_hours) / t.actual_hours)
            seen.append(s)
    students = sum(1 for v in by_user.values() if v)
    if not base or students < MIN_GROUP:
        return {"n": len(base), "students": students, "hidden": bool(base)}
    rb, rm = math.sqrt(sum(base) / len(base)), math.sqrt(sum(model) / len(model))
    return {
        "n": len(base), "students": students,
        "rmse_log_baseline": round(rb, 4), "rmse_log_model": round(rm, 4),
        "typical_error_baseline": round(math.exp(rb), 3), "typical_error_model": round(math.exp(rm), 3),
        "mape_baseline": round(sum(abs_pct_base) / len(abs_pct_base), 4), "mape_model": round(sum(abs_pct_model) / len(abs_pct_model), 4),
        "improvement": round(1 - rm / rb, 4) if rb > 0 else None,
    }


def grade_losses(db: Session) -> dict:
    """Prequential test of the grade model's category mean (quant.forecast): predict each new score
    from the earlier scores in the same category, shrunk toward the prior; baseline = running mean
    (or the prior when there is none)."""
    g = default_config().grades
    groups: dict[tuple[int, int | None], list[float]] = defaultdict(list)
    students: set[int] = set()
    rows = db.scalars(select(GradeEntry).order_by(GradeEntry.created_at, GradeEntry.id)).all()
    errs_model, errs_base = [], []
    for e in rows:
        if e.score is None or e.excused or not e.max_score:
            continue
        y = max(0.0, min(1.5, e.score / e.max_score))
        hist = groups[(e.course_id, e.category_id)]
        n = len(hist)
        shrunk = (g.prior_strength * g.prior_mean + sum(hist)) / (g.prior_strength + n)
        naive = sum(hist) / n if n else g.prior_mean
        errs_model.append(abs(shrunk - y) * 100)
        errs_base.append(abs(naive - y) * 100)
        hist.append(y)
        students.add(e.course.user_id)
    if not errs_model or len(students) < MIN_GROUP:
        return {"n": len(errs_model), "hidden": bool(errs_model)}
    mm, mb = sum(errs_model) / len(errs_model), sum(errs_base) / len(errs_base)
    return {"n": len(errs_model), "mae_points_model": round(mm, 2), "mae_points_baseline": round(mb, 2),
            "improvement": round(1 - mm / mb, 4) if mb > 0 else None}


# ---------------------------------------------------------------- the dashboard

def _metrics(db: Session, kind: str, since: date) -> list[tuple[Metric, dict]]:
    rows = db.scalars(select(Metric).where(Metric.kind == kind, Metric.day >= since).order_by(Metric.day)).all()
    out = []
    for m in rows:
        try:
            out.append((m, json.loads(m.data or "{}")))
        except ValueError:
            out.append((m, {}))
    return out


def _mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def summary(db: Session, days: int = 30) -> dict:
    since = local_today() - timedelta(days=days)

    # --- extraction runs (recorded at processing time)
    runs = [d for _, d in _metrics(db, "extraction", since)]
    fresh = [d for d in runs if not d.get("cached")]
    by_method: dict[str, int] = defaultdict(int)
    for m, _ in _metrics(db, "extraction", since):
        by_method[m.source or "?"] += 1
    extraction_runs = {
        "runs": len(runs), "by_method": dict(by_method),
        "recall_first": _mean([d.get("recall_first") for d in fresh if d.get("anchors")]),
        "recall_final": _mean([d.get("recall_final") for d in fresh if d.get("anchors")]),
        "second_pass_rate": _mean([1.0 if d.get("second_pass") else 0.0 for d in fresh]),
        "second_pass_added": sum(int(d.get("second_pass_added") or 0) for d in fresh),
        "grounded_rate": _mean([d.get("grounded_rate") for d in fresh]),
        "repeats_merged": sum(int(d.get("repeats_merged") or 0) for d in fresh),
        "undated": sum(int(d.get("undated") or 0) for d in runs),
        "anomalies_per_run": _mean([d.get("anomalies") for d in runs]),
        "events_per_run": _mean([d.get("events") for d in runs]),
        "fallback_rate": _mean([1.0 if d.get("fallback") else 0.0 for d in runs]),
        "seconds": _mean([(d.get("ms") or 0) / 1000 for d in fresh if d.get("ms")]),
    }

    # --- calibration of the AI's confidence against what students kept (all confirmed syllabi)
    pairs: list[tuple[float, int]] = []
    q = (select(Event.ai_confidence, Event.confirmed, Event.corrected)
         .join(Syllabus, Event.syllabus_id == Syllabus.id)
         .where(Syllabus.status == "confirmed", Event.ai_confidence.is_not(None), Event.listing == "deadline"))
    for conf, confirmed, corrected in db.execute(q).all():
        pairs.append((float(conf), 1 if confirmed and not corrected else 0))
    for _, d in _metrics(db, "extraction_deleted", since - timedelta(days=3650)):  # deleted after confirming
        if d.get("confidence") is not None:
            pairs.append((float(d["confidence"]), 0))
    calibration = classification_losses(pairs)

    # --- review queue: how often low-confidence values were actually wrong
    review = defaultdict(lambda: defaultdict(int))
    for kind, status in db.execute(select(ReviewItem.kind, ReviewItem.status).where(ReviewItem.status != "pending")).all():
        review[kind][status] += 1

    # --- AI calls
    calls = _metrics(db, "ai_call", since)
    by_model: dict[str, dict] = {}
    for m, d in calls:
        s = by_model.setdefault(m.source or "?", {"calls": 0, "ok": 0, "quota": 0, "ms": []})
        s["calls"] += 1
        s["ok"] += 1 if d.get("ok") else 0
        s["quota"] += 1 if d.get("quota") else 0
        if d.get("ms"):
            s["ms"].append(d["ms"])
    ai_calls = {k: {"calls": v["calls"], "success_rate": round(v["ok"] / v["calls"], 3), "quota_errors": v["quota"],
                    "median_seconds": round(sorted(v["ms"])[len(v["ms"]) // 2] / 1000, 2) if v["ms"] else None}
                for k, v in by_model.items()}

    # --- agent
    agent = [d for _, d in _metrics(db, "agent", since)]
    outcomes: dict[str, int] = defaultdict(int)
    for d in agent:
        outcomes[str(d.get("outcome") or "?")] += 1
    model_answers = [d for d in agent if d.get("outcome") in ("verified", "repaired", "guard_fallback")]
    agent_out = {
        "answers": len(agent), "outcomes": dict(outcomes),
        "guard_pass_first": _mean([1.0 if d["outcome"] == "verified" else 0.0 for d in model_answers]),
        "guard_fallback_rate": _mean([1.0 if d["outcome"] == "guard_fallback" else 0.0 for d in model_answers]),
        "tools_per_answer": _mean([d.get("tools") for d in model_answers]),
        "seconds": _mean([(d.get("ms") or 0) / 1000 for d in agent if d.get("ms")]),
    }

    # --- proposals (Canvas matcher and announcements)
    props: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for source, kind, status, resolution in db.execute(
        select(ProposedChange.source, ProposedChange.kind, ProposedChange.status, ProposedChange.resolution)
    ).all():
        # "keep both" on a suspected duplicate means the matcher was wrong, same as ignoring it.
        if status == "done" and resolution != "keep_both":
            outcome = "accepted"
        elif status in ("ignored", "done"):
            outcome = "rejected"
        else:
            outcome = status  # pending | stale
        props[f"{source}:{kind}"][outcome] += 1
    auto = [d for _, d in _metrics(db, "reconcile", since)]
    changes = {"by_kind": {k: dict(v) for k, v in props.items()}, "auto_merged": sum(int(d.get("merged") or 0) for d in auto)}

    # --- study materials
    mats = [d for _, d in _metrics(db, "materials", since)]
    materials = {"sets": len(mats), "items": sum(int(d.get("made") or 0) for d in mats),
                 "dropped_ungrounded": sum(int(d.get("dropped") or 0) for d in mats)}
    made = materials["items"] + materials["dropped_ungrounded"]
    materials["grounded_rate"] = round(materials["items"] / made, 3) if made else None

    return {
        "days": days,
        "extraction": {"runs": extraction_runs, "calibration": calibration, "review_queue": {k: dict(v) for k, v in review.items()}},
        "pace": pace_losses(db),
        "grades": grade_losses(db),
        "agent": agent_out,
        "ai_calls": ai_calls,
        "changes": changes,
        "materials": materials,
        "volume": {
            "students": db.query(User).count(),
            "syllabi": db.query(Syllabus).count(),
            "deadlines": db.query(Event).count(),
        },
    }

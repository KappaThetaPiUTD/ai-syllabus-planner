"""Small in-memory guard rails that keep the free AI quotas from being burned by one student.

Counts reset at midnight and when the server restarts (Render's free plan restarts often), which is
fine: the point is to stop runaway use, not to bill anybody.
"""
from __future__ import annotations

import threading
import time
from datetime import date

from fastapi import HTTPException

_lock = threading.Lock()
_daily: dict[tuple[str, int, date], int] = {}
_last_hit: dict[str, float] = {}

# When every AI provider answers "quota exhausted", skip AI calls for a while instead of
# waiting on timeouts for every request.
_ai_paused_until = 0.0


def take(kind: str, user_id: int, limit: int, what: str) -> None:
    """Count one use of `kind` today, or raise 429 with a readable message."""
    key = (kind, user_id, date.today())
    with _lock:
        used = _daily.get(key, 0)
        if used >= limit:
            raise HTTPException(429, f"You've hit today's limit of {limit} {what}. It resets at midnight.")
        _daily[key] = used + 1
        if len(_daily) > 10_000:  # drop old days
            today = date.today()
            for k in [k for k in _daily if k[2] != today]:
                del _daily[k]


def cooldown(key: str, seconds: float) -> bool:
    """True if `key` was used less than `seconds` ago (and records this use otherwise)."""
    now = time.monotonic()
    with _lock:
        if now - _last_hit.get(key, -1e9) < seconds:
            return True
        _last_hit[key] = now
        return False


def pause_ai(seconds: float = 300) -> None:
    global _ai_paused_until
    _ai_paused_until = time.monotonic() + seconds


def ai_paused() -> bool:
    return time.monotonic() < _ai_paused_until

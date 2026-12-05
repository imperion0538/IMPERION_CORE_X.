"""Seans yardımcıları (gün içi zamanlama)."""
from __future__ import annotations

from datetime import datetime, timezone

from .config import SESSIONS_UTC


def session_now(now: datetime | None = None) -> str | None:
    now = now or datetime.now(timezone.utc)
    m = now.hour * 60 + now.minute
    for name, ((h1, m1), (h2, m2)) in SESSIONS_UTC.items():
        if h1 * 60 + m1 <= m < h2 * 60 + m2:
            return name
    return None


def in_trade_session(now: datetime | None = None) -> bool:
    return session_now(now) in ("Londra", "New York")

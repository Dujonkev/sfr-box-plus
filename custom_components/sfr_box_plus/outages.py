"""Calculs sur l'historique des coupures internet (sans dépendance réseau)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

# Coupures gardées pour l'historique et le calcul de disponibilité.
MAX_HISTORY = 50
AVAILABILITY_DAYS = 7


def _interval(outage: dict[str, Any], now: datetime) -> tuple[datetime, datetime] | None:
    start = dt_util.parse_datetime(str(outage.get("start") or ""))
    if start is None:
        return None
    if outage.get("ongoing"):
        return start, now
    return start, start + timedelta(seconds=outage.get("duration") or 0)


def availability(
    stats: dict[str, Any] | None, now: datetime, days: int = AVAILABILITY_DAYS
) -> float | None:
    """Pourcentage du temps avec internet, sur `days` jours ou depuis le début du suivi."""
    if not stats or not stats.get("since"):
        return None
    since = dt_util.parse_datetime(stats["since"])
    if since is None:
        return None
    window_start = max(since, now - timedelta(days=days))
    window = (now - window_start).total_seconds()
    if window <= 0:
        return None
    down = 0.0
    for outage in stats.get("history", []):
        if (interval := _interval(outage, now)) is None:
            continue
        start, end = max(interval[0], window_start), min(interval[1], now)
        down += max(0.0, (end - start).total_seconds())
    return round(max(0.0, 100.0 * (1 - down / window)), 2)

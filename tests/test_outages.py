"""Disponibilité d'internet calculée sur l'historique des coupures."""

from datetime import UTC, datetime, timedelta

from custom_components.sfr_box_plus.outages import availability

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)


def _ago(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat()


def test_no_tracking_yet() -> None:
    assert availability(None, NOW) is None
    assert availability({"history": []}, NOW) is None


def test_outage_reduces_availability() -> None:
    stats = {"since": _ago(hours=10), "history": [{"start": _ago(hours=5), "duration": 3600}]}
    assert availability(stats, NOW) == 90.0


def test_ongoing_and_old_outages() -> None:
    stats = {
        "since": _ago(days=30),
        "history": [
            {"start": _ago(hours=16.8), "ongoing": True},
            {"start": _ago(days=20), "duration": 86400},
        ],
    }
    assert availability(stats, NOW) == 90.0

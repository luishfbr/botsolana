from datetime import UTC, datetime, timedelta

import pytest

from botsolana.collector.windows import (
    active_window,
    detection_end,
    entries_allowed,
    next_detection_start,
    window_days_in_month,
)
from botsolana.core.config import CollectionWindow, WindowRulesConfig

START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 11, 11, tzinfo=UTC)
WINDOWS = (
    CollectionWindow(start=START, end=END),
    CollectionWindow(
        start=datetime(2026, 12, 1, tzinfo=UTC), end=datetime(2026, 12, 8, tzinfo=UTC)
    ),
)
RULES = WindowRulesConfig(stop_detection_before_end_hours=48, stop_entries_before_end_hours=6)


@pytest.mark.parametrize(
    ("now", "inside"),
    [
        (START - timedelta(seconds=1), False),
        (START, True),
        (END - timedelta(seconds=1), True),
        (END, False),  # fim exclusivo
    ],
)
def test_active_window_bounds(now: datetime, inside: bool) -> None:
    assert (active_window(WINDOWS, now) is not None) is inside


def test_detection_stops_48h_before_end() -> None:
    cutoff = END - timedelta(hours=48)
    assert detection_end(WINDOWS, RULES, START) == cutoff
    assert detection_end(WINDOWS, RULES, cutoff - timedelta(seconds=1)) == cutoff
    assert detection_end(WINDOWS, RULES, cutoff) is None  # janela ainda ativa, detecção não
    assert active_window(WINDOWS, cutoff) is not None
    assert detection_end(WINDOWS, RULES, START - timedelta(days=1)) is None


def test_next_detection_start() -> None:
    assert next_detection_start(WINDOWS, RULES, START - timedelta(days=1)) == START
    assert next_detection_start(WINDOWS, RULES, START) == WINDOWS[1].start
    assert next_detection_start(WINDOWS, RULES, datetime(2027, 1, 1, tzinfo=UTC)) is None


def test_entries_blocked_in_last_hours_and_outside() -> None:
    assert entries_allowed(WINDOWS, RULES, START)
    assert entries_allowed(WINDOWS, RULES, END - timedelta(hours=6, seconds=1))
    assert not entries_allowed(WINDOWS, RULES, END - timedelta(hours=6))
    assert not entries_allowed(WINDOWS, RULES, END + timedelta(days=1))


def test_window_days_in_month() -> None:
    assert window_days_in_month(WINDOWS, datetime(2026, 11, 20, tzinfo=UTC)) == 10
    assert window_days_in_month(WINDOWS, datetime(2026, 12, 31, tzinfo=UTC)) == 7
    assert window_days_in_month(WINDOWS, datetime(2026, 10, 5, tzinfo=UTC)) == 0


def test_window_crossing_months_is_split() -> None:
    crossing = (
        CollectionWindow(
            start=datetime(2026, 12, 28, 12, tzinfo=UTC), end=datetime(2027, 1, 3, tzinfo=UTC)
        ),
    )
    assert window_days_in_month(crossing, datetime(2026, 12, 30, tzinfo=UTC)) == 4  # 3,5 dias
    assert window_days_in_month(crossing, datetime(2027, 1, 1, tzinfo=UTC)) == 2

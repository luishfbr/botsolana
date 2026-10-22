from datetime import UTC, date, datetime, timedelta

import pytest

from botsolana.collector.windows import (
    active_window,
    billing_cycle,
    detection_end,
    entries_allowed,
    next_detection_start,
    window_days_in_cycle,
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


def test_window_days_in_calendar_month_cycle() -> None:
    # cycle_day = 1: o ciclo é o mês do calendário.
    assert window_days_in_cycle(WINDOWS, datetime(2026, 11, 20, tzinfo=UTC), 1) == 10
    assert window_days_in_cycle(WINDOWS, datetime(2026, 12, 31, tzinfo=UTC), 1) == 7
    assert window_days_in_cycle(WINDOWS, datetime(2026, 10, 5, tzinfo=UTC), 1) == 0


def test_window_crossing_cycles_is_split() -> None:
    crossing = (
        CollectionWindow(
            start=datetime(2026, 12, 28, 12, tzinfo=UTC), end=datetime(2027, 1, 3, tzinfo=UTC)
        ),
    )
    assert window_days_in_cycle(crossing, datetime(2026, 12, 30, tzinfo=UTC), 1) == 4  # 3,5 dias
    assert window_days_in_cycle(crossing, datetime(2027, 1, 1, tzinfo=UTC), 1) == 2


@pytest.mark.parametrize(
    ("moment", "start", "end"),
    [
        (datetime(2026, 10, 21, 12, tzinfo=UTC), date(2026, 10, 20), date(2026, 11, 20)),
        (datetime(2026, 11, 19, 23, tzinfo=UTC), date(2026, 10, 20), date(2026, 11, 20)),
        (datetime(2026, 11, 20, tzinfo=UTC), date(2026, 11, 20), date(2026, 12, 20)),
        (datetime(2026, 12, 25, tzinfo=UTC), date(2026, 12, 20), date(2027, 1, 20)),
        (datetime(2027, 1, 5, tzinfo=UTC), date(2026, 12, 20), date(2027, 1, 20)),
    ],
)
def test_billing_cycle_renews_on_the_cycle_day(moment: datetime, start: date, end: date) -> None:
    def midnight(d: date) -> datetime:
        return datetime(d.year, d.month, d.day, tzinfo=UTC)

    assert billing_cycle(moment, 20) == (midnight(start), midnight(end))


def test_windows_in_the_same_cycle_share_the_credits() -> None:
    """Caso real: com renovação no dia 20, uma janela em 1/11 sairia do saldo de 21/10."""
    october = CollectionWindow(
        start=datetime(2026, 10, 21, tzinfo=UTC), end=datetime(2026, 10, 27, tzinfo=UTC)
    )
    early_november = CollectionWindow(
        start=datetime(2026, 11, 1, tzinfo=UTC), end=datetime(2026, 11, 9, tzinfo=UTC)
    )
    after_renewal = CollectionWindow(
        start=datetime(2026, 11, 21, tzinfo=UTC), end=datetime(2026, 11, 29, tzinfo=UTC)
    )
    at = datetime(2026, 11, 2, tzinfo=UTC)
    assert window_days_in_cycle((october, early_november), at, 20) == 14  # mesmo ciclo
    assert window_days_in_cycle((october, after_renewal), at, 20) == 6
    assert (
        window_days_in_cycle((october, after_renewal), datetime(2026, 11, 22, tzinfo=UTC), 20) == 8
    )

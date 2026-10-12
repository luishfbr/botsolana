from datetime import UTC, datetime, timedelta, timezone

import pytest

from botsolana.core.clock import (
    FrozenClock,
    NaiveDatetimeError,
    SystemClock,
    ensure_utc,
    next_local_midnight,
    to_local,
)


def test_system_clock_is_utc_aware() -> None:
    assert SystemClock().now().tzinfo is UTC


def test_ensure_utc_rejects_naive() -> None:
    with pytest.raises(NaiveDatetimeError):
        ensure_utc(datetime(2026, 10, 12, 12, 0))  # noqa: DTZ001


def test_ensure_utc_converts_offsets() -> None:
    brt = timezone(timedelta(hours=-3))
    assert ensure_utc(datetime(2026, 10, 12, 9, 0, tzinfo=brt)) == datetime(
        2026, 10, 12, 12, 0, tzinfo=UTC
    )


def test_to_local_brasilia() -> None:
    local = to_local(datetime(2026, 10, 12, 2, 30, tzinfo=UTC))
    assert (local.day, local.hour) == (11, 23)


def test_next_local_midnight_returns_utc() -> None:
    # 22:00 em Brasília (01:00 UTC do dia 13) -> pausa até 00:00 de 13/10 em Brasília = 03:00 UTC
    moment = datetime(2026, 10, 13, 1, 0, tzinfo=UTC)
    assert next_local_midnight(moment) == datetime(2026, 10, 13, 3, 0, tzinfo=UTC)


def test_frozen_clock_advances() -> None:
    clock = FrozenClock(datetime(2026, 10, 12, tzinfo=UTC))
    clock.advance(timedelta(hours=6))
    assert clock.now() == datetime(2026, 10, 12, 6, 0, tzinfo=UTC)

from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from sqlalchemy.exc import OperationalError

from botsolana.collector.gaps import REASON_SUSPENDED, SuspendWatcher
from botsolana.collector.repository import CollectorRepository
from botsolana.core.clock import FrozenClock

T0 = datetime(2026, 10, 21, 14, 49, tzinfo=UTC)
COMPONENTS = ("detector", "market_data", "onchain_data")


class Repo:
    def __init__(self, fail: bool = False) -> None:
        self.gaps: list[tuple[str, datetime, datetime, str]] = []
        self.fail = fail

    async def record_gap(
        self, component: str, started_at: datetime, ended_at: datetime, reason: str
    ) -> None:
        if self.fail:
            raise OperationalError("INSERT", {}, Exception("banco fora"))
        self.gaps.append((component, started_at, ended_at, reason))


def _watcher(repo: Repo, clock: FrozenClock) -> SuspendWatcher:
    return SuspendWatcher(
        cast(CollectorRepository, repo),
        clock,
        COMPONENTS,
        interval=timedelta(seconds=30),
        threshold=timedelta(seconds=90),
    )


async def test_normal_ticks_record_nothing() -> None:
    clock, repo = FrozenClock(T0), Repo()
    watcher = _watcher(repo, clock)
    for _ in range(5):
        assert not await watcher.check()
        clock.advance(timedelta(seconds=31))
    assert repo.gaps == []


async def test_clock_jump_records_closed_gap_in_every_component() -> None:
    clock, repo = FrozenClock(T0), Repo()
    watcher = _watcher(repo, clock)
    await watcher.check()
    clock.advance(timedelta(hours=1, minutes=54))  # Mac dormiu

    assert await watcher.check()

    woke = T0 + timedelta(hours=1, minutes=54)
    assert repo.gaps == [(c, T0, woke, REASON_SUSPENDED) for c in COMPONENTS]
    clock.advance(timedelta(seconds=30))
    assert not await watcher.check()  # volta ao normal


async def test_jump_just_under_the_threshold_is_ignored() -> None:
    clock, repo = FrozenClock(T0), Repo()
    watcher = _watcher(repo, clock)
    await watcher.check()
    clock.advance(timedelta(seconds=90))
    assert not await watcher.check()


async def test_database_failure_does_not_stop_the_watcher() -> None:
    clock, repo = FrozenClock(T0), Repo(fail=True)
    sleeps: list[float] = []

    class StopLoopError(Exception):
        pass

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise StopLoopError
        clock.advance(timedelta(hours=1))

    watcher = SuspendWatcher(
        cast(CollectorRepository, repo),
        clock,
        COMPONENTS,
        interval=timedelta(seconds=30),
        threshold=timedelta(seconds=90),
        sleep=sleep,
    )
    with pytest.raises(StopLoopError):
        await watcher.run()
    assert sleeps == [30.0, 30.0]

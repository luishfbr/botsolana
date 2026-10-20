import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError

from botsolana.collector.heartbeat import (
    ServiceIdentity,
    UsageMeter,
    beat_once,
    write_db_heartbeats,
)
from botsolana.core.clock import FrozenClock

T0 = datetime(2026, 10, 20, 23, 59, 50, tzinfo=UTC)
SERVICE = ServiceIdentity("collector", "0.0.1", started_at=T0)


class Counter:
    def __init__(self) -> None:
        self.credits_spent = 0
        self.requests_made = 0

    def use(self, credits: int) -> None:
        self.credits_spent += credits
        self.requests_made += 1


class Store:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.beats: list[datetime] = []
        self.usage: list[tuple[str, date, int, int]] = []

    async def beat(
        self, service: str, *, now: datetime, started_at: datetime, version: str
    ) -> None:
        if self.fail:
            raise OperationalError("UPDATE", {}, Exception("banco fora"))
        self.beats.append(now)

    async def add_provider_usage(
        self, provider: str, day: date, *, credits: int, requests: int, now: datetime
    ) -> None:
        self.usage.append((provider, day, credits, requests))


async def test_only_pending_usage_is_written() -> None:
    counter, store, clock = Counter(), Store(), FrozenClock(T0)
    meter = UsageMeter("helius", counter)
    counter.use(10)
    counter.use(1)
    await beat_once(store, clock, SERVICE, [meter])
    await beat_once(store, clock, SERVICE, [meter])  # nada novo: não grava uso
    counter.use(100)
    clock.advance(timedelta(seconds=30))  # virou o dia em UTC
    await beat_once(store, clock, SERVICE, [meter])
    assert store.beats == [T0, T0, T0 + timedelta(seconds=30)]
    assert store.usage == [
        ("helius", date(2026, 10, 20), 11, 2),
        ("helius", date(2026, 10, 21), 100, 1),
    ]


async def test_failed_write_keeps_usage_pending() -> None:
    counter, store, clock = Counter(), Store(fail=True), FrozenClock(T0)
    meter = UsageMeter("helius", counter)
    counter.use(10)
    with pytest.raises(OperationalError):
        await beat_once(store, clock, SERVICE, [meter])
    assert meter.pending() == (10, 1)
    store.fail = False
    await beat_once(store, clock, SERVICE, [meter])
    assert meter.pending() == (0, 0)
    assert store.usage == [("helius", date(2026, 10, 20), 10, 1)]


async def test_loop_survives_database_errors() -> None:
    store = Store(fail=True)
    task = asyncio.create_task(
        write_db_heartbeats(store, FrozenClock(T0), SERVICE, [], interval=0.01)
    )
    await asyncio.sleep(0.05)
    assert not task.done()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

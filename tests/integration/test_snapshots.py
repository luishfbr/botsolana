"""Agendador de snapshots contra o banco real, com provedores simulados."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from botsolana.collector.gaps import GapTracker
from botsolana.collector.repository import CollectorRepository
from botsolana.collector.snapshots import SnapshotScheduler
from botsolana.core.clock import FrozenClock
from botsolana.core.config import load_config
from botsolana.providers.base import MarketSnapshot, MigrationEvent
from botsolana.providers.http import ProviderError

T0 = datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
ALIVE = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
RUGGED = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"
UNLISTED = "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R"
POOL = "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj"
CONFIG = load_config(Path(__file__).resolve().parents[2] / "config" / "config.yaml").collector
TRUNCATE = text(
    "TRUNCATE botsolana.collector_gaps, botsolana.token_snapshots, botsolana.tokens"
    " RESTART IDENTITY CASCADE"
)


def _snap(mint: str, liquidity: str) -> MarketSnapshot:
    return MarketSnapshot(
        mint=mint,
        pair_address=POOL,
        dex_id="pumpswap",
        name="Meme",
        symbol="MEME",
        price_sol=Decimal("0.000002"),
        liquidity_sol=Decimal(liquidity),
        pool_sol=Decimal(liquidity) / 2,
        market_cap_sol=Decimal(2000),
        volume_5m_sol=None,
        volume_1h_sol=None,
        volume_24h_sol=None,
    )


class FakeMarket:
    max_batch = 2

    def __init__(self) -> None:
        self.fail = False
        self.calls: list[list[str]] = []
        self.data = {ALIVE: _snap(ALIVE, "200"), RUGGED: _snap(RUGGED, "0")}

    async def fetch(self, mints: Sequence[str]) -> dict[str, MarketSnapshot]:
        self.calls.append(list(mints))
        if self.fail:
            raise ProviderError("dexscreener: HTTP 503")
        return {m: self.data[m] for m in mints if m in self.data}


class FakeRates:
    async def sol_brl(self) -> Decimal:
        return Decimal("850.00")


@pytest.fixture
async def admin(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(make_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(TRUNCATE)
    yield engine
    async with engine.begin() as conn:
        await conn.execute(TRUNCATE)
    await engine.dispose()


@pytest.fixture
async def setup(
    admin: AsyncEngine, database_url: str
) -> AsyncIterator[tuple[SnapshotScheduler, FakeMarket, FrozenClock]]:
    async with admin.connect() as conn:
        has_role = (
            await conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname='botsolana_collector'"))
        ).first() is not None
    args = {"server_settings": {"role": "botsolana_collector"}} if has_role else {}
    engine = create_async_engine(make_url(database_url), connect_args=args)
    repo = CollectorRepository(engine)
    for mint in (ALIVE, RUGGED, UNLISTED):
        await repo.insert_migrated_token(MigrationEvent(mint=mint), source="t", detected_at=T0)
    clock = FrozenClock(T0 + timedelta(minutes=1))
    market = FakeMarket()
    scheduler = SnapshotScheduler(
        market,
        FakeRates(),
        repo,
        GapTracker(repo, clock, "market_data"),
        CONFIG,
        clock_now=clock.now,
        source_name="fake",
    )
    yield scheduler, market, clock
    await engine.dispose()


async def _scalar(admin: AsyncEngine, sql: str, **params: object) -> object:
    async with admin.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar()


async def test_tick_writes_snapshots_marks_dead_and_fills_token_info(
    setup: tuple[SnapshotScheduler, FakeMarket, FrozenClock], admin: AsyncEngine
) -> None:
    scheduler, market, _ = setup
    assert await scheduler.tick() == 3
    assert [len(c) for c in market.calls] == [2, 1]  # lotes de no máximo 2

    rows = await _scalar(admin, "SELECT count(*) FROM botsolana.token_snapshots")
    assert rows == 3
    # Token sem par no provedor também é registrado (com valores nulos).
    assert (
        await _scalar(
            admin,
            "SELECT price_sol IS NULL FROM botsolana.token_snapshots WHERE mint = :m",
            m=UNLISTED,
        )
        is True
    )
    assert await _scalar(
        admin, "SELECT sol_brl_rate FROM botsolana.token_snapshots WHERE mint = :m", m=ALIVE
    ) == Decimal("850.00000000")
    assert await _scalar(
        admin, "SELECT pool_sol FROM botsolana.token_snapshots WHERE mint = :m", m=ALIVE
    ) == Decimal(100)
    assert await _scalar(
        admin, "SELECT dead_at IS NOT NULL FROM botsolana.tokens WHERE mint = :m", m=RUGGED
    )
    assert (
        await _scalar(admin, "SELECT pool_address FROM botsolana.tokens WHERE mint = :m", m=ALIVE)
        == POOL
    )


async def test_respects_frequency_and_stops_tracking_dead_tokens(
    setup: tuple[SnapshotScheduler, FakeMarket, FrozenClock],
) -> None:
    scheduler, market, clock = setup
    await scheduler.tick()
    clock.advance(timedelta(seconds=20))
    assert await scheduler.tick() == 0  # ninguém devido ainda
    clock.advance(timedelta(seconds=40))
    assert await scheduler.tick() == 2  # o token morto não é mais consultado
    assert RUGGED not in market.calls[-1]


async def test_provider_outage_opens_and_closes_gap(
    setup: tuple[SnapshotScheduler, FakeMarket, FrozenClock], admin: AsyncEngine
) -> None:
    scheduler, market, clock = setup
    market.fail = True
    assert await scheduler.tick() == 0
    assert (
        await _scalar(admin, "SELECT count(*) FROM botsolana.collector_gaps WHERE ended_at IS NULL")
        == 1
    )

    clock.advance(timedelta(minutes=2))
    market.fail = False
    assert await scheduler.tick() == 3
    assert (
        await _scalar(admin, "SELECT count(*) FROM botsolana.collector_gaps WHERE ended_at IS NULL")
        == 0
    )

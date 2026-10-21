"""Dados on-chain e janelas de coleta contra o banco real (ADR 0006)."""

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
from botsolana.collector.onchain import CreditBudget, OnchainEnricher
from botsolana.collector.repository import CollectorRepository
from botsolana.collector.snapshots import SnapshotScheduler
from botsolana.collector.windows import REASON_PLANNED_PAUSE
from botsolana.core.clock import FrozenClock
from botsolana.core.config import CollectionWindow, load_config
from botsolana.providers.base import (
    MarketSnapshot,
    MigrationEvent,
    MintInfo,
    TokenAccountBalance,
)

CONFIG = load_config(Path(__file__).resolve().parents[2] / "config" / "config.yaml")
START = datetime(2026, 11, 1, tzinfo=UTC)
WINDOWS = (CollectionWindow(start=START, end=START + timedelta(days=10)),)
MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
POOL = "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj"
VAULT = "58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2"
WHALE_ACCOUNT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WHALE = "So11111111111111111111111111111111111111112"
FREEZER = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
TRUNCATE = text(
    "TRUNCATE botsolana.collector_gaps, botsolana.token_snapshots, botsolana.tokens"
    " RESTART IDENTITY CASCADE"
)


class FakeMarket:
    max_batch = 30

    async def fetch(self, mints: Sequence[str]) -> dict[str, MarketSnapshot]:
        return {
            m: MarketSnapshot(
                mint=m,
                pair_address=POOL,
                dex_id="pumpswap",
                price_sol=Decimal("0.000002"),
                liquidity_sol=Decimal(200),
                pool_sol=Decimal(85),
                market_cap_sol=Decimal(2000),
                volume_5m_sol=None,
                volume_1h_sol=None,
                volume_24h_sol=None,
            )
            for m in mints
        }


class FakeRates:
    async def sol_brl(self) -> Decimal:
        return Decimal("850.00")


class FakeHelius:
    def __init__(self) -> None:
        self.credits_spent = 0

    async def mint_info(self, mint: str) -> MintInfo | None:
        self.credits_spent += 1
        return MintInfo(
            mint=mint, decimals=6, supply=1_000_000, mint_authority=None, freeze_authority=FREEZER
        )

    async def largest_accounts(self, mint: str) -> list[TokenAccountBalance]:
        self.credits_spent += 1
        return [
            TokenAccountBalance(address=VAULT, amount=700_000),
            TokenAccountBalance(address=WHALE_ACCOUNT, amount=120_000),
        ]

    async def owners(self, accounts: Sequence[str]) -> dict[str, str]:
        self.credits_spent += 1
        return {VAULT: POOL, WHALE_ACCOUNT: WHALE}

    async def holder_count(self, mint: str) -> int | None:
        self.credits_spent += 10
        return 42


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
async def repo(admin: AsyncEngine, database_url: str) -> AsyncIterator[CollectorRepository]:
    # Roda com o papel real do coletor, para provar que as permissões bastam.
    args = {"server_settings": {"role": "botsolana_collector"}}
    engine = create_async_engine(make_url(database_url), connect_args=args)
    yield CollectorRepository(engine)
    await engine.dispose()


def _scheduler(
    repo: CollectorRepository, clock: FrozenClock
) -> tuple[SnapshotScheduler, FakeHelius]:
    helius = FakeHelius()
    enricher = OnchainEnricher(
        source=helius,
        budget=CreditBudget(CONFIG.providers.helius, WINDOWS, spent_today=0, now=clock.now()),
        config=CONFIG.collector.onchain,
        windows=WINDOWS,
        gaps=GapTracker(repo, clock, "onchain_data"),
        tick_seconds=CONFIG.collector.snapshot_tick_seconds,
        clock_now=clock.now,
    )
    scheduler = SnapshotScheduler(
        FakeMarket(),
        FakeRates(),
        repo,
        GapTracker(repo, clock, "market_data"),
        CONFIG.collector,
        clock_now=clock.now,
        source_name="fake",
        onchain=enricher,
    )
    return scheduler, helius


async def _row(admin: AsyncEngine, sql: str) -> tuple[object, ...]:
    async with admin.connect() as conn:
        return tuple((await conn.execute(text(sql))).one())


async def test_tick_in_window_writes_holders_and_authorities(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    await repo.insert_migrated_token(MigrationEvent(mint=MINT), source="t", detected_at=START)
    clock = FrozenClock(START + timedelta(minutes=1))
    scheduler, _ = _scheduler(repo, clock)

    assert await scheduler.tick() == 1

    holders, top10, top, source = await _row(
        admin,
        "SELECT holders, top10_pct_adjusted, top_holders, source FROM botsolana.token_snapshots",
    )
    assert holders == 42
    assert top10 == Decimal("12.0000")  # o vault do pool não conta
    assert isinstance(top, list)
    assert top[0]["excluded"] == "pool do token"
    assert source == "fake+helius"
    mint_auth, freeze_auth, checked = await _row(
        admin,
        "SELECT mint_authority, freeze_authority, authorities_checked_at FROM botsolana.tokens",
    )
    assert (mint_auth, freeze_auth) == (None, FREEZER)
    assert checked is not None

    tracked = (await repo.alive_tokens())[0]
    assert tracked.last_onchain_at == clock.now()
    assert tracked.holder_counts == 1
    assert await repo.onchain_snapshots_since(START) == (1, 1)


async def test_outside_window_only_market_data_and_planned_pause(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    after = WINDOWS[0].end + timedelta(hours=1)
    await repo.insert_migrated_token(
        MigrationEvent(mint=MINT), source="t", detected_at=after - timedelta(minutes=5)
    )
    clock = FrozenClock(after)
    scheduler, helius = _scheduler(repo, clock)

    assert await scheduler.tick() == 1
    assert helius.credits_spent == 0
    holders, top = await _row(admin, "SELECT holders, top_holders FROM botsolana.token_snapshots")
    assert (holders, top) == (None, None)
    assert await repo.open_gap_reason("onchain_data") == REASON_PLANNED_PAUSE


async def test_planned_pause_replaces_failure_gap_and_closes_on_reconnect(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    clock = FrozenClock(START)
    gaps = GapTracker(repo, clock, "detector")
    await gaps.on_disconnected("queda")

    clock.advance(timedelta(minutes=10))
    await gaps.on_planned_pause()
    await gaps.on_planned_pause()  # idempotente

    clock.advance(timedelta(days=1))
    await gaps.on_connected()

    async with admin.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT reason, started_at, ended_at FROM botsolana.collector_gaps ORDER BY id"
                )
            )
        ).all()
    assert [r[0] for r in rows] == ["queda", REASON_PLANNED_PAUSE]
    assert rows[0][2] == rows[1][1] == START + timedelta(minutes=10)
    assert rows[1][2] == START + timedelta(days=1, minutes=10)

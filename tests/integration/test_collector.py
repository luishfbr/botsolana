"""Coletor contra o banco real, com as permissões do papel botsolana_collector."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from botsolana.collector.detector import MigrationDetector
from botsolana.collector.gaps import (
    REASON_SHUTDOWN,
    REASON_SUSPENDED,
    REASON_UNEXPECTED,
    GapTracker,
)
from botsolana.collector.repository import CollectorRepository
from botsolana.core.clock import FrozenClock
from botsolana.providers.base import MigrationEvent, TokenDelta, WalletTransactionData

T0 = datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
MINT_A = "So11111111111111111111111111111111111111112"
MINT_B = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
COMPONENT = "detector"


@pytest.fixture
async def admin(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(make_url(database_url))

    async def truncate() -> None:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE botsolana.collector_gaps, botsolana.token_snapshots,"
                    " botsolana.tokens, botsolana.service_heartbeats,"
                    " botsolana.provider_usage, botsolana.wallet_transactions"
                    " RESTART IDENTITY CASCADE"
                )
            )

    # Estes testes fazem commit de verdade: limpa antes e depois para não afetar os outros.
    await truncate()
    yield engine
    await truncate()
    await engine.dispose()


@pytest.fixture
async def repo(admin: AsyncEngine, database_url: str) -> AsyncIterator[CollectorRepository]:
    """Repositório conectado COM o papel do coletor, quando ele existe no banco."""
    async with admin.connect() as conn:
        has_role = (
            await conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'botsolana_collector'"))
        ).first() is not None
    connect_args = {"server_settings": {"role": "botsolana_collector"}} if has_role else {}
    engine = create_async_engine(make_url(database_url), connect_args=connect_args)
    yield CollectorRepository(engine)
    await engine.dispose()


async def _gaps(admin: AsyncEngine) -> list[tuple[datetime, datetime | None, str]]:
    async with admin.connect() as conn:
        rows = await conn.execute(
            text("SELECT started_at, ended_at, reason FROM botsolana.collector_gaps ORDER BY id")
        )
        return [(r[0], r[1], r[2]) for r in rows]


async def test_token_insert_is_idempotent(repo: CollectorRepository, admin: AsyncEngine) -> None:
    event = MigrationEvent(mint=MINT_A)
    assert await repo.insert_migrated_token(event, source="test", detected_at=T0)
    assert not await repo.insert_migrated_token(event, source="test", detected_at=T0)
    async with admin.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT decimals, launch_platform, source FROM botsolana.tokens")
            )
        ).one()
    assert tuple(row) == (6, "pump.fun", "test")


async def test_gap_open_close_cycle(repo: CollectorRepository, admin: AsyncEngine) -> None:
    clock = FrozenClock(T0)
    tracker = GapTracker(repo, clock, COMPONENT)

    await tracker.on_disconnected("OSError: refused")
    clock.advance(timedelta(minutes=1))
    await tracker.on_disconnected("OSError: refused")  # segunda queda: mesma lacuna
    clock.advance(timedelta(minutes=4))
    await tracker.on_connected()
    await tracker.on_connected()  # conectar de novo sem lacuna aberta não faz nada

    assert await _gaps(admin) == [(T0, T0 + timedelta(minutes=5), "OSError: refused")]


async def test_record_gap_keeps_an_already_closed_gap(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    await repo.open_gap(COMPONENT, T0, "pumpportal: caiu")  # lacuna aberta não atrapalha
    await repo.record_gap(COMPONENT, T0, T0 + timedelta(hours=2), REASON_SUSPENDED)
    assert await _gaps(admin) == [
        (T0, None, "pumpportal: caiu"),
        (T0, T0 + timedelta(hours=2), REASON_SUSPENDED),
    ]


async def test_unexpected_stop_is_estimated_from_last_activity(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    await repo.insert_migrated_token(MigrationEvent(mint=MINT_A), source="t", detected_at=T0)
    restart = T0 + timedelta(hours=3)
    tracker = GapTracker(repo, FrozenClock(restart), COMPONENT)

    await tracker.reconcile_on_startup()
    await tracker.on_connected()

    assert await _gaps(admin) == [(T0, restart, REASON_UNEXPECTED)]


async def test_clean_shutdown_gap_is_kept_on_restart(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    clock = FrozenClock(T0)
    tracker = GapTracker(repo, clock, COMPONENT)
    await tracker.on_shutdown()

    clock.advance(timedelta(hours=8))
    await tracker.reconcile_on_startup()  # não cria outra lacuna
    await tracker.on_connected()

    assert await _gaps(admin) == [(T0, T0 + timedelta(hours=8), REASON_SHUTDOWN)]


class FakeSource:
    def __init__(self, events: list[MigrationEvent]) -> None:
        self._events = events

    async def events(self) -> AsyncGenerator[MigrationEvent]:
        for event in self._events:
            yield event


async def test_detector_stores_each_new_token_once(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    events = [MigrationEvent(mint=MINT_A), MigrationEvent(mint=MINT_B), MigrationEvent(mint=MINT_A)]
    detector = MigrationDetector(FakeSource(events), repo, FrozenClock(T0), source_name="fake")
    await detector.run()

    async with admin.connect() as conn:
        mints = (await conn.execute(text("SELECT mint FROM botsolana.tokens ORDER BY mint"))).all()
    assert sorted(m[0] for m in mints) == sorted([MINT_A, MINT_B])


async def test_detector_skips_ignored_mints(repo: CollectorRepository, admin: AsyncEngine) -> None:
    events = [MigrationEvent(mint=MINT_A), MigrationEvent(mint=MINT_B)]
    detector = MigrationDetector(
        FakeSource(events), repo, FrozenClock(T0), source_name="fake", ignored={MINT_B: "USDC"}
    )
    await detector.run()

    async with admin.connect() as conn:
        mints = (await conn.execute(text("SELECT mint FROM botsolana.tokens"))).all()
    assert [m[0] for m in mints] == [MINT_A]


async def test_alive_tokens_leaves_out_ignored_mints(repo: CollectorRepository) -> None:
    for mint in (MINT_A, MINT_B):
        await repo.insert_migrated_token(MigrationEvent(mint=mint), source="fake", detected_at=T0)

    assert {t.mint for t in await repo.alive_tokens()} == {MINT_A, MINT_B}
    assert [t.mint for t in await repo.alive_tokens([MINT_B])] == [MINT_A]


async def test_heartbeat_upserts_one_row_per_service(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    await repo.beat("collector", now=T0, started_at=T0, version="0.0.1")
    later = T0 + timedelta(seconds=30)
    await repo.beat("collector", now=later, started_at=T0, version="0.0.1")
    async with admin.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT service, last_beat_at FROM botsolana.service_heartbeats")
            )
        ).all()
    assert [(r.service, r.last_beat_at) for r in rows] == [("collector", later)]


async def test_provider_usage_accumulates_per_day(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    day = T0.date()
    await repo.add_provider_usage("helius", day, credits=10, requests=2, now=T0)
    await repo.add_provider_usage("helius", day, credits=5, requests=1, now=T0)
    await repo.add_provider_usage("helius", day + timedelta(days=1), credits=1, requests=1, now=T0)
    async with admin.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT day, credits, requests FROM botsolana.provider_usage ORDER BY day")
            )
        ).all()
    assert [tuple(r) for r in rows] == [(day, 15, 3), (day + timedelta(days=1), 1, 1)]


def _wallet_tx(signature: str, slot: int) -> WalletTransactionData:
    return WalletTransactionData(
        signature=signature,
        slot=slot,
        block_time=T0,
        succeeded=True,
        fee_sol=Decimal("0.000005"),
        sol_delta=Decimal("-0.010005"),
        token_deltas=(TokenDelta(mint=MINT_B, delta=Decimal("1.5")),),
        raw={"slot": slot},
    )


async def test_wallet_transactions_are_saved_once_with_brl(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    old, new = "4" * 87 + "A", "5" * 87 + "A"
    assert await repo.latest_wallet_signature(MINT_A) is None
    assert await repo.save_wallet_transaction(MINT_A, _wallet_tx(old, 1), sol_brl_rate=Decimal(850))
    assert await repo.save_wallet_transaction(MINT_A, _wallet_tx(new, 2), sol_brl_rate=Decimal(850))
    assert not await repo.save_wallet_transaction(
        MINT_A, _wallet_tx(new, 2), sol_brl_rate=Decimal(850)
    )
    assert await repo.latest_wallet_signature(MINT_A) == new
    async with admin.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT sol_delta_brl, fee_brl, token_deltas FROM botsolana.wallet_transactions"
                    " WHERE signature = :s"
                ),
                {"s": new},
            )
        ).one()
    assert row.sol_delta_brl == Decimal("-8.50")
    assert row.fee_brl == Decimal("0.00")
    assert row.token_deltas == [{"mint": MINT_B, "delta": "1.5"}]


async def test_wallet_raw_with_decimals_is_saved(
    repo: CollectorRepository, admin: AsyncEngine
) -> None:
    # Swaps trazem `uiAmount` com casas decimais; o cliente HTTP lê como Decimal.
    raw = {"meta": {"postTokenBalances": [{"uiTokenAmount": {"uiAmount": Decimal("1234.5678")}}]}}
    tx = _wallet_tx("6" * 87 + "A", 3).model_copy(update={"raw": raw})

    assert await repo.save_wallet_transaction(MINT_A, tx, sol_brl_rate=Decimal(850))
    async with admin.connect() as conn:
        saved = (
            await conn.execute(
                text("SELECT raw FROM botsolana.wallet_transactions WHERE signature = :s"),
                {"s": tx.signature},
            )
        ).scalar_one()
    assert saved["meta"]["postTokenBalances"][0]["uiTokenAmount"]["uiAmount"] == "1234.5678"

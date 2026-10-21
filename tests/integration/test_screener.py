"""Screener contra o banco, conectado com o papel botsolana_screener (ADR 0012)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from botsolana.core.config import load_config
from botsolana.providers.base import TokenRiskReport
from botsolana.screener.repository import ScreenerRepository
from botsolana.screener.service import Screener

CONFIG = load_config(Path(__file__).resolve().parents[2] / "config" / "config.yaml")
NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
YOUNG = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
OLD = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"
DEAD = "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
ROLE = "botsolana_screener"


@pytest.fixture
async def admin(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(make_url(database_url))

    async def truncate() -> None:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE botsolana.tokens, botsolana.service_heartbeats"
                    " RESTART IDENTITY CASCADE"  # leva token_snapshots e screener_results
                )
            )

    await truncate()
    yield engine
    await truncate()
    await engine.dispose()


@pytest.fixture
async def repo(admin: AsyncEngine, database_url: str) -> AsyncIterator[ScreenerRepository]:
    """Repositório conectado COM o papel do screener."""
    async with admin.connect() as conn:
        exists = (
            await conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ROLE})
        ).first() is not None
    if not exists:
        pytest.skip(f"papel {ROLE} não existe neste banco (rode o init do docker/postgres)")
    engine = create_async_engine(
        make_url(database_url), connect_args={"server_settings": {"role": ROLE}}
    )
    yield ScreenerRepository(engine)
    await engine.dispose()


async def _token(admin: AsyncEngine, mint: str, age: timedelta, *, dead: bool = False) -> None:
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO botsolana.tokens (mint, decimals, detected_at, source,"
                " authorities_checked_at, dead_at) VALUES (:m, 6, :d, 'test', :d, :dead)"
            ),
            {"m": mint, "d": NOW - age, "dead": NOW if dead else None},
        )


async def _snapshot(admin: AsyncEngine, mint: str, ago: timedelta, **values: Any) -> int:
    data = {"liquidity_sol": Decimal("20"), "top10_pct_adjusted": Decimal("15"), **values}
    async with admin.begin() as conn:
        result = await conn.execute(
            text(
                "INSERT INTO botsolana.token_snapshots (mint, ts, source, liquidity_sol,"
                " top10_pct_adjusted, holders) VALUES (:m, :ts, 'test', :liq, :top, 100)"
                " RETURNING id"
            ),
            {
                "m": mint,
                "ts": NOW - ago,
                "liq": data["liquidity_sol"],
                "top": data["top10_pct_adjusted"],
            },
        )
        snapshot_id: int = result.scalar_one()
        return snapshot_id


async def test_candidates_are_the_latest_unassessed_snapshot_of_young_tokens(
    repo: ScreenerRepository, admin: AsyncEngine
) -> None:
    await _token(admin, YOUNG, timedelta(minutes=30))
    await _snapshot(admin, YOUNG, timedelta(minutes=2))
    latest = await _snapshot(admin, YOUNG, timedelta(minutes=1), liquidity_sol=Decimal("25"))
    await _token(admin, OLD, timedelta(hours=3))  # passou da idade máxima
    await _snapshot(admin, OLD, timedelta(minutes=1))
    await _token(admin, DEAD, timedelta(minutes=10), dead=True)
    await _snapshot(admin, DEAD, timedelta(minutes=1))
    await _token(admin, USDC, timedelta(minutes=10))  # ignorado (ADR 0009)
    await _snapshot(admin, USDC, timedelta(minutes=1))

    found = await repo.candidates(NOW, timedelta(hours=2), ignored={USDC})

    assert [(c.mint, c.snapshot_id, c.liquidity_sol) for c in found] == [
        (YOUNG, latest, Decimal("25"))
    ]
    assert found[0].authorities_checked_at == NOW - timedelta(minutes=30)


async def test_tick_saves_assessment_once_per_snapshot(
    repo: ScreenerRepository, admin: AsyncEngine
) -> None:
    await _token(admin, YOUNG, timedelta(minutes=30))
    first = await _snapshot(admin, YOUNG, timedelta(minutes=1))

    class Reports:
        async def report(self, mint: str) -> TokenRiskReport:
            return TokenRiskReport(
                mint=mint,
                supply=1_000,
                creator=None,
                creator_balance=0,
                insider_networks=0,
                insider_pct=Decimal(0),
                score_normalised=Decimal(30),
                risks=(),
                rugged=False,
                launchpad="pump_fun",
                mint_authority=None,
                freeze_authority=None,
                total_holders=100,
            )

    screener = Screener(repo, Reports(), CONFIG.screener, clock_now=lambda: NOW)
    assert await screener.tick() == 1
    assert await screener.tick() == 0  # o mesmo snapshot não é avaliado de novo
    assert await repo.approved_before([YOUNG, OLD]) == {YOUNG}

    second = await _snapshot(admin, YOUNG, timedelta(seconds=5), liquidity_sol=Decimal("1"))
    assert await screener.tick() == 1

    async with admin.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT snapshot_id, approved, criteria->'min_liquidity_sol'->>'outcome',"
                    " criteria->'ranking'->>'age_minutes', score"
                    " FROM botsolana.screener_results ORDER BY id"
                )
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        (first, True, "pass", "29", None),
        (second, False, "fail", "29", None),
    ]


async def test_screener_heartbeat(repo: ScreenerRepository, admin: AsyncEngine) -> None:
    await repo.beat("screener", now=NOW, started_at=NOW, version="0.0.1")
    await repo.beat("screener", now=NOW + timedelta(seconds=30), started_at=NOW, version="0.0.1")
    async with admin.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT service, last_beat_at FROM botsolana.service_heartbeats")
            )
        ).one()
    assert tuple(row) == ("screener", NOW + timedelta(seconds=30))

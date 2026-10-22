"""Consultas do painel contra o banco real, com o papel só leitura do painel."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from botsolana.collector.gaps import REASON_SUSPENDED
from botsolana.core.enums import ExitReason, FillSide, TradeMode, TradeStatus
from botsolana.dashboard.queries import DatabaseReader

T0 = datetime(2026, 10, 22, 10, 0, tzinfo=UTC)
MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WALLET = "So11111111111111111111111111111111111111112"
TABLES = (
    "trade_costs, trade_fills, bankroll_events, trades, screener_results, token_snapshots,"
    " tokens, collector_gaps, service_heartbeats, provider_usage, wallet_transactions"
)


@pytest.fixture
async def admin(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(make_url(database_url))
    truncate = text(
        f"TRUNCATE {', '.join('botsolana.' + t.strip() for t in TABLES.split(','))}"
        " RESTART IDENTITY CASCADE"
    )
    async with engine.begin() as conn:
        await conn.execute(truncate)
    yield engine
    async with engine.begin() as conn:
        await conn.execute(truncate)
    await engine.dispose()


@pytest.fixture
async def reader(admin: AsyncEngine, database_url: str) -> AsyncIterator[DatabaseReader]:
    async with admin.connect() as conn:
        has_role = (
            await conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'botsolana_dashboard'"))
        ).first() is not None
    if not has_role:
        pytest.skip("papel botsolana_dashboard não existe neste banco")
    engine = create_async_engine(
        make_url(database_url),
        connect_args={
            "server_settings": {"role": "botsolana_dashboard", "search_path": "botsolana"}
        },
    )
    yield DatabaseReader(engine)
    await engine.dispose()


async def _seed(admin: AsyncEngine) -> None:
    statements = [
        (
            "INSERT INTO botsolana.tokens (mint, symbol, decimals, source, detected_at)"
            " VALUES (:m, 'TST', 6, 'test', :t0)",
            {"m": MINT, "t0": T0},
        ),
        (
            "INSERT INTO botsolana.token_snapshots (mint, ts, source) VALUES (:m, :t, 'test'),"
            " (:m, :t2, 'test')",
            {"m": MINT, "t": T0, "t2": T0 + timedelta(minutes=5)},
        ),
        (
            "INSERT INTO botsolana.collector_gaps (component, started_at, ended_at, reason) VALUES"
            " ('detector', :a, :b, 'queda'), ('onchain_data', :b, :c, 'planned_pause'),"
            " ('market_data', :c, NULL, 'provedor fora')",
            {"a": T0, "b": T0 + timedelta(hours=1), "c": T0 + timedelta(hours=3)},
        ),
        (
            "INSERT INTO botsolana.service_heartbeats (service, last_beat_at, started_at, version)"
            " VALUES ('collector', :t, :t0, '0.0.1')",
            {"t": T0 + timedelta(hours=4), "t0": T0},
        ),
        (
            "INSERT INTO botsolana.provider_usage (provider, day, credits, requests)"
            " VALUES ('helius', :d, 120, 30)",
            {"d": T0.date()},
        ),
        (
            "INSERT INTO botsolana.wallet_transactions (wallet, signature, slot, block_time,"
            " succeeded, fee_sol, sol_delta, token_deltas, sol_brl_rate, sol_delta_brl,"
            " fee_brl, raw)"
            " VALUES (:w, :s, 1, :t, true, 0.000005, -0.010005, '[]', 850, -8.50, 0.00, '{}')",
            {"w": WALLET, "s": "5" * 88, "t": T0},
        ),
        (
            "INSERT INTO botsolana.trades (mode, mint, status, opened_at, closed_at, exit_reason,"
            " entry_reason) VALUES ('paper', :m, 'closed', :t0, :t1, 'time_exit', 'teste')",
            {"m": MINT, "t0": T0, "t1": T0 + timedelta(hours=6)},
        ),
        (
            "INSERT INTO botsolana.trade_fills (trade_id, side, ts, reason, token_amount,"
            " sol_amount, effective_price_sol, sol_brl_rate, brl_amount) VALUES"
            " (1, 'buy', :t0, NULL, 1000, 0.0125, 0.0000125, 800, 10.00),"
            " (1, 'sell', :t1, 'time_exit', 1000, 0.01, 0.00001, 800, 8.00)",
            {"t0": T0, "t1": T0 + timedelta(hours=6)},
        ),
        (
            "INSERT INTO botsolana.trade_costs (trade_id, ts, kind, is_estimate, sol_amount,"
            " sol_brl_rate, brl_amount) VALUES (1, :t0, 'network', true, 0.00001, 800, 0.01)",
            {"t0": T0},
        ),
        (
            "INSERT INTO botsolana.bankroll_events (ts, mode, kind, delta_sol, balance_before_sol,"
            " balance_after_sol, sol_brl_rate, delta_brl, balance_before_brl, balance_after_brl)"
            " VALUES (:t0, 'paper', 'initial', 0.25, 0, 0.25, 800, 200, 0, 200)",
            {"t0": T0},
        ),
    ]
    async with admin.begin() as conn:
        for sql, params in statements:
            await conn.execute(text(sql), params)


async def test_operation_queries(admin: AsyncEngine, reader: DatabaseReader) -> None:
    await _seed(admin)
    beats = await reader.heartbeats()
    assert [(b.service, b.version) for b in beats] == [("collector", "0.0.1")]
    gaps = await reader.gaps()
    assert [g.component for g in gaps.open] == ["market_data"]
    assert len(gaps.recent) == 3
    assert gaps.last_failure_end == T0 + timedelta(hours=1)  # a pausa planejada não conta
    activity = await reader.hourly_activity(T0 - timedelta(hours=1))
    assert [(a.hour, a.snapshots, a.tokens_detected) for a in activity] == [(T0, 2, 1)]
    counts = await reader.token_counts()
    assert (counts.total, counts.alive) == (1, 1)
    usage = await reader.provider_usage("helius", date(2026, 10, 1))
    assert [(u.day, u.credits) for u in usage] == [(T0.date(), 120)]


async def test_wallet_and_trade_queries(admin: AsyncEngine, reader: DatabaseReader) -> None:
    await _seed(admin)
    rows = await reader.wallet_transactions(WALLET, 10)
    assert [(r.sol_delta, r.sol_delta_brl) for r in rows] == [
        (Decimal("-0.010005000"), Decimal("-8.50"))
    ]
    trades = await reader.trades(TradeMode.PAPER)
    assert len(trades) == 1
    t = trades[0]
    assert (t.symbol, t.status, t.exit_reason) == ("TST", TradeStatus.CLOSED, ExitReason.TIME_EXIT)
    assert [f.side for f in t.fills] == [FillSide.BUY, FillSide.SELL]
    assert len(t.costs) == 1
    assert await reader.trades(TradeMode.REAL) == []
    points = await reader.bankroll(TradeMode.PAPER)
    assert [p.balance_brl for p in points] == [Decimal("200.00")]


async def test_screener_tokens_summarize_each_token(
    reader: DatabaseReader, admin: AsyncEngine
) -> None:
    other = "So11111111111111111111111111111111111111112"
    async with admin.begin() as conn:
        for mint, detected in ((MINT, T0), (other, T0 + timedelta(minutes=5))):
            await conn.execute(
                text(
                    "INSERT INTO botsolana.tokens (mint, symbol, decimals, detected_at, source)"
                    " VALUES (:m, 'TK', 6, :d, 'test')"
                ),
                {"m": mint, "d": detected},
            )
        evaluations = [
            (MINT, T0 + timedelta(minutes=1), False, "1+x"),
            (MINT, T0 + timedelta(minutes=2), True, "1+x"),
            (MINT, T0 + timedelta(minutes=3), False, "1+x"),
            (other, T0 + timedelta(minutes=6), False, "1+x"),
            (MINT, T0 + timedelta(minutes=7), True, "2+y"),
        ]
        for mint, ts, approved, version in evaluations:
            await conn.execute(
                text(
                    "INSERT INTO botsolana.screener_results"
                    " (mint, ts, screener_version, criteria, approved)"
                    " VALUES (:m, :ts, :v, CAST(:c AS jsonb), :a)"
                ),
                {"m": mint, "ts": ts, "v": version, "c": f'{{"n": "{ts.minute}"}}', "a": approved},
            )

    rows = await reader.screener_tokens("1+x")

    assert [r.mint for r in rows] == [other, MINT]  # mais recente primeiro
    token = rows[1]
    assert (token.evaluations, token.approvals) == (3, 1)
    assert token.first_approved_at == T0 + timedelta(minutes=2)
    assert (token.last_ts, token.last_approved) == (T0 + timedelta(minutes=3), False)
    assert token.last_criteria == {"n": "3"}
    assert rows[0].first_approved_at is None

    # Versão nova: só a avaliação dela; sem versão, todas.
    (newer,) = await reader.screener_tokens("2+y")
    assert (newer.mint, newer.evaluations, newer.approvals, newer.last_version) == (
        MINT,
        1,
        1,
        "2+y",
    )
    every = {r.mint: r for r in await reader.screener_tokens()}
    assert (every[MINT].evaluations, every[MINT].last_version) == (4, "2+y")

    history = await reader.screener_history(MINT, 2)
    assert [(e.ts.minute, e.approved) for e in history] == [(7, True), (3, False)]


async def test_gaps_report_the_end_of_the_last_suspension(
    reader: DatabaseReader, admin: AsyncEngine
) -> None:
    async with admin.begin() as conn:
        for start, end, reason in (
            (T0, T0 + timedelta(hours=2), REASON_SUSPENDED),
            (T0 + timedelta(hours=3), T0 + timedelta(hours=3, minutes=1), "helius: -32603"),
        ):
            await conn.execute(
                text(
                    "INSERT INTO botsolana.collector_gaps (component, started_at, ended_at, reason)"
                    " VALUES ('market_data', :s, :e, :r)"
                ),
                {"s": start, "e": end, "r": reason},
            )

    overview = await reader.gaps()

    assert overview.last_suspension_end == T0 + timedelta(hours=2)
    assert overview.last_failure_end == T0 + timedelta(hours=3, minutes=1)

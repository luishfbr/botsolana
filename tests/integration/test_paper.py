"""Paper trading contra o banco, conectado com o papel botsolana_paper (ADR 0024)."""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from botsolana.core.config import load_config
from botsolana.core.enums import ExitReason, FillSide
from botsolana.paper.costs import buy_costs, sell_costs
from botsolana.paper.repository import Fill, PaperRepository
from botsolana.screener.rules import screener_version

CONFIG = load_config(Path(__file__).resolve().parents[2] / "config" / "config.yaml")
VERSION = screener_version(CONFIG.screener)
NOW = datetime(2026, 11, 22, 15, 0, tzinfo=UTC)
RATE = Decimal("500")
MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
OTHER = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"
ROLE = "botsolana_paper"


@pytest.fixture
async def admin(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(make_url(database_url))

    async def truncate() -> None:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE botsolana.tokens, botsolana.bankroll_events,"
                    " botsolana.service_heartbeats RESTART IDENTITY CASCADE"
                )
            )

    await truncate()
    yield engine
    await truncate()
    await engine.dispose()


@pytest.fixture
async def repo(admin: AsyncEngine, database_url: str) -> AsyncIterator[PaperRepository]:
    """Repositório conectado COM o papel do paper trading."""
    async with admin.connect() as conn:
        exists = (
            await conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ROLE})
        ).first() is not None
    if not exists:
        pytest.skip(f"papel {ROLE} não existe neste banco (rode o init do docker/postgres)")
    engine = create_async_engine(
        make_url(database_url), connect_args={"server_settings": {"role": ROLE}}
    )
    yield PaperRepository(engine)
    await engine.dispose()


async def _token(admin: AsyncEngine, mint: str, **authorities: str | None) -> None:
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO botsolana.tokens (mint, decimals, detected_at, source,"
                " authorities_checked_at, mint_authority, freeze_authority)"
                " VALUES (:m, 6, :d, 'test', :d, :ma, :fa)"
            ),
            {
                "m": mint,
                "d": NOW - timedelta(minutes=30),
                "ma": authorities.get("mint_authority"),
                "fa": authorities.get("freeze_authority"),
            },
        )


async def _assessment(
    admin: AsyncEngine, mint: str, ago: timedelta, *, approved: bool, version: str = VERSION
) -> int:
    async with admin.begin() as conn:
        result = await conn.execute(
            text(
                "INSERT INTO botsolana.screener_results (mint, ts, screener_version, criteria,"
                " approved) VALUES (:m, :ts, :v, CAST(:c AS jsonb), :a) RETURNING id"
            ),
            {"m": mint, "ts": NOW - ago, "v": version, "c": json.dumps({}), "a": approved},
        )
        assessment_id: int = result.scalar_one()
        return assessment_id


async def _snapshot(admin: AsyncEngine, mint: str, ago: timedelta, pool: str) -> None:
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO botsolana.token_snapshots (mint, ts, source, pool_sol)"
                " VALUES (:m, :ts, 'test', :p)"
            ),
            {"m": mint, "ts": NOW - ago, "p": Decimal(pool)},
        )


def _buy(ts: datetime = NOW) -> Fill:
    return Fill(
        FillSide.BUY,
        ts,
        None,
        Decimal(200),
        Decimal("0.02"),
        Decimal("0.0001"),
        Decimal("1.0"),
        {"router": "metis", "fee_bps": 10, "legs": []},
    )


def _sell(tokens: str, sol: str, reason: ExitReason, ts: datetime = NOW) -> Fill:
    return Fill(
        FillSide.SELL,
        ts,
        reason,
        Decimal(tokens),
        Decimal(sol),
        Decimal(sol) / Decimal(tokens),
        Decimal("1.0"),
        None,
    )


async def _open(repo: PaperRepository, admin: AsyncEngine, mint: str = MINT) -> int:
    approval = await _assessment(admin, mint, timedelta(seconds=10), approved=True)
    return await repo.open_trade(
        mint=mint,
        screener_result_id=approval,
        entry_reason="screener_only: primeira aprovação do screener",
        fill=_buy(),
        costs=buy_costs(Decimal("0.02"), CONFIG.costs),
        rate=RATE,
    )


async def test_bankroll_starts_once_and_chains_every_movement(
    repo: PaperRepository, admin: AsyncEngine
) -> None:
    assert await repo.balance() is None
    await repo.record_initial(NOW, Decimal("0.36"), RATE)
    await _token(admin, MINT)
    await _open(repo, admin)

    # 0,36 - 0,02 da compra - 0,00234428 de custos (rede, prioridade, aluguel, 1%).
    assert await repo.balance() == Decimal("0.337655720")
    async with admin.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT kind, delta_sol, balance_before_sol, balance_after_sol"
                    " FROM botsolana.bankroll_events ORDER BY id"
                )
            )
        ).all()
    assert [r[0] for r in rows] == ["initial", "buy", "cost", "cost", "cost", "cost"]
    for previous, current in itertools.pairwise(rows):
        assert current[2] == previous[3]  # cada saldo parte do anterior


async def test_new_approvals_are_recent_first_approvals_of_untraded_tokens(
    repo: PaperRepository, admin: AsyncEngine
) -> None:
    await _token(admin, MINT)
    await _token(admin, OTHER)
    first = await _assessment(admin, MINT, timedelta(seconds=20), approved=True)
    await _assessment(admin, MINT, timedelta(seconds=5), approved=True)  # segunda: ignorada
    await _assessment(admin, OTHER, timedelta(minutes=5), approved=True)  # velha demais

    found = await repo.new_approvals(NOW, timedelta(seconds=60), VERSION)
    assert [(a.screener_result_id, a.mint, a.decimals) for a in found] == [(first, MINT, 6)]
    assert await repo.new_approvals(NOW, timedelta(seconds=60), "outra-versao") == []

    await repo.record_initial(NOW, Decimal("0.36"), RATE)
    await repo.open_trade(
        mint=MINT, screener_result_id=first, entry_reason="x", fill=_buy(), costs=(), rate=RATE
    )
    assert await repo.new_approvals(NOW, timedelta(seconds=60), VERSION) == []  # sem reentrada


async def test_partial_then_full_sale_closes_the_position(
    repo: PaperRepository, admin: AsyncEngine
) -> None:
    await repo.record_initial(NOW, Decimal("0.36"), RATE)
    await _token(admin, MINT)
    trade_id = await _open(repo, admin)

    [position] = await repo.open_positions()
    assert (position.trade_id, position.entry_price_sol) == (trade_id, Decimal("0.0001"))
    assert (position.remaining_tokens, position.partial_taken) == (Decimal(200), False)

    later = NOW + timedelta(minutes=20)
    await repo.add_sell(
        trade_id,
        fill=_sell("100", "0.02", ExitReason.TAKE_PROFIT_PARTIAL, later),
        costs=sell_costs(Decimal("0.02"), CONFIG.costs, closes_account=False),
        rate=RATE,
        closes_with=None,
    )
    [position] = await repo.open_positions()
    assert (position.remaining_tokens, position.partial_taken) == (Decimal(100), True)
    assert position.open_cost_sol == Decimal("0.01")

    await repo.add_sell(
        trade_id,
        fill=_sell("100", "0.01", ExitReason.BREAKEVEN_STOP, later),
        costs=sell_costs(Decimal("0.01"), CONFIG.costs, closes_account=True),
        rate=RATE,
        closes_with=ExitReason.BREAKEVEN_STOP,
    )
    assert await repo.open_positions() == []

    stats = await repo.day_stats(NOW - timedelta(hours=12))
    # Vendas R$ 15 - compra R$ 10 - R$ 0,40 de custos (o aluguel volta na venda total).
    assert stats.trades_opened == 1
    assert stats.realized_brl == Decimal("4.60")


async def test_market_reads_recent_pool_and_reactivated_authority(
    repo: PaperRepository, admin: AsyncEngine
) -> None:
    await _token(admin, MINT, freeze_authority=OTHER)
    await _snapshot(admin, MINT, timedelta(minutes=10), "500")  # fora da janela
    await _snapshot(admin, MINT, timedelta(minutes=3), "100")
    await _snapshot(admin, MINT, timedelta(minutes=1), "40")

    state = await repo.market(MINT, NOW, timedelta(minutes=5))
    assert (state.pool_sol_now, state.pool_sol_recent_max) == (Decimal(40), Decimal(100))
    assert state.authority_active


async def test_stop_is_recorded_without_moving_the_balance(
    repo: PaperRepository, admin: AsyncEngine
) -> None:
    await repo.record_initial(NOW, Decimal("0.19"), RATE)
    assert not await repo.stopped()
    await repo.record_stop(NOW, RATE, "capital abaixo de R$ 100")
    assert await repo.stopped()
    assert await repo.balance() == Decimal("0.19")


async def test_paper_role_cannot_delete_or_touch_the_screener(
    repo: PaperRepository, admin: AsyncEngine, database_url: str
) -> None:
    engine = create_async_engine(
        make_url(database_url), connect_args={"server_settings": {"role": ROLE}}
    )
    try:
        for statement in (
            "DELETE FROM botsolana.trades",
            "DELETE FROM botsolana.bankroll_events",
            "UPDATE botsolana.bankroll_events SET note = 'x'",
            "INSERT INTO botsolana.screener_results (mint, ts, screener_version, criteria,"
            " approved) VALUES ('x', now(), 'v', '{}', true)",
        ):
            async with engine.begin() as conn:
                with pytest.raises(DBAPIError, match="permission denied"):
                    await conn.execute(text(statement))
    finally:
        await engine.dispose()

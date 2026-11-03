"""Acesso ao banco do paper trading (papel `botsolana_paper`; ADR 0024).

Lê tokens, snapshots e avaliações do screener; grava posições, execuções, custos,
eventos da banca e o próprio batimento. Nenhuma permissão de DELETE.

Cada compra ou venda é gravada numa transação só: posição, execução, custos e os
eventos da banca entram juntos ou não entram.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from botsolana.core.clock import ensure_utc
from botsolana.core.enums import (
    BankrollEventKind,
    ExitReason,
    FillSide,
    TradeMode,
    TradeStatus,
)
from botsolana.core.money import sol_to_brl
from botsolana.db.models import (
    BankrollEvent,
    ScreenerResult,
    ServiceHeartbeat,
    Token,
    TokenSnapshot,
    Trade,
    TradeCost,
    TradeFill,
)
from botsolana.paper.costs import CostEstimate

MODE = TradeMode.PAPER


@dataclass(frozen=True, slots=True)
class Approval:
    """Primeira aprovação de um token que nunca teve posição no paper trading."""

    screener_result_id: int
    mint: str
    decimals: int
    approved_at: datetime


@dataclass(frozen=True, slots=True)
class OpenPosition:
    trade_id: int
    mint: str
    decimals: int
    opened_at: datetime
    entry_price_sol: Decimal
    bought_tokens: Decimal
    sold_tokens: Decimal
    buy_sol: Decimal
    partial_taken: bool

    @property
    def remaining_tokens(self) -> Decimal:
        return self.bought_tokens - self.sold_tokens

    @property
    def open_cost_sol(self) -> Decimal:
        """Custo da parte que ainda está aberta."""
        return self.buy_sol * self.remaining_tokens / self.bought_tokens


@dataclass(frozen=True, slots=True)
class MarketState:
    pool_sol_now: Decimal | None
    pool_sol_recent_max: Decimal | None
    authority_active: bool


@dataclass(frozen=True, slots=True)
class Fill:
    side: FillSide
    ts: datetime
    reason: ExitReason | None
    token_amount: Decimal
    sol_amount: Decimal
    price_sol: Decimal  # cotado = efetivo na simulação (ADR 0024)
    price_impact_pct: Decimal | None
    route: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class DayStats:
    trades_opened: int
    realized_brl: Decimal


class PaperRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    # ---------------------------------------------------------------- banca

    async def balance(self) -> Decimal | None:
        """Saldo atual da banca em SOL; `None` antes do evento inicial."""
        statement = (
            select(BankrollEvent.balance_after_sol)
            .where(BankrollEvent.mode == MODE)
            .order_by(BankrollEvent.id.desc())
            .limit(1)
        )
        async with self._engine.connect() as conn:
            return (await conn.execute(statement)).scalar_one_or_none()

    async def stopped(self) -> bool:
        statement = select(
            select(BankrollEvent.id)
            .where(BankrollEvent.mode == MODE, BankrollEvent.kind == BankrollEventKind.STOP)
            .exists()
        )
        async with self._engine.connect() as conn:
            return bool((await conn.execute(statement)).scalar_one())

    async def record_initial(self, now: datetime, sol: Decimal, rate: Decimal) -> None:
        async with self._engine.begin() as conn:
            await _append_events(conn, now, rate, None, [(BankrollEventKind.INITIAL, sol, None)])

    async def record_stop(self, now: datetime, rate: Decimal, note: str) -> None:
        async with self._engine.begin() as conn:
            await _append_events(
                conn, now, rate, None, [(BankrollEventKind.STOP, Decimal(0), note)]
            )

    async def day_stats(self, day_start: datetime) -> DayStats:
        """Posições abertas no dia e resultado dos trades fechados no dia, em BRL."""
        since = ensure_utc(day_start)
        opened = select(func.count()).where(Trade.mode == MODE, Trade.opened_at >= since)
        closed_today = (
            select(Trade.id)
            .where(Trade.mode == MODE, Trade.status == TradeStatus.CLOSED)
            .where(Trade.closed_at >= since)
        )
        fills = select(
            func.coalesce(
                func.sum(
                    case(
                        (TradeFill.side == FillSide.SELL, TradeFill.brl_amount),
                        else_=-TradeFill.brl_amount,
                    )
                ),
                0,
            )
        ).where(TradeFill.trade_id.in_(closed_today))
        costs = select(func.coalesce(func.sum(TradeCost.brl_amount), 0)).where(
            TradeCost.trade_id.in_(closed_today)
        )
        async with self._engine.connect() as conn:
            count = (await conn.execute(opened)).scalar_one()
            result = (await conn.execute(fills)).scalar_one() - (
                await conn.execute(costs)
            ).scalar_one()
        return DayStats(int(count), Decimal(result))

    # ---------------------------------------------------------------- entradas

    async def new_approvals(
        self, now: datetime, max_age: timedelta, screener_version: str
    ) -> list[Approval]:
        """Primeiras aprovações recentes de tokens que nunca tiveram posição (ADR 0024)."""
        first = (
            select(func.min(ScreenerResult.id).label("id"), ScreenerResult.mint)
            .where(ScreenerResult.approved)
            .group_by(ScreenerResult.mint)
            .subquery()
        )
        traded = select(Trade.id).where(Trade.mode == MODE, Trade.mint == first.c.mint)
        statement = (
            select(ScreenerResult.id, ScreenerResult.mint, Token.decimals, ScreenerResult.ts)
            .join(first, first.c.id == ScreenerResult.id)
            .join(Token, Token.mint == ScreenerResult.mint)
            .where(
                ScreenerResult.ts >= ensure_utc(now) - max_age,
                ScreenerResult.screener_version == screener_version,
                ~traded.exists(),
            )
            .order_by(ScreenerResult.id)
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [Approval(r[0], r[1], r[2], ensure_utc(r[3])) for r in rows]

    async def open_trade(
        self,
        *,
        mint: str,
        screener_result_id: int,
        entry_reason: str,
        fill: Fill,
        costs: Sequence[CostEstimate],
        rate: Decimal,
    ) -> int:
        async with self._engine.begin() as conn:
            trade_id: int = (
                await conn.execute(
                    insert(Trade)
                    .values(
                        mode=MODE,
                        mint=mint,
                        status=TradeStatus.OPEN,
                        screener_result_id=screener_result_id,
                        entry_reason=entry_reason,
                        opened_at=ensure_utc(fill.ts),
                    )
                    .returning(Trade.id)
                )
            ).scalar_one()
            await _record_fill(conn, trade_id, fill, costs, rate)
        return trade_id

    # ---------------------------------------------------------------- saídas

    async def open_positions(self) -> list[OpenPosition]:
        bought = func.sum(case((TradeFill.side == FillSide.BUY, TradeFill.token_amount), else_=0))
        sold = func.sum(case((TradeFill.side == FillSide.SELL, TradeFill.token_amount), else_=0))
        buy_sol = func.sum(case((TradeFill.side == FillSide.BUY, TradeFill.sol_amount), else_=0))
        entry_price = func.max(
            case((TradeFill.side == FillSide.BUY, TradeFill.effective_price_sol))
        )
        partial = func.bool_or(TradeFill.reason == ExitReason.TAKE_PROFIT_PARTIAL)
        statement = (
            select(
                Trade.id,
                Trade.mint,
                Token.decimals,
                Trade.opened_at,
                entry_price,
                bought,
                sold,
                buy_sol,
                func.coalesce(partial, False),
            )
            .join(Token, Token.mint == Trade.mint)
            .join(TradeFill, TradeFill.trade_id == Trade.id)
            .where(Trade.mode == MODE, Trade.status == TradeStatus.OPEN)
            .group_by(Trade.id, Token.decimals)
            .order_by(Trade.id)
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [
            OpenPosition(
                trade_id=r[0],
                mint=r[1],
                decimals=r[2],
                opened_at=ensure_utc(r[3]),
                entry_price_sol=r[4],
                bought_tokens=r[5],
                sold_tokens=r[6],
                buy_sol=r[7],
                partial_taken=bool(r[8]),
            )
            for r in rows
        ]

    async def market(self, mint: str, now: datetime, window: timedelta) -> MarketState:
        """`pool_sol` do snapshot mais recente e o maior da janela; authority reativada."""
        recent = TokenSnapshot.ts >= ensure_utc(now) - window
        latest = (
            select(TokenSnapshot.pool_sol)
            .where(TokenSnapshot.mint == mint)
            .order_by(TokenSnapshot.ts.desc())
            .limit(1)
        )
        peak = select(func.max(TokenSnapshot.pool_sol)).where(TokenSnapshot.mint == mint, recent)
        authority = select(
            and_(
                Token.authorities_checked_at.is_not(None),
                (Token.mint_authority.is_not(None)) | (Token.freeze_authority.is_not(None)),
            )
        ).where(Token.mint == mint)
        async with self._engine.connect() as conn:
            now_pool = (await conn.execute(latest)).scalar_one_or_none()
            peak_pool = (await conn.execute(peak)).scalar_one_or_none()
            active = (await conn.execute(authority)).scalar_one_or_none()
        return MarketState(now_pool, peak_pool, bool(active))

    async def add_sell(
        self,
        trade_id: int,
        *,
        fill: Fill,
        costs: Sequence[CostEstimate],
        rate: Decimal,
        closes_with: ExitReason | None,
    ) -> None:
        """Grava uma venda; `closes_with` fecha a posição com esse motivo."""
        async with self._engine.begin() as conn:
            await _record_fill(conn, trade_id, fill, costs, rate)
            if closes_with is not None:
                await conn.execute(
                    update(Trade)
                    .where(Trade.id == trade_id, Trade.status == TradeStatus.OPEN)
                    .values(
                        status=TradeStatus.CLOSED,
                        closed_at=ensure_utc(fill.ts),
                        exit_reason=closes_with,
                    )
                )

    # ---------------------------------------------------------------- batimento

    async def beat(
        self, service: str, *, now: datetime, started_at: datetime, version: str
    ) -> None:
        statement = insert(ServiceHeartbeat).values(
            service=service,
            last_beat_at=ensure_utc(now),
            started_at=ensure_utc(started_at),
            version=version,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ServiceHeartbeat.service],
            set_={
                "last_beat_at": statement.excluded.last_beat_at,
                "started_at": statement.excluded.started_at,
                "version": statement.excluded.version,
            },
        )
        async with self._engine.begin() as conn:
            await conn.execute(statement)

    async def add_provider_usage(
        self, provider: str, day: date, *, credits: int, requests: int, now: datetime
    ) -> None:
        # Sem permissão em provider_usage (ADR 0024); o serviço sobe o batimento sem medidores.
        raise NotImplementedError("o paper trading não registra uso de provedores")


async def _record_fill(
    conn: AsyncConnection,
    trade_id: int,
    fill: Fill,
    costs: Sequence[CostEstimate],
    rate: Decimal,
) -> None:
    ts = ensure_utc(fill.ts)
    fill_id: int = (
        await conn.execute(
            insert(TradeFill)
            .values(
                trade_id=trade_id,
                side=fill.side,
                ts=ts,
                reason=fill.reason,
                token_amount=fill.token_amount,
                sol_amount=fill.sol_amount,
                quoted_price_sol=fill.price_sol,
                effective_price_sol=fill.price_sol,
                price_impact_pct=fill.price_impact_pct,
                route=fill.route,
                sol_brl_rate=rate,
                brl_amount=sol_to_brl(fill.sol_amount, rate),
                tx_hash=None,
            )
            .returning(TradeFill.id)
        )
    ).scalar_one()
    if costs:
        await conn.execute(
            insert(TradeCost),
            [
                {
                    "trade_id": trade_id,
                    "fill_id": fill_id,
                    "ts": ts,
                    "kind": c.kind,
                    "is_estimate": True,
                    "sol_amount": c.sol_amount,
                    "sol_brl_rate": rate,
                    "brl_amount": sol_to_brl(c.sol_amount, rate),
                }
                for c in costs
            ],
        )
    movement = fill.sol_amount if fill.side is FillSide.SELL else -fill.sol_amount
    kind = BankrollEventKind.SELL if fill.side is FillSide.SELL else BankrollEventKind.BUY
    events: list[tuple[BankrollEventKind, Decimal, str | None]] = [(kind, movement, None)]
    events += [(BankrollEventKind.COST, -c.sol_amount, c.kind.value) for c in costs]
    await _append_events(conn, ts, rate, trade_id, events)


async def _append_events(
    conn: AsyncConnection,
    now: datetime,
    rate: Decimal,
    trade_id: int | None,
    events: Sequence[tuple[BankrollEventKind, Decimal, str | None]],
) -> None:
    """Encadeia os eventos a partir do último saldo. Um único serviço grava a banca."""
    last = (
        select(BankrollEvent.balance_after_sol)
        .where(BankrollEvent.mode == MODE)
        .order_by(BankrollEvent.id.desc())
        .limit(1)
    )
    balance = (await conn.execute(last)).scalar_one_or_none() or Decimal(0)
    rows = []
    for kind, delta, note in events:
        after = balance + delta
        rows.append(
            {
                "ts": ensure_utc(now),
                "mode": MODE,
                "kind": kind,
                "trade_id": trade_id,
                "delta_sol": delta,
                "balance_before_sol": balance,
                "balance_after_sol": after,
                "sol_brl_rate": rate,
                "delta_brl": sol_to_brl(delta, rate),
                "balance_before_brl": sol_to_brl(balance, rate),
                "balance_after_brl": sol_to_brl(after, rate),
                "note": note,
            }
        )
        balance = after
    # Um INSERT por evento, na ordem: o id crescente define o encadeamento do saldo.
    for row in rows:
        await conn.execute(insert(BankrollEvent).values(**row))

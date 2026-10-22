"""Consultas do painel. Só leitura: o painel usa o papel `botsolana_dashboard`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncEngine

from botsolana.collector.gaps import REASON_SUSPENDED
from botsolana.collector.windows import REASON_PLANNED_PAUSE
from botsolana.core.enums import TradeMode
from botsolana.dashboard.pnl import CostRow, FillRow, TradeRow
from botsolana.dashboard.status import Gap, Heartbeat
from botsolana.db.models import (
    BankrollEvent,
    CollectorGap,
    ProviderUsage,
    ScreenerResult,
    ServiceHeartbeat,
    Token,
    TokenSnapshot,
    Trade,
    TradeCost,
    TradeFill,
    WalletTransaction,
)

RECENT_GAPS = 30


@dataclass(frozen=True, slots=True)
class GapOverview:
    open: tuple[Gap, ...]
    recent: tuple[Gap, ...]
    last_failure_end: datetime | None
    # Fim da última suspensão do PC (ADR 0015): o gate da Fase 0 recomeça daí.
    last_suspension_end: datetime | None = None


@dataclass(frozen=True, slots=True)
class HourlyActivity:
    hour: datetime
    snapshots: int
    tokens_detected: int


@dataclass(frozen=True, slots=True)
class TokenCounts:
    total: int
    alive: int


@dataclass(frozen=True, slots=True)
class UsageDay:
    day: date
    credits: int
    requests: int


@dataclass(frozen=True, slots=True)
class WalletTxRow:
    signature: str
    block_time: datetime
    succeeded: bool
    fee_sol: Decimal
    sol_delta: Decimal
    sol_brl_rate: Decimal
    sol_delta_brl: Decimal
    fee_brl: Decimal
    token_deltas: list[dict[str, str]]


@dataclass(frozen=True, slots=True)
class BankrollPoint:
    ts: datetime
    kind: str
    balance_sol: Decimal
    balance_brl: Decimal


@dataclass(frozen=True, slots=True)
class ScreenerTokenRow:
    """Um token avaliado pelo screener: a última avaliação e o histórico resumido."""

    mint: str
    symbol: str | None
    name: str | None
    detected_at: datetime
    evaluations: int
    approvals: int
    first_approved_at: datetime | None
    last_ts: datetime
    last_approved: bool
    last_version: str
    last_criteria: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ScreenerEvaluation:
    ts: datetime
    snapshot_id: int | None
    version: str
    approved: bool
    criteria: dict[str, Any]


class DashboardReader(Protocol):
    async def heartbeats(self) -> list[Heartbeat]: ...

    async def gaps(self) -> GapOverview: ...

    async def hourly_activity(self, since: datetime) -> list[HourlyActivity]: ...

    async def token_counts(self) -> TokenCounts: ...

    async def provider_usage(self, provider: str, since: date) -> list[UsageDay]: ...

    async def wallet_transactions(self, wallet: str, limit: int) -> list[WalletTxRow]: ...

    async def trades(self, mode: TradeMode) -> list[TradeRow]: ...

    async def bankroll(self, mode: TradeMode) -> list[BankrollPoint]: ...

    async def screener_tokens(self, version: str | None = None) -> list[ScreenerTokenRow]: ...

    async def screener_history(self, mint: str, limit: int) -> list[ScreenerEvaluation]: ...


def _gap(row: Any) -> Gap:
    return Gap(row.component, row.started_at, row.ended_at, row.reason)


class DatabaseReader:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def heartbeats(self) -> list[Heartbeat]:
        statement = select(ServiceHeartbeat).order_by(ServiceHeartbeat.service)
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [Heartbeat(r.service, r.last_beat_at, r.started_at, r.version) for r in rows]

    async def gaps(self) -> GapOverview:
        columns = (
            CollectorGap.component,
            CollectorGap.started_at,
            CollectorGap.ended_at,
            CollectorGap.reason,
        )
        open_gaps = (
            select(*columns)
            .where(CollectorGap.ended_at.is_(None))
            .order_by(CollectorGap.started_at)
        )
        recent = select(*columns).order_by(CollectorGap.started_at.desc()).limit(RECENT_GAPS)
        last_failure_end = select(func.max(CollectorGap.ended_at)).where(
            CollectorGap.reason != REASON_PLANNED_PAUSE
        )
        last_suspension_end = select(func.max(CollectorGap.ended_at)).where(
            CollectorGap.reason == REASON_SUSPENDED
        )
        async with self._engine.connect() as conn:
            opened = (await conn.execute(open_gaps)).all()
            latest = (await conn.execute(recent)).all()
            last_end = (await conn.execute(last_failure_end)).scalar_one()
            suspended_until = (await conn.execute(last_suspension_end)).scalar_one()
        return GapOverview(
            open=tuple(_gap(r) for r in opened),
            recent=tuple(_gap(r) for r in latest),
            last_failure_end=last_end,
            last_suspension_end=suspended_until,
        )

    async def hourly_activity(self, since: datetime) -> list[HourlyActivity]:
        snap_hour = func.date_trunc("hour", TokenSnapshot.ts).label("hour")
        token_hour = func.date_trunc("hour", Token.detected_at).label("hour")
        snapshots = (
            select(snap_hour, func.count()).where(TokenSnapshot.ts >= since).group_by(snap_hour)
        )
        detected = (
            select(token_hour, func.count()).where(Token.detected_at >= since).group_by(token_hour)
        )
        async with self._engine.connect() as conn:
            by_snap = {r[0]: int(r[1]) for r in (await conn.execute(snapshots)).all()}
            by_token = {r[0]: int(r[1]) for r in (await conn.execute(detected)).all()}
        hours = sorted(set(by_snap) | set(by_token))
        return [HourlyActivity(h, by_snap.get(h, 0), by_token.get(h, 0)) for h in hours]

    async def token_counts(self) -> TokenCounts:
        statement = select(func.count(), func.count().filter(Token.dead_at.is_(None))).select_from(
            Token
        )
        async with self._engine.connect() as conn:
            total, alive = (await conn.execute(statement)).one()
        return TokenCounts(int(total), int(alive))

    async def provider_usage(self, provider: str, since: date) -> list[UsageDay]:
        statement = (
            select(ProviderUsage.day, ProviderUsage.credits, ProviderUsage.requests)
            .where(ProviderUsage.provider == provider, ProviderUsage.day >= since)
            .order_by(ProviderUsage.day)
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [UsageDay(r.day, int(r.credits), int(r.requests)) for r in rows]

    async def wallet_transactions(self, wallet: str, limit: int) -> list[WalletTxRow]:
        statement = (
            select(
                WalletTransaction.signature,
                WalletTransaction.block_time,
                WalletTransaction.succeeded,
                WalletTransaction.fee_sol,
                WalletTransaction.sol_delta,
                WalletTransaction.sol_brl_rate,
                WalletTransaction.sol_delta_brl,
                WalletTransaction.fee_brl,
                WalletTransaction.token_deltas,
            )
            .where(WalletTransaction.wallet == wallet)
            .order_by(WalletTransaction.block_time.desc(), WalletTransaction.slot.desc())
            .limit(limit)
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [WalletTxRow(*r) for r in rows]

    async def trades(self, mode: TradeMode) -> list[TradeRow]:
        trades_q = (
            select(
                Trade.id,
                Trade.mode,
                Trade.mint,
                Token.symbol,
                Trade.status,
                Trade.opened_at,
                Trade.closed_at,
                Trade.exit_reason,
                Trade.entry_reason,
                ScreenerResult.criteria,
            )
            .join(Token, Token.mint == Trade.mint)
            .outerjoin(ScreenerResult, ScreenerResult.id == Trade.screener_result_id)
            .where(Trade.mode == mode)
            .order_by(Trade.opened_at)
        )
        async with self._engine.connect() as conn:
            trades = (await conn.execute(trades_q)).all()
            ids = [t.id for t in trades]
            fills = (
                await conn.execute(
                    select(TradeFill).where(TradeFill.trade_id.in_(ids)).order_by(TradeFill.ts)
                )
            ).all()
            costs = (
                await conn.execute(
                    select(TradeCost).where(TradeCost.trade_id.in_(ids)).order_by(TradeCost.ts)
                )
            ).all()
        fills_by: dict[int, list[FillRow]] = {i: [] for i in ids}
        for f in fills:
            fills_by[f.trade_id].append(
                FillRow(
                    side=f.side,
                    ts=f.ts,
                    reason=f.reason,
                    token_amount=f.token_amount,
                    sol_amount=f.sol_amount,
                    brl_amount=f.brl_amount,
                    effective_price_sol=f.effective_price_sol,
                    quoted_price_sol=f.quoted_price_sol,
                    price_impact_pct=f.price_impact_pct,
                    tx_hash=f.tx_hash,
                )
            )
        costs_by: dict[int, list[CostRow]] = {i: [] for i in ids}
        for c in costs:
            costs_by[c.trade_id].append(CostRow(c.kind, c.is_estimate, c.sol_amount, c.brl_amount))
        return [
            TradeRow(
                id=t.id,
                mode=t.mode,
                mint=t.mint,
                symbol=t.symbol,
                status=t.status,
                opened_at=t.opened_at,
                closed_at=t.closed_at,
                exit_reason=t.exit_reason,
                entry_reason=t.entry_reason,
                fills=tuple(fills_by[t.id]),
                costs=tuple(costs_by[t.id]),
                criteria=t.criteria,
            )
            for t in trades
        ]

    async def bankroll(self, mode: TradeMode) -> list[BankrollPoint]:
        statement = (
            select(
                BankrollEvent.ts,
                BankrollEvent.kind,
                BankrollEvent.balance_after_sol,
                BankrollEvent.balance_after_brl,
            )
            .where(BankrollEvent.mode == mode)
            .order_by(BankrollEvent.ts, BankrollEvent.id)
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [
            BankrollPoint(r.ts, str(r.kind), r.balance_after_sol, r.balance_after_brl) for r in rows
        ]

    async def screener_tokens(self, version: str | None = None) -> list[ScreenerTokenRow]:
        """Resumo por token. Com `version`, só as avaliações dessa versão das regras."""
        in_version = ScreenerResult.screener_version == version if version is not None else true()
        """Todos os tokens avaliados, do mais recente para o mais antigo (RF2.7)."""
        summary = (
            select(
                ScreenerResult.mint,
                func.count().label("evaluations"),
                func.count().filter(ScreenerResult.approved).label("approvals"),
                func.min(ScreenerResult.ts).filter(ScreenerResult.approved).label("first_ok"),
            )
            .where(in_version)
            .group_by(ScreenerResult.mint)
            .subquery()
        )
        ranked = (
            select(
                ScreenerResult.mint,
                ScreenerResult.ts,
                ScreenerResult.approved,
                ScreenerResult.screener_version,
                ScreenerResult.criteria,
                func.row_number()
                .over(
                    partition_by=ScreenerResult.mint,
                    order_by=(ScreenerResult.ts.desc(), ScreenerResult.id.desc()),
                )
                .label("rank"),
            )
            .where(in_version)
            .subquery()
        )
        latest = select(ranked).where(ranked.c.rank == 1).subquery()
        statement = (
            select(
                Token.mint,
                Token.symbol,
                Token.name,
                Token.detected_at,
                summary.c.evaluations,
                summary.c.approvals,
                summary.c.first_ok,
                latest.c.ts,
                latest.c.approved,
                latest.c.screener_version,
                latest.c.criteria,
            )
            .join(summary, summary.c.mint == Token.mint)
            .join(latest, latest.c.mint == Token.mint)
            .order_by(Token.detected_at.desc())
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [
            ScreenerTokenRow(
                mint=r[0],
                symbol=r[1],
                name=r[2],
                detected_at=r[3],
                evaluations=int(r[4]),
                approvals=int(r[5]),
                first_approved_at=r[6],
                last_ts=r[7],
                last_approved=bool(r[8]),
                last_version=r[9],
                last_criteria=r[10],
            )
            for r in rows
        ]

    async def screener_history(self, mint: str, limit: int) -> list[ScreenerEvaluation]:
        statement = (
            select(
                ScreenerResult.ts,
                ScreenerResult.snapshot_id,
                ScreenerResult.screener_version,
                ScreenerResult.approved,
                ScreenerResult.criteria,
            )
            .where(ScreenerResult.mint == mint)
            .order_by(ScreenerResult.ts.desc(), ScreenerResult.id.desc())
            .limit(limit)
        )
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [ScreenerEvaluation(r[0], r[1], r[2], bool(r[3]), r[4]) for r in rows]

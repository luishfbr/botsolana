"""Monta o conteúdo de cada tela a partir das consultas. Sem HTTP nem HTML aqui."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from botsolana.collector.windows import active_window
from botsolana.core.clock import to_local
from botsolana.core.config import AppConfig, CollectionWindow
from botsolana.core.enums import TradeMode, TradeStatus
from botsolana.dashboard.metrics import Drawdown, Performance, max_drawdown, performance
from botsolana.dashboard.pnl import TradeResult, closed_results_brl, trade_result
from botsolana.dashboard.queries import (
    DashboardReader,
    GapOverview,
    TokenCounts,
    UsageDay,
    WalletTxRow,
)
from botsolana.dashboard.status import (
    GateProgress,
    Heartbeat,
    ServiceState,
    gate_progress,
    service_state,
)

EXPECTED_SERVICES = ("collector", "screener")
COLLECTOR = "collector"
HELIUS = "helius"
ACTIVITY_HOURS = 48
USAGE_DAYS = 30
WALLET_ROWS = 200


@dataclass(frozen=True, slots=True)
class ServiceView:
    name: str
    state: ServiceState
    heartbeat: Heartbeat | None
    age: timedelta | None


@dataclass(frozen=True, slots=True)
class HeliusView:
    today: UsageDay | None
    month_credits: int
    monthly_limit: int
    reserve_pct: Decimal
    days: list[UsageDay]

    @property
    def month_pct(self) -> Decimal:
        return Decimal(self.month_credits) * 100 / self.monthly_limit


@dataclass(frozen=True, slots=True)
class OperationsView:
    now: datetime
    services: list[ServiceView]
    window: CollectionWindow | None
    next_window: CollectionWindow | None
    gaps: GapOverview
    gate: GateProgress
    tokens: TokenCounts
    helius: HeliusView
    activity_chart: dict[str, Any]
    usage_chart: dict[str, Any]


@dataclass(frozen=True, slots=True)
class WalletView:
    address: str | None
    poll_seconds: int
    rows: list[WalletTxRow]
    total_sol: Decimal
    total_fees_sol: Decimal


@dataclass(frozen=True, slots=True)
class PaperGate:
    min_trades: int
    max_drawdown_pct: Decimal
    trades_ok: bool
    expectancy_ok: bool
    drawdown_ok: bool

    @property
    def passed(self) -> bool:
        return self.trades_ok and self.expectancy_ok and self.drawdown_ok


@dataclass(frozen=True, slots=True)
class PnlView:
    mode: TradeMode
    open: list[TradeResult]
    closed: list[TradeResult]
    performance: Performance
    drawdown: Drawdown | None
    gate: PaperGate
    bankroll_chart: dict[str, Any]


def _label(moment: datetime, fmt: str) -> str:
    return to_local(moment).strftime(fmt)


def _next_window(windows: Sequence[CollectionWindow], now: datetime) -> CollectionWindow | None:
    upcoming = [w for w in windows if w.start > now]
    return min(upcoming, key=lambda w: w.start) if upcoming else None


async def operations(reader: DashboardReader, config: AppConfig, now: datetime) -> OperationsView:
    dash = config.dashboard
    stale = timedelta(seconds=dash.heartbeat_stale_seconds)
    beats = {b.service: b for b in await reader.heartbeats()}
    names = list(EXPECTED_SERVICES) + sorted(set(beats) - set(EXPECTED_SERVICES))
    services = [
        ServiceView(
            name,
            service_state(beats.get(name), now, stale),
            beats.get(name),
            now - beats[name].last_beat_at if name in beats else None,
        )
        for name in names
    ]
    gaps = await reader.gaps()
    gate = gate_progress(
        gaps.open,
        gaps.last_failure_end,
        beats.get(COLLECTOR),
        now,
        stale_after=stale,
        target_hours=dash.gate_continuous_hours,
    )

    since = (now - timedelta(hours=ACTIVITY_HOURS)).replace(minute=0, second=0, microsecond=0)
    activity = await reader.hourly_activity(since)
    activity_chart = {
        "labels": [_label(a.hour, "%d/%m %Hh") for a in activity],
        "series": [
            {"label": "Snapshots", "data": [a.snapshots for a in activity]},
            {"label": "Tokens detectados", "data": [a.tokens_detected for a in activity]},
        ],
    }

    today = now.astimezone(UTC).date()
    usage = await reader.provider_usage(HELIUS, today - timedelta(days=USAGE_DAYS))
    helius_config = config.providers.helius
    month_start = date(today.year, today.month, 1)
    helius = HeliusView(
        today=next((u for u in usage if u.day == today), None),
        month_credits=sum(u.credits for u in usage if u.day >= month_start),
        monthly_limit=helius_config.monthly_credits,
        reserve_pct=helius_config.credit_reserve_pct,
        days=usage,
    )
    usage_chart = {
        "labels": [u.day.strftime("%d/%m") for u in usage],
        "series": [{"label": "Créditos Helius", "data": [u.credits for u in usage]}],
    }

    windows = config.collector.windows
    return OperationsView(
        now=now,
        services=services,
        window=active_window(windows, now),
        next_window=_next_window(windows, now),
        gaps=gaps,
        gate=gate,
        tokens=await reader.token_counts(),
        helius=helius,
        activity_chart=activity_chart,
        usage_chart=usage_chart,
    )


async def wallet(reader: DashboardReader, config: AppConfig) -> WalletView:
    address = config.collector.test_wallet.address
    rows = [] if address is None else await reader.wallet_transactions(address, WALLET_ROWS)
    return WalletView(
        address=address,
        poll_seconds=config.collector.test_wallet.poll_seconds,
        rows=rows,
        total_sol=sum((r.sol_delta for r in rows), Decimal(0)),
        total_fees_sol=sum((r.fee_sol for r in rows), Decimal(0)),
    )


async def pnl(reader: DashboardReader, config: AppConfig, mode: TradeMode) -> PnlView:
    dash = config.dashboard
    results = [trade_result(t) for t in await reader.trades(mode)]
    open_ = [r for r in results if r.trade.status is TradeStatus.OPEN]
    closed = sorted(
        (r for r in results if r.trade.status is TradeStatus.CLOSED),
        key=lambda r: r.trade.closed_at or r.trade.opened_at,
        reverse=True,
    )
    summary = performance(closed_results_brl(results))
    points = await reader.bankroll(mode)
    drawdown = max_drawdown([p.balance_brl for p in points])
    gate = PaperGate(
        min_trades=dash.paper_gate_min_trades,
        max_drawdown_pct=dash.paper_gate_max_drawdown_pct,
        trades_ok=summary.trades >= dash.paper_gate_min_trades,
        expectancy_ok=summary.expectancy is not None and summary.expectancy > 0,
        drawdown_ok=drawdown is not None and drawdown.pct <= dash.paper_gate_max_drawdown_pct,
    )
    bankroll_chart = {
        "labels": [_label(p.ts, "%d/%m %H:%M") for p in points],
        "series": [{"label": "Banca (R$)", "data": [str(p.balance_brl) for p in points]}],
    }
    return PnlView(mode, open_, closed, summary, drawdown, gate, bankroll_chart)


CSV_COLUMNS = (
    "id",
    "modo",
    "mint",
    "simbolo",
    "status",
    "aberta_em_utc",
    "fechada_em_utc",
    "motivo_saida",
    "tokens_comprados",
    "sol_compra",
    "brl_compra",
    "preco_medio_entrada_sol",
    "tokens_vendidos",
    "sol_venda",
    "brl_venda",
    "preco_medio_saida_sol",
    "custos_sol",
    "custos_brl",
    "custos_estimados",
    "resultado_sol",
    "resultado_brl",
    "motivo_entrada",
)


def _csv_safe(value: str | None) -> str:
    """Evita injeção de fórmula ao abrir o CSV numa planilha."""
    if not value:
        return ""
    return "'" + value if value[0] in "=+-@\t\r" else value


def trades_csv(results: Sequence[TradeResult]) -> str:
    """Todas as operações (RF6.6). Números com ponto decimal, horários em UTC ISO."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    for r in results:
        t = r.trade
        writer.writerow(
            [
                t.id,
                t.mode.value,
                t.mint,
                _csv_safe(t.symbol),
                t.status.value,
                t.opened_at.isoformat(),
                t.closed_at.isoformat() if t.closed_at else "",
                t.exit_reason.value if t.exit_reason else "",
                r.buy.tokens,
                r.buy.sol,
                r.buy.brl,
                r.buy.avg_price_sol if r.buy.avg_price_sol is not None else "",
                r.sell.tokens,
                r.sell.sol,
                r.sell.brl,
                r.sell.avg_price_sol if r.sell.avg_price_sol is not None else "",
                r.costs_sol,
                r.costs_brl,
                "sim" if r.has_estimates else "nao",
                r.result_sol,
                r.result_brl,
                _csv_safe(t.entry_reason),
            ]
        )
    return buffer.getvalue()


async def pnl_csv(reader: DashboardReader, mode: TradeMode) -> str:
    return trades_csv([trade_result(t) for t in await reader.trades(mode)])

"""Monta o conteúdo de cada tela a partir das consultas. Sem HTTP nem HTML aqui."""

from __future__ import annotations

import csv
import io
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from botsolana.collector.windows import active_window, billing_cycle
from botsolana.core.clock import to_local
from botsolana.core.config import AppConfig, CollectionWindow
from botsolana.core.enums import TradeMode, TradeStatus
from botsolana.dashboard.metrics import Drawdown, Performance, max_drawdown, performance
from botsolana.dashboard.pnl import TradeResult, closed_results_brl, trade_result
from botsolana.dashboard.queries import (
    DashboardReader,
    GapOverview,
    ScreenerEvaluation,
    ScreenerTokenRow,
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
from botsolana.screener.rules import Criterion, Outcome, screener_version

EXPECTED_SERVICES = ("collector", "screener", "paper")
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
    cycle_start: date
    month_credits: int  # no ciclo de cobrança atual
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
        beats.get(COLLECTOR),
        now,
        stale_after=stale,
        target_hours=dash.gate_continuous_hours,
        suspended_until=gaps.last_suspension_end,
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
    helius_config = config.providers.helius
    cycle_start = billing_cycle(now, helius_config.billing_cycle_day)[0].date()
    usage = await reader.provider_usage(
        HELIUS, min(today - timedelta(days=USAGE_DAYS), cycle_start)
    )
    helius = HeliusView(
        today=next((u for u in usage if u.day == today), None),
        cycle_start=cycle_start,
        month_credits=sum(u.credits for u in usage if u.day >= cycle_start),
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


# ---------------------------------------------------------------- screener (RF2; gate da Fase 1)

SCREENER_ROWS = 300
SCREENER_HISTORY = 200
CRITERION_LABELS: dict[Criterion, str] = {
    Criterion.MINT_AUTHORITY: "Mint authority",
    Criterion.FREEZE_AUTHORITY: "Freeze authority",
    Criterion.LIQUIDITY: "Liquidez",
    Criterion.TOP10: "Top 10",
    Criterion.CREATOR: "Criador",
    Criterion.INSIDER_PCT: "Insiders",
    Criterion.INSIDER_NETWORKS: "Redes de insiders",
    Criterion.EXTENSIONS: "Extensões",
    Criterion.SNAPSHOT_AGE: "Idade do snapshot",
}


class ScreenerFilter(StrEnum):
    ALL = "all"
    APPROVED = "approved"  # aprovado ao menos uma vez
    REJECTED = "rejected"  # nunca aprovado


@dataclass(frozen=True, slots=True)
class CriterionCell:
    label: str
    outcome: str | None  # None: avaliação anterior ao critério existir
    value: str | None
    limit: str | None


@dataclass(frozen=True, slots=True)
class ScreenerRow:
    token: ScreenerTokenRow
    cells: tuple[CriterionCell, ...]

    @property
    def ever_approved(self) -> bool:
        return self.token.approvals > 0

    @property
    def blocking(self) -> list[str]:
        return [c.label for c in self.cells if c.outcome not in (Outcome.PASS.value, None)]


@dataclass(frozen=True, slots=True)
class ScreenerView:
    version: str
    tokens: int
    # Avaliados só por versões anteriores: não contam para o gate nem para a amostra.
    other_version_tokens: int
    evaluations: int
    approved_tokens: int
    gate_min_tokens: int
    sample_size: int
    reasons: list[tuple[str, int]]
    rows: list[ScreenerRow]
    shown: int
    filter: ScreenerFilter
    labels: tuple[str, ...]

    @property
    def approval_pct(self) -> Decimal | None:
        if not self.tokens:
            return None
        return Decimal(self.approved_tokens) * 100 / Decimal(self.tokens)

    @property
    def gate_pct(self) -> Decimal:
        return min(Decimal(100), Decimal(self.tokens) * 100 / Decimal(self.gate_min_tokens))


@dataclass(frozen=True, slots=True)
class ScreenerTokenView:
    token: ScreenerTokenRow
    history: list[tuple[ScreenerEvaluation, tuple[CriterionCell, ...]]]
    ranking: dict[str, Any]


def criterion_cells(criteria: dict[str, Any]) -> tuple[CriterionCell, ...]:
    cells = []
    for criterion, label in CRITERION_LABELS.items():
        result = criteria.get(criterion.value)
        if not isinstance(result, dict):
            cells.append(CriterionCell(label, None, None, None))
            continue
        cells.append(
            CriterionCell(label, result.get("outcome"), result.get("value"), result.get("limit"))
        )
    return tuple(cells)


def rejection_reasons(rows: Sequence[ScreenerRow]) -> list[tuple[str, int]]:
    """Critérios que impediram a aprovação na última avaliação de cada token."""
    counter: Counter[str] = Counter()
    for row in rows:
        if not row.token.last_approved:
            counter.update(row.blocking)
    return counter.most_common()


async def screener(
    reader: DashboardReader, config: AppConfig, view_filter: ScreenerFilter
) -> ScreenerView:
    version = screener_version(config.screener)
    tokens = await reader.screener_tokens(version)
    current = {t.mint for t in tokens}
    older = sum(1 for t in await reader.screener_tokens() if t.mint not in current)
    rows = [ScreenerRow(t, criterion_cells(t.last_criteria)) for t in tokens]
    if view_filter is ScreenerFilter.APPROVED:
        filtered = [r for r in rows if r.ever_approved]
    elif view_filter is ScreenerFilter.REJECTED:
        filtered = [r for r in rows if not r.ever_approved]
    else:
        filtered = rows
    return ScreenerView(
        version=version,
        tokens=len(rows),
        other_version_tokens=older,
        evaluations=sum(t.evaluations for t in tokens),
        approved_tokens=sum(1 for r in rows if r.ever_approved),
        gate_min_tokens=config.dashboard.screener_gate_min_tokens,
        sample_size=config.dashboard.screener_review_sample,
        reasons=rejection_reasons(rows),
        rows=filtered[:SCREENER_ROWS],
        shown=len(filtered),
        filter=view_filter,
        labels=tuple(CRITERION_LABELS.values()),
    )


async def screener_token(reader: DashboardReader, mint: str) -> ScreenerTokenView | None:
    token = next((t for t in await reader.screener_tokens() if t.mint == mint), None)
    if token is None:
        return None
    history = await reader.screener_history(mint, SCREENER_HISTORY)
    ranking = token.last_criteria.get("ranking")
    return ScreenerTokenView(
        token=token,
        history=[(e, criterion_cells(e.criteria)) for e in history],
        ranking=ranking if isinstance(ranking, dict) else {},
    )


def review_sample(
    tokens: Sequence[ScreenerTokenRow], size: int, seed: int
) -> list[tuple[str, ScreenerTokenRow]]:
    """Sorteio reproduzível: `size` aprovados (ao menos uma vez) e `size` nunca aprovados."""
    # Amostra de revisão, não criptografia: precisa ser reproduzível pela semente.
    rng = random.Random(seed)  # noqa: S311  # nosec B311
    ordered = sorted(tokens, key=lambda t: t.mint)
    approved = [t for t in ordered if t.approvals > 0]
    rejected = [t for t in ordered if t.approvals == 0]
    sample = [("aprovado", t) for t in rng.sample(approved, min(size, len(approved)))]
    sample += [("reprovado", t) for t in rng.sample(rejected, min(size, len(rejected)))]
    return sample


REVIEW_COLUMNS = (
    "grupo",
    "mint",
    "simbolo",
    "detectado_em_brasilia",
    "primeira_aprovacao_brasilia",
    "avaliacoes",
    "aprovacoes",
    "ultima_situacao",
    "motivos_ultima_reprovacao",
    "versao",
    "dexscreener",
    "rugcheck",
    "veredito",  # preenchido pelo autor: acertou / errou
    "comentario",
)


def _local(moment: datetime | None) -> str:
    return "" if moment is None else to_local(moment).strftime("%d/%m/%Y %H:%M")


def review_csv(sample: Sequence[tuple[str, ScreenerTokenRow]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(REVIEW_COLUMNS)
    for group, t in sample:
        row = ScreenerRow(t, criterion_cells(t.last_criteria))
        writer.writerow(
            [
                group,
                t.mint,
                _csv_safe(t.symbol),
                _local(t.detected_at),
                _local(t.first_approved_at),
                t.evaluations,
                t.approvals,
                "aprovado" if t.last_approved else "reprovado",
                "; ".join(row.blocking),
                t.last_version,
                f"https://dexscreener.com/solana/{t.mint}",
                f"https://rugcheck.xyz/tokens/{t.mint}",
                "",
                "",
            ]
        )
    return buffer.getvalue()


async def screener_sample_csv(reader: DashboardReader, config: AppConfig, seed: int) -> str:
    """Amostra só da versão atual das regras: a revisão vale para o que está em uso."""
    tokens = await reader.screener_tokens(screener_version(config.screener))
    return review_csv(review_sample(tokens, config.dashboard.screener_review_sample, seed))

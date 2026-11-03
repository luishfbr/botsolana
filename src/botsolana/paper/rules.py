"""Regras de entrada, saída e limites de banca do motor (Regras de negócio; ADR 0023).

Funções puras: o motor junta os dados (banco, cotação) e pergunta aqui o que fazer.

- A banca vive em SOL; os limites em reais usam a cotação SOL/BRL do momento.
- Perda diária: só trades fechados, no dia de `bankroll.daily_reset_timezone`.
- Saídas, na ordem: venda impossível, authority reativada, queda de liquidez,
  corte de perda (ou stop no preço de entrada depois da parcial), parcial em 2x, tempo.
  A saída por tempo vale para a posição toda, inclusive o restante depois da parcial.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from botsolana.core.config import BankrollConfig, EntryConfig, ExitConfig
from botsolana.core.enums import ExitReason
from botsolana.core.money import brl_to_sol, sol_to_brl

HUNDRED = Decimal(100)
ONE = Decimal(1)


# ------------------------------------------------------------------ banca e entrada


@dataclass(frozen=True, slots=True)
class BankrollState:
    free_sol: Decimal  # capital de trade livre (sem a reserva e sem as posições abertas)
    open_cost_sol: Decimal  # custo das posições abertas
    open_positions: int
    trades_today: int  # posições abertas hoje
    realized_today_brl: Decimal  # resultado dos trades fechados hoje
    stopped: bool  # stop da banca já registrado


def trading_day_start(now: datetime, config: BankrollConfig) -> datetime:
    """Início do dia (00:00 no fuso da banca), em UTC."""
    local = now.astimezone(config.reset_zone)
    return datetime.combine(local.date(), time(0), tzinfo=config.reset_zone).astimezone(UTC)


def next_trading_day(now: datetime, config: BankrollConfig) -> datetime:
    """Quando a pausa por perda diária acaba: 00:00 do dia seguinte, em UTC."""
    local = now.astimezone(config.reset_zone).date() + timedelta(days=1)
    return datetime.combine(local, time(0), tzinfo=config.reset_zone).astimezone(UTC)


def trade_size_sol(config: BankrollConfig, sol_brl_rate: Decimal) -> Decimal:
    return brl_to_sol(config.trade_size_brl, sol_brl_rate)


def daily_loss_hit(state: BankrollState, config: BankrollConfig) -> bool:
    return state.realized_today_brl <= -config.max_daily_loss_brl


def bankroll_stop_hit(state: BankrollState, config: BankrollConfig, sol_brl_rate: Decimal) -> bool:
    """Capital de trade (livre + custo das abertas) abaixo do stop da banca."""
    capital_brl = sol_to_brl(state.free_sol + state.open_cost_sol, sol_brl_rate)
    return capital_brl < config.stop_below_brl


def entry_blockers(
    state: BankrollState,
    *,
    bankroll: BankrollConfig,
    entry: EntryConfig,
    sol_brl_rate: Decimal,
    needed_sol: Decimal,
    has_open_position: bool,
    price_impact_pct: Decimal | None,
) -> tuple[str, ...]:
    """Motivos que impedem a entrada (regras 2 a 5). Vazio = pode entrar.

    `needed_sol`: tamanho da posição mais os custos estimados da compra.
    `price_impact_pct`: `None` antes da cotação ou sem rota, e isso também bloqueia.
    """
    reasons: list[str] = []
    if state.stopped or bankroll_stop_hit(state, bankroll, sol_brl_rate):
        reasons.append("stop da banca")
    if daily_loss_hit(state, bankroll):
        reasons.append("perda diária atingida")
    if state.open_positions >= bankroll.max_open_positions:
        reasons.append("máximo de posições abertas")
    if state.trades_today >= bankroll.max_trades_per_day:
        reasons.append("máximo de trades do dia")
    if state.free_sol < needed_sol:
        reasons.append("capital livre insuficiente")
    if has_open_position:
        reasons.append("já há posição aberta no token")
    if price_impact_pct is None:
        reasons.append("sem cotação")
    elif price_impact_pct > entry.max_price_impact_pct:
        reasons.append("impacto de preço acima do máximo")
    return tuple(reasons)


# ------------------------------------------------------------------ saída


@dataclass(frozen=True, slots=True)
class Position:
    entry_price_sol: Decimal  # preço efetivo de compra, SOL por token
    opened_at: datetime
    partial_taken: bool  # a realização parcial em 2x já aconteceu


@dataclass(frozen=True, slots=True)
class MarketCheck:
    """O que o motor sabe do token na checagem."""

    sell_price_sol: Decimal | None  # preço efetivo da cotação de venda; None = sem rota
    no_route_streak: int  # cotações seguidas sem rota, contando esta
    pool_sol_now: Decimal | None  # snapshot mais recente
    pool_sol_recent_max: Decimal | None  # maior pool_sol na janela de emergência
    authority_active: bool  # mint ou freeze authority reativada


@dataclass(frozen=True, slots=True)
class ExitDecision:
    reason: ExitReason
    fraction: Decimal  # fração do saldo atual de tokens a vender


def _all(reason: ExitReason) -> ExitDecision:
    return ExitDecision(reason, ONE)


def _liquidity_dropped(market: MarketCheck, config: ExitConfig) -> bool:
    now, peak = market.pool_sol_now, market.pool_sol_recent_max
    if now is None or peak is None or peak <= 0:
        return False
    return now < peak * (ONE - config.emergency_liquidity_drop_pct / HUNDRED)


def exit_decision(
    position: Position, market: MarketCheck, now: datetime, config: ExitConfig
) -> ExitDecision | None:
    """A primeira saída que vale agora, ou `None` para manter a posição."""
    if market.sell_price_sol is None:
        if market.no_route_streak >= config.sell_failed_after_no_route:
            return _all(ExitReason.SELL_FAILED)
        return None  # sem preço não dá para avaliar as outras saídas
    if market.authority_active:
        return _all(ExitReason.EMERGENCY_AUTHORITY)
    if _liquidity_dropped(market, config):
        return _all(ExitReason.EMERGENCY_LIQUIDITY)

    entry, price = position.entry_price_sol, market.sell_price_sol
    if position.partial_taken:
        if price <= entry:
            return _all(ExitReason.BREAKEVEN_STOP)
    else:
        if price <= entry * (ONE - config.stop_loss_pct / HUNDRED):
            return _all(ExitReason.STOP_LOSS)
        if price >= entry * config.take_profit_multiple:
            return ExitDecision(ExitReason.TAKE_PROFIT_PARTIAL, config.take_profit_sell_fraction)
    if now - position.opened_at >= timedelta(hours=config.max_holding_hours):
        return _all(ExitReason.TIME_EXIT)
    return None

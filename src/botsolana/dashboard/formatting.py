"""Formatação para exibição (padrão brasileiro). Nada aqui entra em cálculo."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from botsolana.core.enums import CostKind, ExitReason, TradeStatus

EXIT_REASONS = {
    ExitReason.STOP_LOSS: "Stop loss",
    ExitReason.TAKE_PROFIT_PARTIAL: "Alvo parcial (2x)",
    ExitReason.BREAKEVEN_STOP: "Stop no preço de entrada",
    ExitReason.TIME_EXIT: "Saída por tempo",
    ExitReason.EMERGENCY_LIQUIDITY: "Emergência: liquidez",
    ExitReason.EMERGENCY_AUTHORITY: "Emergência: autoridade",
    ExitReason.KILL_SWITCH: "Kill switch",
    ExitReason.SELL_FAILED: "Venda impossível",
}

COST_KINDS = {
    CostKind.NETWORK: "Rede",
    CostKind.PRIORITY: "Prioridade",
    CostKind.AGGREGATOR: "Agregador",
    CostKind.POOL: "Pool",
    CostKind.RENT: "Aluguel",
    CostKind.RENT_REFUND: "Devolução de aluguel",
    CostKind.SLIPPAGE_PENALTY: "Penalidade de slippage",
}

# Sinal de menos tipográfico: mais legível que o hífen em tabelas numéricas.
MINUS = "\u2212"

TRADE_STATUS = {TradeStatus.OPEN: "Aberta", TradeStatus.CLOSED: "Fechada"}


def _group(value: Decimal, places: int) -> str:
    quantum = Decimal(1).scaleb(-places)
    text = f"{value.quantize(quantum, rounding=ROUND_HALF_EVEN):,.{places}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def brl(value: Decimal | None) -> str:
    if value is None:
        return "—"
    sign = MINUS if value < 0 else ""
    return f"{sign}R$ {_group(abs(value), 2)}"


def sol(value: Decimal | None, places: int = 6) -> str:
    if value is None:
        return "—"
    sign = MINUS if value < 0 else ""
    return f"{sign}{_group(abs(value), places)} SOL"


def number(value: Decimal | int | None, places: int = 0) -> str:
    if value is None:
        return "—"
    sign = MINUS if value < 0 else ""
    return sign + _group(abs(Decimal(value)), places)


def pct(value: Decimal | None, places: int = 1) -> str:
    return "—" if value is None else f"{number(value, places)}%"


def duration(value: timedelta) -> str:
    total = int(value.total_seconds())
    hours, rest = divmod(total, 3600)
    return f"{hours}h {rest // 60:02d}min"

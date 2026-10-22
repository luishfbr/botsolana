"""Resultado por trade (RF6.1) a partir das execuções e dos custos, sem I/O.

- SOL: vendas - compras - custos. A devolução de aluguel é um custo negativo.
- BRL: a mesma conta com o valor em BRL de cada linha, cada uma na cotação do
  seu momento (é o valor gravado; nada é reconvertido na exibição).
- Preço efetivo médio = SOL da perna ÷ tokens da perna.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from botsolana.core.enums import CostKind, ExitReason, FillSide, TradeMode, TradeStatus

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class FillRow:
    side: FillSide
    ts: datetime
    reason: ExitReason | None
    token_amount: Decimal
    sol_amount: Decimal
    brl_amount: Decimal
    effective_price_sol: Decimal
    quoted_price_sol: Decimal | None
    price_impact_pct: Decimal | None
    tx_hash: str | None


@dataclass(frozen=True, slots=True)
class CostRow:
    kind: CostKind
    is_estimate: bool
    sol_amount: Decimal
    brl_amount: Decimal


@dataclass(frozen=True, slots=True)
class TradeRow:
    id: int
    mode: TradeMode
    mint: str
    symbol: str | None
    status: TradeStatus
    opened_at: datetime
    closed_at: datetime | None
    exit_reason: ExitReason | None
    entry_reason: str | None
    fills: tuple[FillRow, ...]
    costs: tuple[CostRow, ...]
    criteria: dict[str, Any] | None = None  # checklist do screener (RF6.5)


@dataclass(frozen=True, slots=True)
class Leg:
    tokens: Decimal = ZERO
    sol: Decimal = ZERO
    brl: Decimal = ZERO

    @property
    def avg_price_sol(self) -> Decimal | None:
        return self.sol / self.tokens if self.tokens else None


@dataclass(frozen=True, slots=True)
class TradeResult:
    trade: TradeRow
    buy: Leg
    sell: Leg
    costs_sol: Decimal
    costs_brl: Decimal
    costs_by_kind: dict[CostKind, Decimal] = field(default_factory=dict)  # em SOL
    has_estimates: bool = False

    @property
    def result_sol(self) -> Decimal:
        return self.sell.sol - self.buy.sol - self.costs_sol

    @property
    def result_brl(self) -> Decimal:
        return self.sell.brl - self.buy.brl - self.costs_brl

    @property
    def tokens_held(self) -> Decimal:
        return self.buy.tokens - self.sell.tokens


def _leg(fills: Sequence[FillRow], side: FillSide) -> Leg:
    chosen = [f for f in fills if f.side is side]
    return Leg(
        tokens=sum((f.token_amount for f in chosen), ZERO),
        sol=sum((f.sol_amount for f in chosen), ZERO),
        brl=sum((f.brl_amount for f in chosen), ZERO),
    )


def trade_result(trade: TradeRow) -> TradeResult:
    by_kind: dict[CostKind, Decimal] = {}
    for cost in trade.costs:
        by_kind[cost.kind] = by_kind.get(cost.kind, ZERO) + cost.sol_amount
    return TradeResult(
        trade=trade,
        buy=_leg(trade.fills, FillSide.BUY),
        sell=_leg(trade.fills, FillSide.SELL),
        costs_sol=sum((c.sol_amount for c in trade.costs), ZERO),
        costs_brl=sum((c.brl_amount for c in trade.costs), ZERO),
        costs_by_kind=by_kind,
        has_estimates=any(c.is_estimate for c in trade.costs),
    )


def closed_results_brl(results: Sequence[TradeResult]) -> list[Decimal]:
    """Resultados em BRL dos trades fechados, na ordem de fechamento."""
    closed = [(r.trade.closed_at, r.result_brl) for r in results if r.trade.closed_at is not None]
    return [value for _, value in sorted(closed, key=lambda item: item[0])]

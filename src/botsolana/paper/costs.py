"""Custos estimados de cada execução simulada (RF3.3; ADR 0022). Funções puras.

- Valores em SOL; a conversão para BRL acontece ao gravar, com a cotação do momento.
- A taxa do pool e a do agregador já vêm descontadas na cotação do Jupiter: entram no
  preço efetivo, não aqui, para não contar duas vezes no P&L.
- O aluguel da conta do token sai na compra e volta na venda total. Venda impossível
  (RF3.4) não devolve: a conta fica com saldo e não pode ser fechada.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from botsolana.core.config import CostsConfig
from botsolana.core.enums import CostKind
from botsolana.core.money import LAMPORTS_PER_SOL, quantize_sol

HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class CostEstimate:
    kind: CostKind
    sol_amount: Decimal  # negativo só na devolução do aluguel


def _per_transaction(config: CostsConfig) -> tuple[CostEstimate, ...]:
    network = Decimal(config.network_fee_lamports * config.signatures_per_tx) / LAMPORTS_PER_SOL
    return (
        CostEstimate(CostKind.NETWORK, quantize_sol(network)),
        CostEstimate(CostKind.PRIORITY, quantize_sol(config.priority_fee_sol)),
    )


def _penalty(sol_value: Decimal, config: CostsConfig) -> CostEstimate:
    return CostEstimate(
        CostKind.SLIPPAGE_PENALTY, quantize_sol(sol_value * config.slippage_penalty_pct / HUNDRED)
    )


def buy_costs(sol_in: Decimal, config: CostsConfig) -> tuple[CostEstimate, ...]:
    """Custos de uma compra que gasta `sol_in` SOL."""
    if sol_in <= 0:
        raise ValueError("sol_in deve ser positivo")
    return (
        *_per_transaction(config),
        CostEstimate(CostKind.RENT, quantize_sol(config.token_account_rent_sol)),
        _penalty(sol_in, config),
    )


def sell_costs(
    sol_out: Decimal, config: CostsConfig, *, closes_account: bool
) -> tuple[CostEstimate, ...]:
    """Custos de uma venda que recebe `sol_out` SOL; `closes_account` na venda total."""
    if sol_out < 0:
        raise ValueError("sol_out não pode ser negativo")
    costs = (*_per_transaction(config), _penalty(sol_out, config))
    if closes_account:
        refund = CostEstimate(CostKind.RENT_REFUND, -quantize_sol(config.token_account_rent_sol))
        return (*costs, refund)
    return costs


def total_sol(costs: tuple[CostEstimate, ...]) -> Decimal:
    return sum((c.sol_amount for c in costs), Decimal(0))

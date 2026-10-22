"""Métricas de desempenho do RF6.2 e do gate da Fase 2, sempre em `Decimal`.

- Resultado de um trade = resultado líquido, já com todos os custos.
- Taxa de acerto = trades com resultado > 0 sobre o total de trades fechados.
  Um trade que fecha exatamente no zero não conta como acerto.
- Expectativa = média do resultado por trade (o gate exige > 0 após custos).
- Drawdown máximo = maior queda percentual da banca a partir de um pico anterior
  (o gate exige ≤ 30%).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class Drawdown:
    peak: Decimal
    trough: Decimal
    pct: Decimal  # 0 a 100


@dataclass(frozen=True, slots=True)
class Performance:
    trades: int
    wins: int
    win_rate_pct: Decimal | None
    expectancy: Decimal | None
    total: Decimal


def performance(results: Sequence[Decimal]) -> Performance:
    """Resumo dos trades fechados; taxas ficam `None` sem nenhum trade."""
    trades = len(results)
    wins = sum(1 for r in results if r > 0)
    total = sum(results, Decimal(0))
    if trades == 0:
        return Performance(0, 0, None, None, total)
    return Performance(
        trades=trades,
        wins=wins,
        win_rate_pct=Decimal(wins) * HUNDRED / trades,
        expectancy=total / trades,
        total=total,
    )


def max_drawdown(balances: Sequence[Decimal]) -> Drawdown | None:
    """Maior queda a partir de um pico, na ordem em que os saldos aconteceram."""
    if not balances:
        return None
    peak = balances[0]
    worst = Drawdown(peak=peak, trough=peak, pct=Decimal(0))
    for balance in balances:
        if balance > peak:
            peak = balance
            continue
        if peak <= 0:
            continue
        pct = (peak - balance) * HUNDRED / peak
        if pct > worst.pct:
            worst = Drawdown(peak=peak, trough=balance, pct=pct)
    return worst

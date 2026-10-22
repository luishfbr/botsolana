"""Valores monetários com `Decimal`.

Regras (CLAUDE.md §4):
- `float` nunca entra em cálculo de dinheiro: a conversão é recusada.
- BRL é arredondado em centavos; SOL em lamports (9 casas).
- Toda conversão BRL ↔ SOL recebe a cotação explicitamente, para que ela possa ser gravada.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Annotated

from pydantic import BeforeValidator

BRL_QUANTUM = Decimal("0.01")
SOL_QUANTUM = Decimal("0.000000001")  # 1 lamport
LAMPORTS_PER_SOL = 1_000_000_000


class MoneyError(ValueError):
    """Valor monetário inválido."""


def to_decimal(value: object) -> Decimal:
    """Converte para `Decimal`, recusando `float` e valores não finitos."""
    if isinstance(value, bool):
        raise MoneyError("booleano não é valor monetário")
    if isinstance(value, float):
        raise MoneyError(
            f"float não é aceito em dinheiro ({value!r}); use str ou Decimal "
            "para evitar erro de arredondamento"
        )
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int | str):
        try:
            result = Decimal(value.strip() if isinstance(value, str) else value)
        except InvalidOperation as exc:
            raise MoneyError(f"valor monetário inválido: {value!r}") from exc
    else:
        raise MoneyError(f"tipo não suportado para dinheiro: {type(value).__name__}")
    if not result.is_finite():
        raise MoneyError(f"valor monetário não finito: {value!r}")
    return result


def quantize_brl(value: Decimal) -> Decimal:
    """Arredonda para centavos (arredondamento bancário)."""
    return value.quantize(BRL_QUANTUM, rounding=ROUND_HALF_EVEN)


def quantize_sol(value: Decimal) -> Decimal:
    """Trunca para lamports: nunca arredonda para cima uma quantidade a gastar."""
    return value.quantize(SOL_QUANTUM, rounding=ROUND_DOWN)


def _require_positive_rate(sol_brl_rate: Decimal) -> None:
    if sol_brl_rate <= 0:
        raise MoneyError(f"cotação SOL/BRL deve ser positiva: {sol_brl_rate}")


def brl_to_sol(amount_brl: Decimal, sol_brl_rate: Decimal) -> Decimal:
    """Converte BRL em SOL pela cotação informada (BRL por 1 SOL)."""
    _require_positive_rate(sol_brl_rate)
    return quantize_sol(amount_brl / sol_brl_rate)


def sol_to_brl(amount_sol: Decimal, sol_brl_rate: Decimal) -> Decimal:
    """Converte SOL em BRL pela cotação informada (BRL por 1 SOL)."""
    _require_positive_rate(sol_brl_rate)
    return quantize_brl(amount_sol * sol_brl_rate)


def sol_to_lamports(amount_sol: Decimal) -> int:
    return int(quantize_sol(amount_sol) * LAMPORTS_PER_SOL)


def lamports_to_sol(lamports: int) -> Decimal:
    return Decimal(lamports) / LAMPORTS_PER_SOL


# Tipo para modelos Pydantic: aceita str/int/Decimal, recusa float.
StrictDecimal = Annotated[Decimal, BeforeValidator(to_decimal)]

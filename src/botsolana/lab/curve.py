"""Matemática de produto constante da curva do pump.fun e do pool do PumpSwap (ADR 0025).

Funções puras, em inteiros (lamports e unidades brutas do token), como no programa:
o arredondamento é sempre a favor do pool, então a simulação nunca recebe mais do que
receberia de verdade.

- Compra: a taxa sai do SOL que entra; o resto troca pelas reservas.
- Venda: a troca devolve SOL bruto; a taxa sai desse valor.
- Na curva, o que sai é limitado pelas reservas reais.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from botsolana.core.money import LAMPORTS_PER_SOL

BPS = 10_000
TOKEN_DECIMALS = 6
# Valores do pump.fun na criação de um token comum (conferidos em 30/10/2026).
DEFAULT_TOTAL_SUPPLY = 1_000_000_000 * 10**TOKEN_DECIMALS
DEFAULT_INITIAL_REAL_TOKENS = 793_100_000 * 10**TOKEN_DECIMALS


@dataclass(frozen=True, slots=True)
class Reserves:
    """Reservas usadas na troca. `real_*` só existe na curva (`None` no pool)."""

    sol: int  # lamports (virtuais na curva)
    tokens: int  # unidades brutas (virtuais na curva)
    real_sol: int | None = None
    real_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class Swap:
    sol: int  # lamports: gastos na compra, recebidos na venda (já sem a taxa)
    tokens: int  # unidades brutas
    fee: int  # lamports


def _require_positive(reserves: Reserves) -> None:
    if reserves.sol <= 0 or reserves.tokens <= 0:
        raise ValueError("reservas devem ser positivas")


def buy(reserves: Reserves, sol_in: int, fee_bps: int) -> Swap:
    """Compra gastando `sol_in` lamports, taxa incluída."""
    _require_positive(reserves)
    if sol_in <= 0:
        raise ValueError("sol_in deve ser positivo")
    net = sol_in * BPS // (BPS + fee_bps)
    tokens = reserves.tokens * net // (reserves.sol + net)
    if reserves.real_tokens is not None:
        tokens = min(tokens, reserves.real_tokens)
    return Swap(sol=sol_in, tokens=tokens, fee=sol_in - net)


def sell(reserves: Reserves, tokens_in: int, fee_bps: int) -> Swap:
    """Venda de `tokens_in` unidades brutas; `sol` é o líquido recebido."""
    _require_positive(reserves)
    if tokens_in <= 0:
        raise ValueError("tokens_in deve ser positivo")
    gross = reserves.sol * tokens_in // (reserves.tokens + tokens_in)
    if reserves.real_sol is not None:
        gross = min(gross, reserves.real_sol)
    fee = -(-gross * fee_bps // BPS)  # arredonda a taxa para cima
    return Swap(sol=max(gross - fee, 0), tokens=tokens_in, fee=fee)


def price_sol(reserves: Reserves) -> Decimal:
    """Preço à vista em SOL por token inteiro."""
    _require_positive(reserves)
    lamports_per_raw = Decimal(reserves.sol) / Decimal(reserves.tokens)
    return lamports_per_raw * Decimal(10**TOKEN_DECIMALS) / LAMPORTS_PER_SOL


def market_cap_sol(reserves: Reserves, total_supply: int = DEFAULT_TOTAL_SUPPLY) -> Decimal:
    return price_sol(reserves) * Decimal(total_supply).scaleb(-TOKEN_DECIMALS)


def progress_pct(
    real_tokens: int, initial_real_tokens: int = DEFAULT_INITIAL_REAL_TOKENS
) -> Decimal:
    """Quanto da curva já foi vendido (0 a 100)."""
    if initial_real_tokens <= 0:
        raise ValueError("initial_real_tokens deve ser positivo")
    sold = max(initial_real_tokens - real_tokens, 0)
    return min(Decimal(sold) * 100 / Decimal(initial_real_tokens), Decimal(100))

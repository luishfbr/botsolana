"""Filtros de entrada e regras de saída das estratégias do laboratório (ADR 0025).

Funções puras: o motor junta token, posição e relógio e pergunta aqui o que fazer.

- Entrada: devolve os motivos que impedem a entrada; vazio = pode entrar. Os filtros
  baratos vêm antes, para que o top 10 (que ordena saldos) só rode quando precisa.
  Aba soon: token na curva. Aba migrated: token no pool do PumpSwap, visto desde a
  criação (sem isso holders, top 10 e dev ficam incompletos).
- Saída, na ordem: sem trades, corte de perda (ou stop na entrada depois da parcial),
  alvo (parcial ou total; no preço ou líquido) e tempo.
- Carteiras vencedoras (ADR 0030): o filtro roda por último, porque consulta o livro.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from botsolana.lab.config import EntryFilters, ExitRules
from botsolana.lab.ledger import Phase, TokenState

HUNDRED = Decimal(100)
ONE = Decimal(1)
SECONDS_PER_MINUTE = Decimal(60)

Tab = Literal["soon", "migrated"]


class ExitReason(StrEnum):
    STALE = "sem_trades"
    STOP_LOSS = "stop_loss"
    BREAKEVEN = "stop_na_entrada"
    TAKE_PROFIT = "alvo"
    TIME = "tempo"


@dataclass(frozen=True, slots=True)
class ExitDecision:
    reason: ExitReason
    fraction: Decimal  # do saldo restante; 1 = tudo


def _minutes(delta: timedelta) -> Decimal:
    return Decimal(int(delta.total_seconds())) / SECONDS_PER_MINUTE


def _below(name: str, value: Decimal | int | None, limit: Decimal | int | None) -> str | None:
    if limit is None:
        return None
    if value is None:
        return f"{name}: sem dado"
    return f"{name} {value:.2f} < {limit}" if value < limit else None


def _above(name: str, value: Decimal | int | None, limit: Decimal | int | None) -> str | None:
    if limit is None:
        return None
    if value is None:
        return f"{name}: sem dado"
    return f"{name} {value:.2f} > {limit}" if value > limit else None


def entry_blockers(
    token: TokenState,
    filters: EntryFilters,
    now: datetime,
    sol_usd: Decimal | None,
    tab: Tab = "soon",
    smart_wallets: Callable[[], int] | None = None,
) -> list[str]:
    """Motivos que impedem a entrada neste token. Para no primeiro bloco que falhar.

    `smart_wallets`: quantas carteiras vencedoras compraram o token na janela. Só é
    chamado se os outros filtros passaram.
    """
    if not token.seen_from_creation:
        return ["token não visto desde a criação"]
    phase = Phase.CURVE if tab == "soon" else Phase.POOL
    if token.phase is not phase or token.reserves is None:
        return ["fora da curva" if tab == "soon" else "fora do pool"]

    age = token.age(now)
    age_min = _minutes(age) if age is not None else None
    mcap_sol = token.market_cap_sol
    volume_usd = token.volume_sol * sol_usd if sol_usd else None
    mcap_usd = mcap_sol * sol_usd if sol_usd and mcap_sol is not None else None

    cheap = [
        _above("idade_min", age_min, filters.max_age_minutes),
        _below("idade_min", age_min, filters.min_age_minutes),
        _below("volume_usd", volume_usd, filters.min_volume_usd),
        _above("volume_usd", volume_usd, filters.max_volume_usd),
        _below("mcap_usd", mcap_usd, filters.min_market_cap_usd),
        _below("mcap_sol", mcap_sol, filters.min_market_cap_sol),
        _below("pool_sol", token.pool_sol, filters.min_pool_sol),
        _below(
            "min_desde_migracao",
            token.minutes_since_migration(now),
            filters.min_minutes_since_migration,
        ),
        _above(
            "min_desde_migracao",
            token.minutes_since_migration(now),
            filters.max_minutes_since_migration,
        ),
        _above("mcap_usd", mcap_usd, filters.max_market_cap_usd),
        _below("fees_sol", token.fees_sol, filters.min_fees_sol),
        _below("progresso_pct", token.progress_pct, filters.min_progress_pct),
        _above("progresso_pct", token.progress_pct, filters.max_progress_pct),
        _below("holders", token.holders, filters.min_holders),
        _below("queda_do_pico_pct", token.drawdown_pct, filters.min_drawdown_from_peak_pct),
        _above("queda_do_pico_pct", token.drawdown_pct, filters.max_drawdown_from_peak_pct),
    ]
    if filters.min_drawdown_from_high_pct is not None:
        cheap.append(
            _below(
                "queda_da_maxima_pct",
                token.drawdown_from_high_pct(now, filters.high_window_minutes),
                filters.min_drawdown_from_high_pct,
            )
        )
    if filters.min_rebound_pct is not None:
        cheap.append(
            _below(
                "repique_pct",
                token.rebound_pct(now, filters.rebound_window_minutes),
                filters.min_rebound_pct,
            )
        )
    blockers = [b for b in cheap if b]
    if blockers:
        return blockers

    needs_window = (
        filters.min_price_change_pct is not None
        or filters.max_price_change_pct is not None
        or filters.min_net_buys is not None
        or filters.min_trades_in_window is not None
        or filters.min_window_volume_pct_of_mcap is not None
    )
    if needs_window:
        change, buys, sells = token.window(now, filters.window_seconds)
        volume_pct = (
            token.window_volume_sol(now, filters.window_seconds) * HUNDRED / mcap_sol
            if mcap_sol
            else None
        )
        blockers += [
            b
            for b in (
                _below("variacao_pct", change, filters.min_price_change_pct),
                _above("variacao_pct", change, filters.max_price_change_pct),
                _below("compras_menos_vendas", buys - sells, filters.min_net_buys),
                _below("trades_janela", buys + sells, filters.min_trades_in_window),
                _below("volume_janela_pct_mcap", volume_pct, filters.min_window_volume_pct_of_mcap),
            )
            if b
        ]
    if filters.max_top10_pct is not None:
        top10 = _above("top10_pct", token.top10_pct(), filters.max_top10_pct)
        if top10:
            blockers.append(top10)
    if filters.max_dev_pct is not None:
        dev = _above("dev_pct", token.dev_pct(), filters.max_dev_pct)
        if dev:
            blockers.append(dev)
    if filters.min_smart_wallets is not None and not blockers:
        count = smart_wallets() if smart_wallets is not None else None
        smart = _below("vencedoras_compraram", count, filters.min_smart_wallets)
        if smart:
            blockers.append(smart)
    return blockers


def entry_snapshot(token: TokenState, now: datetime, sol_usd: Decimal | None) -> dict[str, str]:
    """Métricas do token no momento da entrada, gravadas para análise posterior."""
    age = token.age(now)
    mcap = token.market_cap_sol
    change, buys, sells = token.window(now, 120)
    change_5m, _, _ = token.window(now, 300)
    volume_5m = token.window_volume_sol(now, 300)
    values: dict[str, object] = {
        "idade_s": int(age.total_seconds()) if age else None,
        "mcap_sol": mcap,
        "mcap_usd": mcap * sol_usd if mcap is not None and sol_usd else None,
        "volume_sol": token.volume_sol,
        "volume_usd": token.volume_sol * sol_usd if sol_usd else None,
        "fees_sol": token.fees_sol,
        "holders": token.holders,
        "top10_pct": token.top10_pct(),
        "dev_pct": token.dev_pct(),
        "progresso_pct": token.progress_pct,
        "variacao_2min_pct": change,
        "queda_do_pico_pct": token.drawdown_pct,
        "compras_2min": buys,
        "vendas_2min": sells,
        "trades": token.trades,
        "sol_usd": sol_usd,
        "variacao_5min_pct": change_5m,
        "volume_5min_pct_mcap": volume_5m * HUNDRED / mcap if mcap else None,
        "pool_sol": token.pool_sol,
        "min_desde_migracao": token.minutes_since_migration(now),
        # Barras do pool (ADR 0030); ausentes na curva.
        "queda_da_maxima_30min_pct": token.drawdown_from_high_pct(now, 30),
        "repique_5min_pct": token.rebound_pct(now, 5),
    }
    return {
        k: (f"{v:.4f}" if isinstance(v, Decimal) else str(v))
        for k, v in values.items()
        if v is not None
    }


def exit_decision(
    *,
    rules: ExitRules,
    multiple: Decimal,
    held: timedelta,
    since_last_trade: timedelta,
    partial_done: bool,
    net_pnl_pct: Decimal | None = None,
) -> ExitDecision | None:
    """`multiple`: preço à vista / preço efetivo de entrada.

    `net_pnl_pct`: resultado da posição se tudo fosse vendido agora, depois de taxas e
    custos. Só usado com `take_profit_net_pct`.
    """
    if _minutes(since_last_trade) >= rules.stale_exit_minutes:
        return ExitDecision(ExitReason.STALE, ONE)
    if partial_done and rules.breakeven_after_partial:
        if multiple <= ONE:
            return ExitDecision(ExitReason.BREAKEVEN, ONE)
    elif multiple <= ONE - rules.stop_loss_pct / HUNDRED:
        return ExitDecision(ExitReason.STOP_LOSS, ONE)
    net_hit = (
        rules.take_profit_net_pct is not None
        and net_pnl_pct is not None
        and net_pnl_pct >= rules.take_profit_net_pct
    )
    if not partial_done and (multiple >= rules.take_profit_multiple or net_hit):
        return ExitDecision(ExitReason.TAKE_PROFIT, rules.take_profit_sell_fraction)
    if _minutes(held) >= rules.max_holding_minutes:
        return ExitDecision(ExitReason.TIME, ONE)
    return None

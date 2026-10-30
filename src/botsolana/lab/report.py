"""Resumo do laboratório no terminal e relatório a partir do SQLite (ADR 0025).

- `live_summary`: o que o processo mostra a cada `report.summary_seconds`.
- `sqlite_report`: `python -m botsolana.lab report`, só leitura, funciona com o bot
  rodando ou parado.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from botsolana.core.clock import BRASILIA
from botsolana.lab.chain.ws import LogsFeed
from botsolana.lab.engine import LabEngine

HUNDRED = Decimal(100)
ZERO = Decimal(0)


def _pct(part: Decimal, whole: Decimal) -> str:
    return f"{part / whole * HUNDRED:+.1f}%" if whole else "—"


def live_summary(engine: LabEngine, feed: LogsFeed, now: datetime) -> str:
    stats = engine.stats
    initial = engine.config.wallet.initial_sol
    status = "conectado" if feed.connected else "DESCONECTADO"
    rate = f"${engine.sol_usd:.2f}" if engine.sol_usd else "sem cotação"
    lag = f"{stats.lag_seconds}s" if stats.lag_seconds is not None else "?"
    lines = [
        f"── {now.astimezone(BRASILIA):%d/%m %H:%M:%S} · feed {status} · atraso {lag}"
        f" · {len(engine.ledger.tokens)} tokens em memória · SOL {rate}"
        f" · {stats.events} eventos · {stats.entries} entradas",
        _market_line(engine, now),
        f"   {'estratégia':<24}{'patrimônio':>12}{'resultado':>11}{'fechados':>10}"
        f"{'acerto':>8}{'abertas':>9}",
    ]
    for name, wallet in sorted(engine.wallets.items()):
        marked = engine.marked_equity(wallet)
        hit = f"{wallet.wins / wallet.closed * 100:.0f}%" if wallet.closed else "—"
        flags = " (stop)" if wallet.stopped else ""
        if wallet.day is not None:
            flags += f" dia {wallet.day_pnl_pct(marked):+.1f}%"
        if wallet.day_stop:
            flags += f" ({wallet.day_stop.replace('_', ' ')})"
        if name not in engine.config.strategies or not engine.config.strategies[name].enabled:
            flags += " (pausada)"
        lines.append(
            f"   {name[:24]:<24}{marked:>12.4f}{_pct(marked - initial, initial):>11}"
            f"{wallet.closed:>10}{hit:>8}{len(wallet.open):>9}{flags}"
        )
    return "\n".join(lines)


def _market_line(engine: LabEngine, now: datetime) -> str:
    m = engine.market_snapshot(now)

    def get(key: str, fmt: str) -> str:
        return format(Decimal(m[key]), fmt) if key in m else "?"

    ref = (
        f" · ref últimos {m['mercado_ref_n']}: {get('mercado_ref_media_pct', '+.1f')}%"
        f" (acerto {get('mercado_ref_acerto_pct', '.0f')}%)"
        if "mercado_ref_n" in m
        else ""
    )
    return (
        f"   mercado: {get('mercado_criacoes_min', '.1f')} criações/min"
        f" · {get('mercado_migracoes_min', '.2f')} migrações/min"
        f" · {get('mercado_volume_sol_min', '.0f')} SOL/min na curva"
        f" · {get('mercado_pct_chegam_mcap', '.1f')}% chegam a $9k{ref}"
    )


def sqlite_report(path: Path, initial_sol: Decimal, last: int = 15) -> str:
    if not path.exists():
        return f"Nenhum dado ainda em {path}."
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT strategy, symbol, mint, opened_at, closed_at, exit_reason, cost_sol,"
            " proceeds_sol FROM positions ORDER BY id"
        ).fetchall()
    finally:
        db.close()
    per: dict[str, list[tuple[Decimal, Decimal, str | None]]] = defaultdict(list)
    for strategy, _sym, _mint, _opened, closed, reason, cost, proceeds in rows:
        per[strategy].append((Decimal(cost), Decimal(proceeds), reason if closed else None))

    lines = [
        f"{'estratégia':<24}{'trades':>8}{'abertas':>9}{'acerto':>8}{'P&L SOL':>11}"
        f"{'P&L médio':>11}{'banca':>9}",
    ]
    for strategy, items in sorted(per.items()):
        closed = [(c, p) for c, p, r in items if r is not None]
        pnl = sum((p - c for c, p in closed), ZERO)
        wins = sum(1 for c, p in closed if p > c)
        avg = sum(((p - c) / c for c, p in closed), ZERO) / len(closed) if closed else ZERO
        hit = f"{wins / len(closed) * 100:.0f}%" if closed else "—"
        lines.append(
            f"{strategy[:24]:<24}{len(closed):>8}{len(items) - len(closed):>9}{hit:>8}"
            f"{pnl:>+11.4f}{avg * HUNDRED:>+10.1f}%{_pct(pnl, initial_sol):>9}"
        )
    lines.append("")
    lines.append(f"Últimos {last} trades fechados:")
    closed_rows = [r for r in rows if r[4] is not None][-last:]
    for strategy, symbol, mint, _opened, closed_at, reason, cost, proceeds in closed_rows:
        when = datetime.fromisoformat(closed_at).astimezone(BRASILIA)
        result = Decimal(proceeds) - Decimal(cost)
        lines.append(
            f"  {when:%d/%m %H:%M}  {strategy[:22]:<22} {(symbol or mint[:6])[:12]:<12}"
            f" {reason:<16} {result:+.4f} SOL ({_pct(result, Decimal(cost))})"
        )
    return "\n".join(lines)

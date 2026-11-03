"""Resumo do laboratório no terminal e relatório a partir do SQLite (ADR 0025).

- `live_summary`: o que o processo mostra a cada `report.summary_seconds`.
- `sqlite_report`: `python -m botsolana.lab report`, só leitura, funciona com o bot
  rodando ou parado.
- `daily_report`: `python -m botsolana.lab report dias [arquivo]`, o resultado por dia
  de Brasília de cada carteira e do portfólio (a soma de todas), para medir se
  diversificar reduz a variação (ADR 0030).
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from statistics import pstdev

from botsolana.core.clock import BRASILIA
from botsolana.lab.chain.ws import LogsFeed
from botsolana.lab.engine import LabEngine
from botsolana.lab.regime import MIN_GROUP, summarize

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
        f"\n   livro: {len(engine.ledger.smart)} carteiras · {engine.deep_pools} pools fundos"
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


def _day(moment: str) -> date:
    return datetime.fromisoformat(moment).astimezone(BRASILIA).date()


def daily_report(paths: list[Path], initial_sol: Decimal) -> str:
    """Resultado por dia (abertura do trade, horário de Brasília) e o do portfólio.

    Aceita vários bancos (ex.: um por dia da mesma rodada); as estratégias de mesmo nome
    são somadas.
    """
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        return f"Nenhum dado ainda em {', '.join(missing)}."
    rows: list[tuple[str, str, str, str, str]] = []
    for path in paths:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows += db.execute(
                "SELECT strategy, mint, opened_at, cost_sol, proceeds_sol FROM positions"
                " WHERE closed_at IS NOT NULL ORDER BY id"
            ).fetchall()
        finally:
            db.close()
    if not rows:
        return "Nenhum trade fechado."
    # (estratégia, dia) -> token -> resultados %; e o P&L em SOL do dia.
    tokens: dict[tuple[str, date], dict[str, list[Decimal]]] = defaultdict(
        lambda: defaultdict(list)
    )
    pnl: dict[tuple[str, date], Decimal] = defaultdict(Decimal)
    for strategy, mint, opened, cost, proceeds in rows:
        key = (strategy, _day(opened))
        tokens[key][mint].append((Decimal(proceeds) / Decimal(cost) - 1) * HUNDRED)
        pnl[key] += Decimal(proceeds) - Decimal(cost)
    strategies = sorted({s for s, _ in tokens})
    days = sorted({d for _, d in tokens})

    lines = [
        "Por dia de Brasília (abertura do trade). Média por token, IC 95% por bootstrap.",
        f"Banca = P&L do dia sobre {initial_sol} SOL.",
        "",
        f"{'estratégia':<24}{'dia':>7}{'tokens':>8}{'acerto':>8}{'média':>9}"
        f"{'IC 95%':>18}{'banca':>9}",
    ]
    daily: dict[str, list[Decimal]] = {}
    for strategy in strategies:
        daily[strategy] = []
        for day in days:
            per_token = tokens.get((strategy, day))
            change = pnl.get((strategy, day), ZERO) / initial_sol * HUNDRED
            daily[strategy].append(change)
            if not per_token:
                continue
            means = [sum(v, ZERO) / len(v) for v in per_token.values()]
            wins = sum(1 for m in means if m > 0)
            interval = "—"
            if len(means) >= MIN_GROUP:
                s = summarize(means)
                interval = f"[{s.low:+.1f}; {s.high:+.1f}]"
            mean = sum(means, ZERO) / len(means)
            hit = wins * 100 / len(means)
            lines.append(
                f"{strategy[:24]:<24}{f'{day:%d/%m}':>7}{len(means):>8}{hit:>7.0f}%"
                f"{mean:>+8.1f}%{interval:>18}{change:>+8.1f}%"
            )
    portfolio = [
        sum((daily[s][i] for s in strategies), ZERO) / len(strategies) for i in range(len(days))
    ]
    lines += [
        "",
        f"Portfólio: as {len(strategies)} carteiras juntas, banca de"
        f" {initial_sol * len(strategies)} SOL.",
        f"{'':<24}"
        + "".join(f"{day:%d/%m}".rjust(9) for day in days)
        + f"{'pior dia':>10}{'desvio':>9}",
    ]
    for label, series in [*((s, daily[s]) for s in strategies), ("PORTFÓLIO", portfolio)]:
        spread = Decimal(str(pstdev(float(v) for v in series))) if len(series) > 1 else ZERO
        lines.append(
            f"{label[:24]:<24}"
            + "".join(f"{v:>+8.1f}%" for v in series)
            + f"{min(series):>+9.1f}%{spread:>8.1f}%"
        )
    lines.append("")
    lines.append(
        "Desvio = desvio padrão da banca por dia. Diversificar ajuda se o do portfólio"
        " fica abaixo do de cada carteira sem piorar a média."
    )
    return "\n".join(lines)

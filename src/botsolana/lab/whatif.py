"""E se a saída fosse outra? Refaz saídas sobre o caminho de preço gravado (ADR 0025).

`python -m botsolana.lab whatif [estratégia]`. Usa só posições com caminho gravado
(`positions.path_json`, ver `lab/paths.py`).

É uma estimativa:
- a saída é disparada no primeiro ponto do caminho que cruza o stop ou o alvo, ou no
  tempo máximo; a execução usa o múltiplo vigente `delay_ms` depois, como no motor;
- o valor de venda é o preço à vista menos a taxa do trade (a do fill de compra; a
  da curva quando falta), sem o impacto da nossa própria venda (~0,3% para 0,25 SOL),
  e com os custos do `lab.yaml`;
- o alvo líquido (`take_profit_net_pct`, ADR 0030) vira o múltiplo que rende esse %
  com a taxa e os custos do trade;
- os pontos do caminho são guardados a cada 2% de variação, então um cruzamento de
  poucos % pode passar despercebido.

A calibração compara a estimativa com o resultado real usando a saída que cada posição
de fato teve, e mostra quanto confiar no resto da tabela.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from itertools import product
from pathlib import Path

from botsolana.lab.config import ExitRules, LabConfig
from botsolana.lab.paths import parse_path
from botsolana.paper.costs import buy_costs, sell_costs, total_sol

HUNDRED = Decimal(100)
ONE = Decimal(1)
CURVE_FEE = Decimal("0.0125")  # 0,95% protocolo + 0,30% criador (eventos de 30/10)
NET_TARGETS = (Decimal(3), Decimal(5), Decimal(8))  # alvos líquidos (%) da grade
BISECTION_STEPS = 40
MAX_MULTIPLE = Decimal(100)
STOPS = (Decimal(10), Decimal(15), Decimal(20), Decimal(25), Decimal(35))
TARGETS = (Decimal("1.2"), Decimal("1.3"), Decimal("1.5"), Decimal(2), Decimal(3))
MAX_MINUTES = (2, 5, 10)


@dataclass(frozen=True, slots=True)
class Trade:
    strategy: str
    actual_pnl_pct: Decimal
    rules: ExitRules
    path: list[tuple[int, Decimal]]
    fee: Decimal = CURVE_FEE  # fração cobrada pela curva ou pelo pool em cada lado


@dataclass(frozen=True, slots=True)
class Result:
    stop_pct: Decimal
    target: str  # "1.3x" ou "5% líq"
    max_minutes: int
    n: int
    mean_pct: Decimal
    hit_rate: Decimal


def exit_multiple(
    path: list[tuple[int, Decimal]],
    *,
    stop_pct: Decimal,
    target: Decimal,
    max_ms: int,
    delay_ms: int,
) -> Decimal:
    """Múltiplo em que a posição seria vendida."""
    floor = ONE - stop_pct / HUNDRED
    trigger = None
    for ms, multiple in path:
        if ms >= max_ms:
            trigger = max_ms
            break
        if multiple <= floor or multiple >= target:
            trigger = ms
            break
    if trigger is None:  # caminho acabou antes de qualquer saída: vende no último ponto
        trigger = min(max_ms, path[-1][0])
    execute_at = trigger + delay_ms
    current = path[0][1]
    for ms, multiple in path:
        if ms > execute_at:
            break
        current = multiple
    return current


def pnl_pct(multiple: Decimal, config: LabConfig, fee: Decimal = CURVE_FEE) -> Decimal:
    """Resultado de uma posição vendida inteira no `multiple`, com taxas e custos."""
    size = config.wallet.trade_size_sol
    costs = config.execution.costs
    cost = size + total_sol(buy_costs(size, costs))
    net = size * multiple * (ONE - fee)
    proceeds = net - total_sol(sell_costs(net, costs, closes_account=True))
    return (proceeds / cost - ONE) * HUNDRED


def net_target_multiple(net_pct: Decimal, config: LabConfig, fee: Decimal = CURVE_FEE) -> Decimal:
    """Menor múltiplo que rende `net_pct` depois de taxas e custos (o resultado cresce
    com o múltiplo, então a bisseção basta)."""
    low, high = ONE, MAX_MULTIPLE
    for _ in range(BISECTION_STEPS):
        middle = (low + high) / 2
        if pnl_pct(middle, config, fee) >= net_pct:
            high = middle
        else:
            low = middle
    return high


def _target(rules: ExitRules, config: LabConfig, fee: Decimal) -> Decimal:
    """O alvo que dispara primeiro: o do preço ou o líquido convertido em múltiplo."""
    if rules.take_profit_net_pct is None:
        return rules.take_profit_multiple
    return min(
        rules.take_profit_multiple, net_target_multiple(rules.take_profit_net_pct, config, fee)
    )


def load_trades(path: Path, strategy: str | None) -> list[Trade]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        columns = {row[1] for row in db.execute("PRAGMA table_info(positions)")}
        if "path_json" not in columns:  # banco de antes do caminho de preço
            return []
        rows = db.execute(
            "SELECT p.strategy, p.cost_sol, p.proceeds_sol, p.exit_rules, p.path_json,"
            " (SELECT f.pool_fee_sol || '/' || f.sol FROM fills f"
            "  WHERE f.position_id = p.id AND f.side = 'buy' ORDER BY f.id LIMIT 1)"
            " FROM positions p"
            " WHERE p.closed_at IS NOT NULL AND p.path_json IS NOT NULL"
            " AND (? IS NULL OR p.strategy = ?) ORDER BY p.id",
            (strategy, strategy),
        ).fetchall()
    finally:
        db.close()
    trades = []
    for name, cost, proceeds, rules, raw_path, buy_fee in rows:
        points = parse_path(raw_path)
        if not points:
            continue
        actual = (Decimal(proceeds) / Decimal(cost) - ONE) * HUNDRED
        trades.append(
            Trade(name, actual, ExitRules.model_validate_json(rules), points, _fee(buy_fee))
        )
    return trades


def _fee(raw: str | None) -> Decimal:
    """Taxa do fill de compra (`pool_fee_sol / sol`); a da curva se não houver."""
    if not raw:
        return CURVE_FEE
    fee, sol = (Decimal(part) for part in raw.split("/"))
    return fee / sol if sol > 0 else CURVE_FEE


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / len(values) if values else Decimal(0)


TargetOf = Callable[[Trade], Decimal]


def _fixed_target(multiple: Decimal) -> TargetOf:
    def target(_trade: Trade) -> Decimal:
        return multiple

    return target


def _net_target(net_pct: Decimal, config: LabConfig) -> TargetOf:
    by_fee: dict[Decimal, Decimal] = {}  # poucas taxas distintas: a bisseção roda uma vez

    def target(trade: Trade) -> Decimal:
        if trade.fee not in by_fee:
            by_fee[trade.fee] = net_target_multiple(net_pct, config, trade.fee)
        return by_fee[trade.fee]

    return target


def grid(trades: list[Trade], config: LabConfig) -> list[Result]:
    """Stops x alvos (no preço e líquidos) x tempos, sobre os mesmos caminhos."""
    targets = [(f"{m}x", _fixed_target(m)) for m in TARGETS]
    targets += [(f"{n}% líq", _net_target(n, config)) for n in NET_TARGETS]
    results = []
    for stop, (label, target_of), minutes in product(STOPS, targets, MAX_MINUTES):
        pnls = [
            pnl_pct(
                exit_multiple(
                    t.path,
                    stop_pct=stop,
                    target=target_of(t),
                    max_ms=minutes * 60_000,
                    delay_ms=config.delay_ms_for(t.strategy),
                ),
                config,
                t.fee,
            )
            for t in trades
        ]
        wins = sum(1 for p in pnls if p > 0)
        results.append(
            Result(stop, label, minutes, len(pnls), _mean(pnls), Decimal(wins) / len(pnls))
        )
    return sorted(results, key=lambda r: r.mean_pct, reverse=True)


def calibration(trades: list[Trade], config: LabConfig) -> tuple[Decimal, Decimal, int]:
    """(média estimada, média real) nos trades que venderam tudo de uma vez."""
    simple = [t for t in trades if t.rules.take_profit_sell_fraction >= ONE]
    estimated = [
        pnl_pct(
            exit_multiple(
                t.path,
                stop_pct=t.rules.stop_loss_pct,
                target=_target(t.rules, config, t.fee),
                max_ms=int(t.rules.max_holding_minutes * 60_000),
                delay_ms=config.delay_ms_for(t.strategy),
            ),
            config,
            t.fee,
        )
        for t in simple
    ]
    return _mean(estimated), _mean([t.actual_pnl_pct for t in simple]), len(simple)


def whatif_report(path: Path, config: LabConfig, strategy: str | None, top: int = 15) -> str:
    if not path.exists():
        return f"Nenhum dado ainda em {path}."
    trades = load_trades(path, strategy)
    label = strategy or "todas as estratégias"
    if not trades:
        return (
            f"Nenhum trade fechado com caminho de preço em {label} ainda. O caminho é gravado"
            f" {config.tracking.path_minutes} min depois de cada entrada."
        )
    estimated, actual, n_cal = calibration(trades, config)
    lines = [
        f"E se a saída fosse outra? {label}: {len(trades)} trades com caminho de preço.",
        f"Calibração ({n_cal} trades, saída que de fato tiveram): estimado {estimated:+.1f}%"
        f" vs. real {actual:+.1f}% por trade.",
        "",
        f"{'stop':>6}{'alvo':>9}{'tempo':>7}{'média':>9}{'acerto':>8}",
    ]
    for r in grid(trades, config)[:top]:
        lines.append(
            f"{f'-{r.stop_pct}%':>6}{r.target:>9}{f'{r.max_minutes}min':>7}"
            f"{r.mean_pct:>+8.1f}%{r.hit_rate * 100:>7.0f}%"
        )
    lines.append("")
    lines.append(
        "Atenção: escolher a melhor linha desta tabela nos mesmos trades superestima o"
        " resultado. Use-a para criar uma variação e validar com trades novos."
    )
    return "\n".join(lines)

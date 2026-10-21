"""Backtest preliminar: regras de saída aplicadas na primeira aprovação do screener.

Só leitura. Roda dentro do container do painel, com o papel somente leitura dele
(a senha nunca passa pelo host):

    docker compose exec -T dashboard python - [idade_minima_min] < scripts/backtest_preliminar.py

Imprime um JSON com as entradas simuladas e os sinais de insiders que chegaram
depois da aprovação. É uma aproximação, não o paper trading (RF3):
- entra no preço do primeiro snapshot depois da aprovação, sem custos;
- sai no preço do primeiro snapshot que cruza a regra, então quedas entre dois
  snapshots são realizadas inteiras (como numa execução real atrasada);
- regras de saída das Regras de negócio: -40%, metade em 2x com o resto protegido
  no preço de entrada, e 6h;
- token com market cap abaixo de DEAD_MCAP_SOL na entrada é tratado como já
  morto (aprovado pelo erro de liquidez corrigido no ADR 0016) e fica de fora.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from botsolana.db.session import create_engine

STOP = Decimal("0.6")
TARGET = Decimal(2)
HALF = Decimal("0.5")
MAX_HOURS = 6
DEAD_MCAP_SOL = Decimal(30)

EVALUATIONS = text(
    "SELECT r.mint, r.ts, r.approved, r.criteria->'max_insider_networks'->>'outcome',"
    " t.detected_at FROM botsolana.screener_results r JOIN botsolana.tokens t USING (mint)"
    " ORDER BY r.mint, r.ts"
)
SNAPSHOTS = text(
    "SELECT mint, ts, price_sol, market_cap_sol FROM botsolana.token_snapshots"
    " WHERE price_sol IS NOT NULL ORDER BY mint, ts"
)


def _minutes(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds() / 60


def simulate(snaps: list[Any]) -> dict[str, Any]:
    entry_ts, p0 = snaps[0][1], Decimal(snaps[0][2])
    realized, half_sold, peak = Decimal(0), False, p0
    for _, ts, price, _ in snaps[1:]:
        p = Decimal(price)
        peak = max(peak, p)
        if not half_sold and p >= TARGET * p0:
            realized += HALF * p / p0
            half_sold = True
        elif not half_sold and p <= STOP * p0:
            return _trade(realized + p / p0, "stop", half_sold, peak / p0)
        elif half_sold and p <= p0:
            return _trade(realized + HALF * p / p0, "2x+entrada", half_sold, peak / p0)
        elif _minutes(ts, entry_ts) >= MAX_HOURS * 60:
            rest = HALF if half_sold else Decimal(1)
            return _trade(realized + rest * p / p0, "tempo", half_sold, peak / p0)
    rest = HALF if half_sold else Decimal(1)
    last = Decimal(snaps[-1][2])
    return _trade(realized + rest * last / p0, "aberta", half_sold, peak / p0)


def _trade(value: Decimal, reason: str, hit2x: bool, peak: Decimal) -> dict[str, Any]:
    return {"ret": float(value - 1), "reason": reason, "hit2x": hit2x, "peak": float(peak)}


async def main(min_age: float) -> None:
    engine = create_engine(application_name="backtest")
    async with engine.connect() as conn:
        evaluations = (await conn.execute(EVALUATIONS)).all()
        snapshots = (await conn.execute(SNAPSHOTS)).all()
    await engine.dispose()

    by_mint: dict[str, list[Any]] = {}
    for row in evaluations:
        by_mint.setdefault(row[0], []).append(row)
    prices: dict[str, list[Any]] = {}
    for row in snapshots:
        prices.setdefault(row[0], []).append(row)

    trades, late_insiders = [], []
    for mint, rows in by_mint.items():
        detected = rows[0][4]
        first_ok = next((r[1] for r in rows if r[2] and _minutes(r[1], detected) >= min_age), None)
        first_net = next((r[1] for r in rows if r[3] == "fail"), None)
        if first_ok and first_net and first_net > first_ok:
            late_insiders.append(
                {
                    "ok_min": _minutes(first_ok, detected),
                    "signal_min": _minutes(first_net, detected),
                }
            )
        after = [s for s in prices.get(mint, []) if first_ok and s[1] >= first_ok]
        if not after:
            continue
        dead = after[0][3] is not None and Decimal(after[0][3]) < DEAD_MCAP_SOL
        trades.append({"mint": mint, "dead": dead, **simulate(after)})

    print(
        json.dumps(
            {"min_age": min_age, "tokens": len(by_mint), "trades": trades, "late": late_insiders}
        )
    )


if __name__ == "__main__":
    asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 0))

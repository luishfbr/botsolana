"""Laboratório de sinais de entrada sobre os snapshots coletados.

Só leitura. Roda dentro do container do painel, com o papel somente leitura dele:

    docker compose exec -T dashboard python - [alvo] [tempo_min] < scripts/laboratorio_sinais.py

Sem argumentos, usa as saídas das regras de negócio: alvo 2x e 6h (360 min).

Para cada variação de sinal, entra uma vez por token, no primeiro snapshot em que:
- a avaliação do screener *daquele snapshot* aprovou o token;
- o market cap é pelo menos DEAD_MCAP_SOL (descarta os aprovados já mortos, ADR 0016);
- o sinal da variação é verdadeiro, calculado só com dados até aquele instante.

A saída segue as regras de negócio (-40%, metade em 2x com o resto protegido no
preço de entrada, 6h). Uma operação que ainda não fechou é avaliada pelo último preço.

Os tokens são divididos em duas metades pelo horário de detecção: as variações são
exploradas na primeira e conferidas na segunda. Uma variação que só funciona numa
metade é ruído. É uma aproximação, não o paper trading (RF3): sem custos, preços do
DexScreener, snapshots a cada ~1,5 min.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from botsolana.db.session import create_engine

STOP = Decimal("0.6")
TARGET = Decimal(sys.argv[1]) if len(sys.argv) > 1 else Decimal(2)
HALF = Decimal("0.5")
MAX_HOLD = timedelta(minutes=int(sys.argv[2]) if len(sys.argv) > 2 else 360)
DEAD_MCAP_SOL = Decimal(30)
LOOKBACK = timedelta(minutes=5)

SNAPSHOTS = text(
    "SELECT s.mint, s.ts, s.price_sol, s.market_cap_sol, s.volume_5m_sol, t.detected_at,"
    " r.approved FROM botsolana.token_snapshots s"
    " JOIN botsolana.tokens t USING (mint)"
    " LEFT JOIN botsolana.screener_results r ON r.snapshot_id = s.id"
    " WHERE s.price_sol IS NOT NULL AND s.price_sol > 0 ORDER BY s.mint, s.ts"
)


@dataclass(frozen=True, slots=True)
class Point:
    ts: datetime
    price: Decimal
    mcap: Decimal | None
    vol5m: Decimal | None
    approved: bool | None


@dataclass(frozen=True, slots=True)
class Context:
    """O que se sabe no instante da entrada (nada do futuro)."""

    point: Point
    momentum_5m: Decimal | None  # variação do preço nos últimos 5 min
    from_peak: Decimal  # preço / maior preço desde a detecção
    vol_per_mcap: Decimal | None


Signal = Callable[[Context], bool]


def _mom(threshold: str) -> Signal:
    return lambda c: c.momentum_5m is not None and c.momentum_5m >= Decimal(threshold)


def _vol(threshold: str) -> Signal:
    return lambda c: c.vol_per_mcap is not None and c.vol_per_mcap >= Decimal(threshold)


def _near_peak(threshold: str) -> Signal:
    return lambda c: c.from_peak >= Decimal(threshold)


def _rebound(c: Context) -> bool:
    """Depois de cair metade a partir do pico, voltou a subir 10% em 5 min."""
    return c.from_peak <= HALF and _mom("0.10")(c)


def _all(*signals: Signal) -> Signal:
    return lambda c: all(s(c) for s in signals)


VARIANTS: dict[str, Signal] = {
    "base (só aprovação)": lambda c: True,
    "alta 5min >= 10%": _mom("0.10"),
    "alta 5min >= 25%": _mom("0.25"),
    "alta 5min >= 50%": _mom("0.50"),
    "vol5m/mcap >= 5%": _vol("0.05"),
    "vol5m/mcap >= 10%": _vol("0.10"),
    "vol5m/mcap >= 20%": _vol("0.20"),
    "perto do pico (>= 80%)": _near_peak("0.8"),
    "alta 10% + perto do pico": _all(_mom("0.10"), _near_peak("0.8")),
    "alta 25% + vol 10%": _all(_mom("0.25"), _vol("0.10")),
    "perto do pico + vol 10%": _all(_near_peak("0.8"), _vol("0.10")),
    "repique após -50%": _rebound,
}


def contexts(points: list[Point]) -> list[Context]:
    out, peak, j = [], Decimal(0), 0
    for i, p in enumerate(points):
        peak = max(peak, p.price)
        # j = último snapshot com pelo menos 5 min de idade em relação a p.
        while j + 1 <= i and points[j + 1].ts <= p.ts - LOOKBACK:
            j += 1
        before = points[j]
        momentum = None
        if before.ts <= p.ts - LOOKBACK:
            momentum = p.price / before.price - 1
        vol = p.vol5m / p.mcap if p.vol5m is not None and p.mcap else None
        out.append(Context(p, momentum, p.price / peak, vol))
    return out


def simulate(path: list[Point]) -> dict[str, Any]:
    p0, start = path[0].price, path[0].ts
    realized, half_sold, reason = Decimal(0), False, "aberta"
    for p in path[1:]:
        r = p.price / p0
        if not half_sold and r >= TARGET:
            realized += HALF * r
            half_sold = True
        elif not half_sold and r <= STOP:
            return {"ret": float(realized + r - 1), "reason": "stop", "hit2x": False}
        elif half_sold and r <= 1:
            return {"ret": float(realized + HALF * r - 1), "reason": "2x+entrada", "hit2x": True}
        elif p.ts - start >= MAX_HOLD:
            rest = HALF if half_sold else Decimal(1)
            return {"ret": float(realized + rest * r - 1), "reason": "tempo", "hit2x": half_sold}
    rest = HALF if half_sold else Decimal(1)
    last = path[-1].price / p0
    return {"ret": float(realized + rest * last - 1), "reason": reason, "hit2x": half_sold}


async def main() -> None:
    engine = create_engine(application_name="laboratorio")
    async with engine.connect() as conn:
        rows = (await conn.execute(SNAPSHOTS)).all()
    await engine.dispose()

    tokens: dict[str, tuple[datetime, list[Point]]] = {}
    for mint, ts, price, mcap, vol, detected, approved in rows:
        tokens.setdefault(mint, (detected, []))[1].append(
            Point(ts, Decimal(price), mcap, vol, approved)
        )
    evaluated = sorted(d for d, pts in tokens.values() if any(p.approved is not None for p in pts))
    split = evaluated[len(evaluated) // 2] if evaluated else None

    results: dict[str, list[dict[str, Any]]] = {name: [] for name in VARIANTS}
    for mint, (detected, points) in tokens.items():
        ctx = contexts(points)
        for name, signal in VARIANTS.items():
            for i, c in enumerate(ctx):
                p = c.point
                if p.approved and p.mcap is not None and p.mcap >= DEAD_MCAP_SOL and signal(c):
                    trade = simulate(points[i:])
                    half = "exploracao" if split is not None and detected < split else "validacao"
                    results[name].append(
                        {"mint": mint, "detected": detected.isoformat(), "half": half, **trade}
                    )
                    break
    exits = {"target": str(TARGET), "max_hold_min": MAX_HOLD.total_seconds() / 60}
    print(
        json.dumps(
            {"split": str(split), "tokens": len(evaluated), "exits": exits, "variants": results}
        )
    )


if __name__ == "__main__":
    asyncio.run(main())

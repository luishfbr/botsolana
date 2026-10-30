"""Caminho do preço depois de cada entrada, para avaliar outras saídas (ADR 0025).

Do momento da compra até `tracking.path_minutes` depois (mesmo que a posição já tenha
fechado), guarda o múltiplo do preço à vista sobre o preço efetivo de entrada:

- um ponto novo só quando o múltiplo anda pelo menos 2% desde o último ponto guardado,
  ou quando é um novo pico ou fundo. Entre dois pontos, o preço ficou dentro de ±2%
  do anterior;
- no máximo `MAX_POINTS` pontos; depois disso, só os extremos novos entram.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

STEP = Decimal("0.02")
MAX_POINTS = 600
ONE = Decimal(1)


@dataclass(slots=True)
class PricePath:
    position_id: int
    mint: str
    entry_price: Decimal
    opened_at: datetime
    horizon: timedelta
    # (ms desde a entrada, múltiplo)
    points: list[tuple[int, Decimal]] = field(default_factory=list)
    max_multiple: Decimal | None = None
    min_multiple: Decimal | None = None

    def update(self, now: datetime, price: Decimal | None) -> None:
        if price is None or self.entry_price <= 0 or now < self.opened_at:
            return
        ms = int((now - self.opened_at).total_seconds() * 1000)
        if ms > self.horizon.total_seconds() * 1000:
            return
        multiple = price / self.entry_price
        new_extreme = False
        if self.max_multiple is None or multiple > self.max_multiple:
            self.max_multiple, new_extreme = multiple, True
        if self.min_multiple is None or multiple < self.min_multiple:
            self.min_multiple, new_extreme = multiple, True
        if self.points:
            last = self.points[-1][1]
            moved = abs(multiple / last - ONE) >= STEP
            if not new_extreme and (not moved or len(self.points) >= MAX_POINTS):
                return
        self.points.append((ms, multiple))

    def done(self, now: datetime) -> bool:
        return now - self.opened_at >= self.horizon

    def to_json(self) -> str:
        return json.dumps([[ms, f"{m:.4f}"] for ms, m in self.points])


def parse_path(raw: str) -> list[tuple[int, Decimal]]:
    return [(int(ms), Decimal(m)) for ms, m in json.loads(raw)]

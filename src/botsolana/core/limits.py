"""Tetos de segurança da banca (RF4.5).

Estes valores NÃO são configuração: são o limite máximo que qualquer
configuração pode alcançar. `config/config.yaml` pode ser mais conservador,
nunca mais arriscado. Se uma configuração ultrapassar um teto, o sistema
se recusa a iniciar.

Hoje os tetos são iguais aos valores do documento de requisitos. Aumentar
qualquer um deles exige mudança de código, ADR e PR revisado; é proposital
que não seja possível fazer isso editando só o YAML.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Final

MAX_BANKROLL_BRL: Final = Decimal("200.00")
"""Banca fechada: nunca é reposta nem aumentada."""

MIN_FEE_RESERVE_BRL: Final = Decimal("20.00")
"""Reserva mínima em SOL para taxas."""

MAX_TRADE_SIZE_BRL: Final = Decimal("10.00")
"""Valor máximo por operação."""

MAX_OPEN_POSITIONS: Final = 4
MAX_TRADES_PER_DAY: Final = 5

MAX_DAILY_LOSS_BRL: Final = Decimal("20.00")
"""Perda diária máxima antes da pausa obrigatória."""

MIN_STOP_BELOW_BRL: Final = Decimal("100.00")
"""O stop da banca nunca pode ficar abaixo disso (desligar mais tarde = arriscar mais)."""

MAX_PRICE_IMPACT_PCT: Final = Decimal("5.0")
"""Impacto de preço aceitável no máximo, mesmo que a configuração peça mais."""

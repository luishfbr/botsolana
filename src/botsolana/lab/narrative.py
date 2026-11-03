"""Onda de narrativa: tokens com nome igual ou parecido criados pouco antes (ADR 0029).

Ideia do autor: o valor de uma memecoin vem da narrativa. A API do X é paga e fica
fora, mas uma narrativa forte aparece também na própria blockchain: vários tokens com
o mesmo nome (ou nomes parecidos) criados em poucos minutos. Em 31/10 houve ondas de
ELON/ELONGUY, Nago-Mana, cat e Momo.

Para cada entrada, olhando os tokens criados nos `narrative_window_minutes` antes:

- `narrativa_mesmo_nome`: quantos têm o mesmo símbolo (o `name_key` das cópias);
- `narrativa_parecidos`: quantos têm um símbolo que contém o outro (ELON e ELONGUY) ou
  uma palavra em comum no nome, sem contar os de mesmo símbolo;
- `narrativa_primeiro`: 1 se nenhum token de mesmo símbolo foi criado antes deste.

Só registro: usar como filtro depende da análise (rodada 7).
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from botsolana.lab.wallet import name_key

_WORD = re.compile(r"[a-z0-9]+")
MIN_SYMBOL = 3  # símbolo mais curto que isso não conta como "contém o outro"
MIN_WORD = 4  # palavras do nome mais curtas que isso são ignoradas
# Palavras que aparecem em tokens sem relação nenhuma entre si.
STOPWORDS = frozenset({"coin", "token", "pump", "solana", "official", "meme", "first"})
MAX_TOKENS = 50_000  # proteção de memória: ~25 min de pico do pump.fun cabem de sobra


def _words(symbol: str, name: str) -> frozenset[str]:
    text = f"{symbol} {name}".casefold()
    return frozenset(w for w in _WORD.findall(text) if len(w) >= MIN_WORD and w not in STOPWORDS)


@dataclass(frozen=True, slots=True)
class _Created:
    at: datetime
    mint: str
    key: str | None
    words: frozenset[str]


def _similar(key: str | None, words: frozenset[str], other: _Created) -> bool:
    if (
        key is not None
        and other.key is not None
        and min(len(key), len(other.key)) >= MIN_SYMBOL
        and (key in other.key or other.key in key)
    ):
        return True
    return bool(words & other.words)


class NarrativeTracker:
    def __init__(self, window: timedelta) -> None:
        self.window = window
        self._created: deque[_Created] = deque()
        self._at: dict[str, datetime] = {}  # mint -> criação, para o `narrativa_primeiro`

    def add(self, at: datetime, mint: str, symbol: str, name: str) -> None:
        self._created.append(_Created(at, mint, name_key(symbol), _words(symbol, name)))
        self._at[mint] = at
        if len(self._created) > MAX_TOKENS:
            self._at.pop(self._created.popleft().mint, None)

    def _prune(self, now: datetime) -> None:
        start = now - self.window
        while self._created and self._created[0].at < start:
            self._at.pop(self._created.popleft().mint, None)

    def snapshot(self, mint: str, symbol: str, name: str, now: datetime) -> dict[str, str]:
        self._prune(now)
        key, words = name_key(symbol), _words(symbol, name)
        created = self._at.get(mint, now)
        same = similar = 0
        first = True
        for other in self._created:
            if other.mint == mint:
                continue
            if key is not None and other.key == key:
                same += 1
                first = first and other.at >= created
            elif _similar(key, words, other):
                similar += 1
        return {
            "narrativa_mesmo_nome": str(same),
            "narrativa_parecidos": str(similar),
            "narrativa_primeiro": "1" if first else "0",
        }

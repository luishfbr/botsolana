"""Sinais de entrada, aplicados depois do screener (ADR 0021).

Cada sinal decide se uma primeira aprovação vira entrada. Um sinal novo (ex.: H1)
entra aqui, com o nome no `Literal` de `PaperConfig.entry_signal` e um ADR.
"""

from __future__ import annotations

from typing import Protocol

from botsolana.paper.repository import Approval


class EntrySignal(Protocol):
    name: str

    async def accepts(self, approval: Approval) -> bool: ...


class ScreenerOnly:
    """O documento como está: toda primeira aprovação do screener vira entrada."""

    name = "screener_only"

    async def accepts(self, approval: Approval) -> bool:
        return True


def build_signal(name: str) -> EntrySignal:
    if name == ScreenerOnly.name:
        return ScreenerOnly()
    raise ValueError(f"sinal de entrada desconhecido: {name}")

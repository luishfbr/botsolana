"""Interfaces e modelos comuns aos provedores.

O coletor depende só destas interfaces; cada provedor concreto (PumpPortal,
GeckoTerminal...) as implementa. Assim, trocar de provedor não mexe no coletor.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from botsolana.core.solana import SolanaAddress, TxSignature


class MigrationEvent(BaseModel):
    """Um token que acabou de migrar da curva de bonding para um pool de DEX."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    mint: SolanaAddress
    signature: TxSignature | None = None
    # Nome da DEX informado pelo provedor (ex.: "pump-amm"); só para log e diagnóstico.
    pool: str | None = Field(default=None, max_length=50)


class ConnectionListener(Protocol):
    """Recebe as mudanças de estado da conexão (usado para registrar lacunas, RF1.5)."""

    async def on_connected(self) -> None: ...

    async def on_disconnected(self, reason: str) -> None: ...


class MigrationSource(Protocol):
    """Fonte de eventos de migração em tempo real."""

    def events(self) -> AsyncGenerator[MigrationEvent]: ...

"""Interfaces e modelos comuns aos provedores.

O coletor depende só destas interfaces; cada provedor concreto (PumpPortal,
GeckoTerminal...) as implementa. Assim, trocar de provedor não mexe no coletor.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from decimal import Decimal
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


class MarketSnapshot(BaseModel):
    """Dados de mercado de um token num instante, já convertidos para SOL."""

    model_config = ConfigDict(frozen=True)

    mint: SolanaAddress
    pair_address: SolanaAddress
    dex_id: str = Field(max_length=50)
    name: str | None = Field(default=None, max_length=200)
    symbol: str | None = Field(default=None, max_length=50)
    price_sol: Decimal | None
    liquidity_sol: Decimal | None
    market_cap_sol: Decimal | None
    volume_5m_sol: Decimal | None
    volume_1h_sol: Decimal | None
    volume_24h_sol: Decimal | None


class MarketDataSource(Protocol):
    """Preço, liquidez, volume e market cap de vários tokens numa chamada."""

    max_batch: int

    async def fetch(self, mints: Sequence[str]) -> dict[str, MarketSnapshot]: ...


class ExchangeRateSource(Protocol):
    """Cotação de 1 SOL em BRL."""

    async def sol_brl(self) -> Decimal: ...

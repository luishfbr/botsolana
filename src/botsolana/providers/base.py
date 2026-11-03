"""Interfaces e modelos comuns aos provedores.

O coletor depende só destas interfaces; cada provedor concreto (PumpPortal,
GeckoTerminal...) as implementa. Assim, trocar de provedor não mexe no coletor.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from decimal import Decimal
from typing import Any, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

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
    # Liquidez do provedor: soma o próprio token ao preço do pool, então não
    # cai quando o token morre. O filtro usa `pool_sol` (ADR 0016).
    liquidity_sol: Decimal | None
    pool_sol: Decimal | None = Field(description="SOL de fato no pool (lado cotado do par)")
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


class MintInfo(BaseModel):
    """Estado on-chain do mint. Autoridade `None` = revogada."""

    model_config = ConfigDict(frozen=True)

    mint: SolanaAddress
    decimals: int = Field(ge=0, le=255)
    supply: int = Field(ge=0, description="Em unidades brutas (sem casas decimais)")
    mint_authority: SolanaAddress | None
    freeze_authority: SolanaAddress | None


class TokenAccountBalance(BaseModel):
    """Saldo bruto de uma conta de token (não do dono)."""

    model_config = ConfigDict(frozen=True)

    address: SolanaAddress
    amount: int = Field(ge=0)


class OnchainSource(Protocol):
    """Dados on-chain de tokens (holders e autoridades). Conta os créditos gastos."""

    credits_spent: int

    async def mint_info(self, mint: str) -> MintInfo | None: ...

    async def largest_accounts(self, mint: str) -> list[TokenAccountBalance]: ...

    async def owners(self, accounts: Sequence[str]) -> dict[str, str]: ...

    async def holder_count(self, mint: str) -> int | None: ...


class SignatureInfo(BaseModel):
    """Uma assinatura do histórico de um endereço (mais recente primeiro)."""

    model_config = ConfigDict(frozen=True)

    signature: TxSignature
    slot: int = Field(ge=0)
    block_time: AwareDatetime | None


class TokenDelta(BaseModel):
    """Variação do saldo de um token do dono, já com as casas decimais."""

    model_config = ConfigDict(frozen=True)

    mint: SolanaAddress
    delta: Decimal


class WalletTransactionData(BaseModel):
    """Efeito de uma transação numa carteira, lido dos saldos antes e depois."""

    model_config = ConfigDict(frozen=True)

    signature: TxSignature
    slot: int = Field(ge=0)
    block_time: AwareDatetime
    succeeded: bool
    fee_sol: Decimal = Field(ge=0, description="Taxa paga pela carteira; zero se outra pagou")
    sol_delta: Decimal = Field(description="Variação do saldo em SOL, já com a taxa")
    token_deltas: tuple[TokenDelta, ...]
    raw: dict[str, Any]


class TokenRisk(BaseModel):
    """Um risco apontado por uma ferramenta externa (ex.: RugCheck)."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(max_length=100)
    level: str = Field(max_length=20)
    value: str = Field(default="", max_length=100)


class TokenRiskReport(BaseModel):
    """Relatório de risco de um token por uma ferramenta externa (ADR 0010).

    Valores brutos (sem casas decimais), como no mint. `insider_pct` soma os
    maiores holders marcados como insider, em % do supply.
    """

    model_config = ConfigDict(frozen=True)

    mint: SolanaAddress
    supply: int | None = Field(ge=0)
    creator: SolanaAddress | None
    creator_balance: int = Field(ge=0)
    insider_networks: int = Field(ge=0, description="Redes de insiders detectadas")
    insider_pct: Decimal = Field(ge=0)
    score_normalised: Decimal | None = Field(ge=0)
    risks: tuple[TokenRisk, ...]
    rugged: bool
    launchpad: str | None = Field(max_length=50)
    mint_authority: SolanaAddress | None
    freeze_authority: SolanaAddress | None
    total_holders: int | None = Field(ge=0)
    token_program: SolanaAddress | None = None
    extensions: tuple[str, ...] = Field(default=(), description="Extensões Token-2022 ativas")

    @property
    def creator_pct(self) -> Decimal | None:
        """% do supply com o criador; `None` sem supply."""
        if not self.supply:
            return None
        return Decimal(self.creator_balance) * 100 / Decimal(self.supply)


class RiskReportSource(Protocol):
    """Relatório de risco por token (criador, insiders, score)."""

    async def report(self, mint: str) -> TokenRiskReport: ...


class WalletHistorySource(Protocol):
    """Histórico de transações de um endereço público (somente leitura)."""

    async def signatures(
        self, address: str, *, limit: int, before: str | None = None, until: str | None = None
    ) -> list[SignatureInfo]: ...

    async def wallet_transaction(
        self, signature: str, wallet: str
    ) -> WalletTransactionData | None: ...


class SwapQuote(BaseModel):
    """Cotação do agregador para uma troca, sem executar (RF3.2; ADR 0021)."""

    model_config = ConfigDict(frozen=True)

    input_mint: SolanaAddress
    output_mint: SolanaAddress
    in_amount: int = Field(gt=0, description="Em unidades brutas do token de entrada")
    out_amount: int = Field(gt=0, description="Em unidades brutas, já sem a taxa do agregador")
    price_impact_pct: Decimal = Field(description="Perda pelo impacto, em %; negativo = a favor")
    fee_bps: int = Field(ge=0, description="Taxa do agregador")
    router: str = Field(max_length=20)
    route: tuple[dict[str, Any], ...] = Field(description="Pernas da rota (DEX, pool, %)")


class QuoteSource(Protocol):
    """Cotação de troca entre dois mints (ex.: SOL -> token)."""

    async def quote(self, input_mint: str, output_mint: str, amount: int) -> SwapQuote: ...

"""Modelos ORM (SQLAlchemy 2.0) das 11 tabelas do sistema.

Decisões de modelagem: docs/adr/0003-modelo-de-dados-e-parametros-de-risco.md
Tabelas de operação e carteira de teste: docs/adr/0008-painel-web.md

Convenções:
- Tudo no schema `botsolana`; horários em `TIMESTAMPTZ` (UTC).
- Dinheiro em `NUMERIC` (nunca float): SOL com 9 casas (lamports), BRL com 2,
  preços com 18 casas (meme coins valem frações minúsculas de SOL).
- Enums como TEXT + CHECK (ver core/enums.py).
- Chaves numéricas são `GENERATED ALWAYS AS IDENTITY`: o banco gera o id e não
  aceita ids manuais, e os serviços não precisam de permissão em sequências.
- Nada é apagado: chaves estrangeiras com ON DELETE RESTRICT e nenhum serviço
  recebe permissão de DELETE.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from botsolana.core.enums import (
    BankrollEventKind,
    CostKind,
    ExitReason,
    FillSide,
    TradeMode,
    TradeStatus,
)

SCHEMA = "botsolana"

# Nomes de constraints estáveis: migrações reprodutíveis e mensagens de erro legíveis.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Tipos reutilizados
Address = String(44)  # chave pública Solana em base58 (32 a 44 caracteres)
Signature = String(88)  # assinatura de transação em base58
SolAmount = Numeric(30, 9)
BrlAmount = Numeric(20, 2)
Price = Numeric(38, 18)
Rate = Numeric(20, 8)  # cotação SOL/BRL
Percent = Numeric(7, 4)  # 0.0000 a 100.0000
TokenAmount = Numeric(38, 18)


def _enum(enum_cls: type[StrEnum], name: str) -> Enum:
    """Enum guardado como VARCHAR; o CHECK vem de `_enum_check` (nome estável)."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=False,
        length=32,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


def _enum_check(column: str, enum_cls: type[StrEnum]) -> CheckConstraint:
    values = ", ".join(f"'{m.value}'" for m in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=f"{column}_valid")


def _utc_now_default() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012


# --------------------------------------------------------------------------- tokens


class Token(Base):
    """Um token detectado pelo coletor (RF1.1). Nunca é apagado (RF1.4)."""

    __tablename__ = "tokens"

    mint: Mapped[str] = mapped_column(Address, primary_key=True)
    name: Mapped[str | None] = mapped_column(String(200))
    symbol: Mapped[str | None] = mapped_column(String(50))
    decimals: Mapped[int] = mapped_column(SmallInteger)
    creator: Mapped[str | None] = mapped_column(Address)
    pool_address: Mapped[str | None] = mapped_column(Address)
    launch_platform: Mapped[str | None] = mapped_column(String(50))
    launch_slot: Mapped[int | None] = mapped_column(BigInteger)  # para detectar bundles (RF2.6)
    created_at: Mapped[datetime | None] = mapped_column(comment="Criação on-chain")
    detected_at: Mapped[datetime] = _utc_now_default()
    # NULL = autoridade revogada (o que o screener exige)
    mint_authority: Mapped[str | None] = mapped_column(Address)
    freeze_authority: Mapped[str | None] = mapped_column(Address)
    authorities_checked_at: Mapped[datetime | None]
    dead_at: Mapped[datetime | None] = mapped_column(comment="Liquidez zerada (RF1.4)")
    source: Mapped[str] = mapped_column(String(50), comment="Provedor que detectou o token")

    __table_args__ = (
        CheckConstraint("char_length(mint) BETWEEN 32 AND 44", name="mint_length"),
        CheckConstraint("decimals BETWEEN 0 AND 255", name="decimals_range"),
        Index(None, "detected_at"),
        Index("ix_tokens_alive", "detected_at", postgresql_where=text("dead_at IS NULL")),
    )


class TokenSnapshot(Base):
    """Estado de um token num instante (RF1.2). Valores em SOL + cotação SOL/BRL."""

    __tablename__ = "token_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    mint: Mapped[str] = mapped_column(Address, ForeignKey(Token.mint, ondelete="RESTRICT"))
    ts: Mapped[datetime]
    price_sol: Mapped[Decimal | None] = mapped_column(Price)
    # Liquidez do provedor convertida para SOL: inclui o próprio token (ADR 0016).
    liquidity_sol: Mapped[Decimal | None] = mapped_column(SolAmount)
    pool_sol: Mapped[Decimal | None] = mapped_column(
        SolAmount, comment="SOL no pool: lado cotado do par (RF2.3; ADR 0016)"
    )
    market_cap_sol: Mapped[Decimal | None] = mapped_column(SolAmount)
    volume_5m_sol: Mapped[Decimal | None] = mapped_column(SolAmount)
    volume_1h_sol: Mapped[Decimal | None] = mapped_column(SolAmount)
    volume_24h_sol: Mapped[Decimal | None] = mapped_column(SolAmount)
    holders: Mapped[int | None] = mapped_column(Integer)
    top10_pct_adjusted: Mapped[Decimal | None] = mapped_column(
        Percent, comment="Top 10 excluindo pool, corretoras e queima (RF2.4)"
    )
    top_holders: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    sol_brl_rate: Mapped[Decimal | None] = mapped_column(Rate)
    source: Mapped[str] = mapped_column(String(50))

    __table_args__ = (
        UniqueConstraint("mint", "ts"),
        CheckConstraint("price_sol IS NULL OR price_sol >= 0", name="price_non_negative"),
        CheckConstraint(
            "liquidity_sol IS NULL OR liquidity_sol >= 0", name="liquidity_non_negative"
        ),
        CheckConstraint("pool_sol IS NULL OR pool_sol >= 0", name="pool_sol_non_negative"),
        CheckConstraint("holders IS NULL OR holders >= 0", name="holders_non_negative"),
        CheckConstraint(
            "top10_pct_adjusted IS NULL OR top10_pct_adjusted BETWEEN 0 AND 100",
            name="top10_range",
        ),
        CheckConstraint("sol_brl_rate IS NULL OR sol_brl_rate > 0", name="rate_positive"),
        Index(None, "ts"),
    )


# --------------------------------------------------------------------------- screener


class ScreenerResult(Base):
    """Uma avaliação do screener, aprovada ou não (RF2.7)."""

    __tablename__ = "screener_results"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    mint: Mapped[str] = mapped_column(Address, ForeignKey(Token.mint, ondelete="RESTRICT"))
    snapshot_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(TokenSnapshot.id, ondelete="RESTRICT")
    )
    ts: Mapped[datetime]
    screener_version: Mapped[str] = mapped_column(String(32))
    criteria: Mapped[dict[str, Any]] = mapped_column(
        JSONB, comment="Resultado e valor medido de cada critério"
    )
    score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    approved: Mapped[bool]

    __table_args__ = (
        Index(None, "mint", "ts"),
        Index("ix_screener_results_approved_ts", "ts", postgresql_where=text("approved")),
    )


# --------------------------------------------------------------------------- trades


class Trade(Base):
    """Uma posição, da primeira compra à última venda. Os valores ficam em `TradeFill`."""

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    mode: Mapped[TradeMode] = mapped_column(_enum(TradeMode, "trade_mode"))
    mint: Mapped[str] = mapped_column(Address, ForeignKey(Token.mint, ondelete="RESTRICT"))
    status: Mapped[TradeStatus] = mapped_column(_enum(TradeStatus, "trade_status"))
    screener_result_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(ScreenerResult.id, ondelete="RESTRICT"),
        comment="Checklist que aprovou a entrada (RF6.5)",
    )
    entry_reason: Mapped[str | None] = mapped_column(Text)
    opened_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    exit_reason: Mapped[ExitReason | None] = mapped_column(
        _enum(ExitReason, "exit_reason"), comment="Motivo da venda que fechou a posição"
    )

    fills: Mapped[list[TradeFill]] = relationship(back_populates="trade", order_by="TradeFill.ts")
    costs: Mapped[list[TradeCost]] = relationship(back_populates="trade")

    __table_args__ = (
        _enum_check("mode", TradeMode),
        _enum_check("status", TradeStatus),
        _enum_check("exit_reason", ExitReason),
        CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND exit_reason IS NULL)"
            " OR (status = 'closed' AND closed_at IS NOT NULL AND exit_reason IS NOT NULL)",
            name="status_consistent",
        ),
        CheckConstraint("closed_at IS NULL OR closed_at >= opened_at", name="closed_after_open"),
        # Regra de entrada 5: no máximo uma posição aberta por token, em cada modo.
        Index(
            "uq_trades_one_open_per_token",
            "mode",
            "mint",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index(None, "mode", "opened_at"),
    )


class TradeFill(Base):
    """Uma execução (ou cotação simulada) de compra ou venda dentro de uma posição."""

    __tablename__ = "trade_fills"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    trade_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(Trade.id, ondelete="RESTRICT"))
    side: Mapped[FillSide] = mapped_column(_enum(FillSide, "fill_side"))
    ts: Mapped[datetime]
    reason: Mapped[ExitReason | None] = mapped_column(
        _enum(ExitReason, "fill_exit_reason"), comment="Obrigatório em vendas"
    )
    token_amount: Mapped[Decimal] = mapped_column(TokenAmount)
    sol_amount: Mapped[Decimal] = mapped_column(
        SolAmount, comment="SOL pago (compra) ou recebido (venda), antes das taxas"
    )
    quoted_price_sol: Mapped[Decimal | None] = mapped_column(
        Price, comment="Preço da cotação do agregador, para medir a divergência"
    )
    effective_price_sol: Mapped[Decimal] = mapped_column(Price)
    price_impact_pct: Mapped[Decimal | None] = mapped_column(Percent)
    route: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    sol_brl_rate: Mapped[Decimal] = mapped_column(Rate)
    brl_amount: Mapped[Decimal] = mapped_column(BrlAmount)
    tx_hash: Mapped[str | None] = mapped_column(Signature, unique=True)

    trade: Mapped[Trade] = relationship(back_populates="fills")

    __table_args__ = (
        _enum_check("side", FillSide),
        _enum_check("reason", ExitReason),
        CheckConstraint("token_amount > 0", name="token_amount_positive"),
        CheckConstraint("sol_amount >= 0", name="sol_amount_non_negative"),
        CheckConstraint("effective_price_sol >= 0", name="price_non_negative"),
        CheckConstraint("sol_brl_rate > 0", name="rate_positive"),
        CheckConstraint(
            "(side = 'buy' AND reason IS NULL) OR (side = 'sell' AND reason IS NOT NULL)",
            name="reason_only_on_sell",
        ),
        Index(None, "trade_id", "ts"),
    )


class TradeCost(Base):
    """Um custo de uma posição (RF3.3). Devolução de aluguel tem valor negativo."""

    __tablename__ = "trade_costs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    trade_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(Trade.id, ondelete="RESTRICT"))
    fill_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(TradeFill.id, ondelete="RESTRICT")
    )
    ts: Mapped[datetime]
    kind: Mapped[CostKind] = mapped_column(_enum(CostKind, "cost_kind"))
    is_estimate: Mapped[bool] = mapped_column(comment="True na simulação ou antes da confirmação")
    sol_amount: Mapped[Decimal] = mapped_column(SolAmount)
    sol_brl_rate: Mapped[Decimal] = mapped_column(Rate)
    brl_amount: Mapped[Decimal] = mapped_column(BrlAmount)

    trade: Mapped[Trade] = relationship(back_populates="costs")

    __table_args__ = (
        _enum_check("kind", CostKind),
        CheckConstraint(
            "(kind = 'rent_refund' AND sol_amount <= 0)"
            " OR (kind <> 'rent_refund' AND sol_amount >= 0)",
            name="sign_by_kind",
        ),
        CheckConstraint("sol_brl_rate > 0", name="rate_positive"),
        Index(None, "trade_id"),
    )


# --------------------------------------------------------------------------- banca


class BankrollEvent(Base):
    """Movimento da banca, em SOL e BRL, com o saldo antes e depois."""

    __tablename__ = "bankroll_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    ts: Mapped[datetime]
    mode: Mapped[TradeMode] = mapped_column(_enum(TradeMode, "bankroll_mode"))
    kind: Mapped[BankrollEventKind] = mapped_column(_enum(BankrollEventKind, "bankroll_kind"))
    trade_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(Trade.id, ondelete="RESTRICT")
    )
    delta_sol: Mapped[Decimal] = mapped_column(SolAmount)
    balance_before_sol: Mapped[Decimal] = mapped_column(SolAmount)
    balance_after_sol: Mapped[Decimal] = mapped_column(SolAmount)
    sol_brl_rate: Mapped[Decimal] = mapped_column(Rate)
    delta_brl: Mapped[Decimal] = mapped_column(BrlAmount)
    balance_before_brl: Mapped[Decimal] = mapped_column(BrlAmount)
    balance_after_brl: Mapped[Decimal] = mapped_column(BrlAmount)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        _enum_check("mode", TradeMode),
        _enum_check("kind", BankrollEventKind),
        CheckConstraint(
            "balance_after_sol = balance_before_sol + delta_sol", name="sol_balance_adds_up"
        ),
        CheckConstraint("balance_after_sol >= 0", name="sol_balance_non_negative"),
        CheckConstraint("sol_brl_rate > 0", name="rate_positive"),
        CheckConstraint("kind <> 'adjustment' OR note IS NOT NULL", name="adjustment_has_note"),
        Index(None, "mode", "ts"),
    )


# --------------------------------------------------------------------------- coletor


class CollectorGap(Base):
    """Período sem coleta (RF1.5). `ended_at` NULL = lacuna em aberto."""

    __tablename__ = "collector_gaps"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    component: Mapped[str] = mapped_column(String(50), comment="Ex.: detector, snapshots")
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    reason: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ends_after_start"),
        Index(None, "started_at"),
        # No máximo uma lacuna aberta por componente.
        Index(
            "uq_collector_gaps_one_open_per_component",
            "component",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )


# --------------------------------------------------------------------------- operação


class ServiceHeartbeat(Base):
    """Último batimento de cada serviço; o painel deduz daqui se ele está vivo."""

    __tablename__ = "service_heartbeats"

    service: Mapped[str] = mapped_column(String(50), primary_key=True)
    last_beat_at: Mapped[datetime]
    started_at: Mapped[datetime] = mapped_column(comment="Quando o processo atual subiu")
    version: Mapped[str] = mapped_column(String(32))

    __table_args__ = (CheckConstraint("last_beat_at >= started_at", name="beat_after_start"),)


class ProviderUsage(Base):
    """Créditos e requisições por provedor e por dia (UTC)."""

    __tablename__ = "provider_usage"

    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    credits: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    requests: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    updated_at: Mapped[datetime] = _utc_now_default()

    __table_args__ = (CheckConstraint("credits >= 0 AND requests >= 0", name="non_negative"),)


class WalletTransaction(Base):
    """Transação da carteira de teste, lida pelo endereço público (gate da Fase 0).

    A cotação é a do momento da importação; a cotação histórica para fins
    fiscais fica com o módulo `fiscal`.
    """

    __tablename__ = "wallet_transactions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    wallet: Mapped[str] = mapped_column(Address)
    signature: Mapped[str] = mapped_column(Signature, unique=True)
    slot: Mapped[int] = mapped_column(BigInteger)
    block_time: Mapped[datetime]
    succeeded: Mapped[bool]
    fee_sol: Mapped[Decimal] = mapped_column(SolAmount)
    sol_delta: Mapped[Decimal] = mapped_column(
        SolAmount, comment="Variação do saldo da carteira, já com a taxa"
    )
    token_deltas: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, comment="[{mint, delta}] com delta em texto decimal"
    )
    sol_brl_rate: Mapped[Decimal] = mapped_column(Rate)
    sol_delta_brl: Mapped[Decimal] = mapped_column(BrlAmount)
    fee_brl: Mapped[Decimal] = mapped_column(BrlAmount)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)
    imported_at: Mapped[datetime] = _utc_now_default()

    __table_args__ = (
        CheckConstraint("fee_sol >= 0 AND fee_brl >= 0", name="fee_non_negative"),
        Index(None, "wallet", "block_time"),
    )

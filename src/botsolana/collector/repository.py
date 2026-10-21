"""Acesso ao banco do coletor (papel `botsolana_collector`: sem DELETE).

Cada função abre a própria transação curta: o coletor nunca segura uma
transação aberta enquanto espera a rede.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from botsolana.core.clock import ensure_utc
from botsolana.core.money import sol_to_brl
from botsolana.db.models import (
    CollectorGap,
    ProviderUsage,
    ServiceHeartbeat,
    Token,
    TokenSnapshot,
    WalletTransaction,
)
from botsolana.providers.base import MarketSnapshot, MigrationEvent, WalletTransactionData

if TYPE_CHECKING:
    from botsolana.collector.onchain import OnchainData

# Padrão do protocolo pump.fun; o enriquecimento on-chain confirma (ADR 0004).
PUMPFUN_TOKEN_DECIMALS = 6
PUMPFUN_PLATFORM = "pump.fun"


def _json_safe(value: Any) -> Any:
    """Troca `Decimal` por texto para gravar em JSONB sem perder casas decimais.

    O cliente HTTP lê números com casas como `Decimal` (dinheiro nunca em float),
    e o driver do JSONB não sabe serializá-los.
    """
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


@dataclass(frozen=True, slots=True)
class TrackedToken:
    mint: str
    detected_at: datetime
    last_snapshot_at: datetime | None
    last_onchain_at: datetime | None = None
    holder_counts: int = 0  # snapshots com contagem de holders já gravados
    pool_address: str | None = None


class CollectorRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    # ---------------------------------------------------------------- tokens

    async def insert_migrated_token(
        self, event: MigrationEvent, *, source: str, detected_at: datetime
    ) -> bool:
        """Grava o token detectado. Devolve `False` se ele já existia (evento repetido)."""
        statement = (
            insert(Token)
            .values(
                mint=event.mint,
                decimals=PUMPFUN_TOKEN_DECIMALS,
                launch_platform=PUMPFUN_PLATFORM,
                detected_at=ensure_utc(detected_at),
                source=source,
            )
            .on_conflict_do_nothing(index_elements=[Token.mint])
            .returning(Token.mint)
        )
        async with self._engine.begin() as conn:
            result = await conn.execute(statement)
            return result.scalar_one_or_none() is not None

    # ---------------------------------------------------------------- operação (ADR 0008)

    async def beat(
        self, service: str, *, now: datetime, started_at: datetime, version: str
    ) -> None:
        """Atualiza o batimento do serviço; o painel deduz daqui se ele está vivo."""
        statement = insert(ServiceHeartbeat).values(
            service=service,
            last_beat_at=ensure_utc(now),
            started_at=ensure_utc(started_at),
            version=version,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ServiceHeartbeat.service],
            set_={
                "last_beat_at": statement.excluded.last_beat_at,
                "started_at": statement.excluded.started_at,
                "version": statement.excluded.version,
            },
        )
        async with self._engine.begin() as conn:
            await conn.execute(statement)

    async def add_provider_usage(
        self, provider: str, day: date, *, credits: int, requests: int, now: datetime
    ) -> None:
        """Soma o uso no banco (sem ler e reescrever), para não perder incrementos."""
        statement = insert(ProviderUsage).values(
            provider=provider,
            day=day,
            credits=credits,
            requests=requests,
            updated_at=ensure_utc(now),
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ProviderUsage.provider, ProviderUsage.day],
            set_={
                "credits": ProviderUsage.credits + statement.excluded.credits,
                "requests": ProviderUsage.requests + statement.excluded.requests,
                "updated_at": statement.excluded.updated_at,
            },
        )
        async with self._engine.begin() as conn:
            await conn.execute(statement)

    # ---------------------------------------------------------------- carteira de teste

    async def latest_wallet_signature(self, wallet: str) -> str | None:
        """Assinatura mais recente já importada (ponto de partida da próxima consulta)."""
        statement = (
            select(WalletTransaction.signature)
            .where(WalletTransaction.wallet == wallet)
            .order_by(WalletTransaction.slot.desc(), WalletTransaction.id.desc())
            .limit(1)
        )
        async with self._engine.connect() as conn:
            return (await conn.execute(statement)).scalar_one_or_none()

    async def save_wallet_transaction(
        self, wallet: str, tx: WalletTransactionData, *, sol_brl_rate: Decimal
    ) -> bool:
        """Grava a transação. Devolve `False` se ela já tinha sido importada."""
        statement = (
            insert(WalletTransaction)
            .values(
                wallet=wallet,
                signature=tx.signature,
                slot=tx.slot,
                block_time=ensure_utc(tx.block_time),
                succeeded=tx.succeeded,
                fee_sol=tx.fee_sol,
                sol_delta=tx.sol_delta,
                token_deltas=[{"mint": d.mint, "delta": str(d.delta)} for d in tx.token_deltas],
                sol_brl_rate=sol_brl_rate,
                sol_delta_brl=sol_to_brl(tx.sol_delta, sol_brl_rate),
                fee_brl=sol_to_brl(tx.fee_sol, sol_brl_rate),
                raw=_json_safe(tx.raw),
            )
            .on_conflict_do_nothing(index_elements=[WalletTransaction.signature])
            .returning(WalletTransaction.id)
        )
        async with self._engine.begin() as conn:
            return (await conn.execute(statement)).scalar_one_or_none() is not None

    # ---------------------------------------------------------------- lacunas (RF1.5)

    async def open_gap(self, component: str, started_at: datetime, reason: str) -> bool:
        """Abre uma lacuna; não faz nada se já houver uma aberta para o componente."""
        statement = (
            insert(CollectorGap)
            .values(component=component, started_at=ensure_utc(started_at), reason=reason)
            .on_conflict_do_nothing(
                index_elements=[CollectorGap.component],
                index_where=CollectorGap.ended_at.is_(None),
            )
            .returning(CollectorGap.id)
        )
        async with self._engine.begin() as conn:
            result = await conn.execute(statement)
            return result.scalar_one_or_none() is not None

    async def record_gap(
        self, component: str, started_at: datetime, ended_at: datetime, reason: str
    ) -> None:
        """Grava uma lacuna já encerrada (ex.: PC suspenso, descoberto só ao acordar)."""
        statement = insert(CollectorGap).values(
            component=component,
            started_at=ensure_utc(started_at),
            ended_at=ensure_utc(ended_at),
            reason=reason,
        )
        async with self._engine.begin() as conn:
            await conn.execute(statement)

    async def close_gap(self, component: str, ended_at: datetime) -> bool:
        """Fecha a lacuna aberta do componente. Devolve `False` se não havia nenhuma."""
        statement = (
            update(CollectorGap)
            .where(CollectorGap.component == component, CollectorGap.ended_at.is_(None))
            .values(ended_at=ensure_utc(ended_at))
            .returning(CollectorGap.id)
        )
        async with self._engine.begin() as conn:
            result = await conn.execute(statement)
            return result.scalar_one_or_none() is not None

    async def has_open_gap(self, component: str) -> bool:
        return await self.open_gap_reason(component) is not None

    async def open_gap_reason(self, component: str) -> str | None:
        """Motivo da lacuna aberta do componente; `None` se não houver."""
        statement = select(CollectorGap.reason).where(
            CollectorGap.component == component, CollectorGap.ended_at.is_(None)
        )
        async with self._engine.connect() as conn:
            return (await conn.execute(statement)).scalar_one_or_none()

    async def last_activity(self) -> datetime | None:
        """Último sinal de que o coletor estava rodando (para estimar paradas inesperadas)."""
        candidates = (
            select(func.max(Token.detected_at)).scalar_subquery(),
            select(func.max(TokenSnapshot.ts)).scalar_subquery(),
            select(func.max(CollectorGap.ended_at)).scalar_subquery(),
        )
        async with self._engine.connect() as conn:
            value = (await conn.execute(select(func.greatest(*candidates)))).scalar_one()
        return value if value is None else ensure_utc(value)

    # ---------------------------------------------------------------- snapshots (RF1.2)

    async def alive_tokens(self, ignored: Collection[str] = ()) -> list[TrackedToken]:
        """Tokens ainda vivos, com o estado da coleta de cada um (usa o índice mint+ts).

        `ignored`: mints que não são memecoins (ADR 0009); ficam no banco, mas não são
        mais acompanhados.
        """

        def per_token(column: Any, *conditions: Any) -> Any:
            return (
                select(column)
                .where(TokenSnapshot.mint == Token.mint, *conditions)
                .correlate(Token)
                .scalar_subquery()
            )

        statement = select(
            Token.mint,
            Token.detected_at,
            per_token(func.max(TokenSnapshot.ts)),
            per_token(func.max(TokenSnapshot.ts), TokenSnapshot.top_holders.is_not(None)),
            per_token(func.count(), TokenSnapshot.holders.is_not(None)),
            Token.pool_address,
        ).where(Token.dead_at.is_(None))
        if ignored:
            statement = statement.where(Token.mint.not_in(list(ignored)))
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [
            TrackedToken(
                mint=row[0],
                detected_at=ensure_utc(row[1]),
                last_snapshot_at=None if row[2] is None else ensure_utc(row[2]),
                last_onchain_at=None if row[3] is None else ensure_utc(row[3]),
                holder_counts=row[4],
                pool_address=row[5],
            )
            for row in rows
        ]

    async def onchain_snapshots_since(self, since: datetime) -> tuple[int, int]:
        """Snapshots com top holders e com contagem de holders desde `since`."""
        statement = select(
            func.count().filter(TokenSnapshot.top_holders.is_not(None)),
            func.count().filter(TokenSnapshot.holders.is_not(None)),
        ).where(TokenSnapshot.ts >= ensure_utc(since))
        async with self._engine.connect() as conn:
            row = (await conn.execute(statement)).one()
        return int(row[0]), int(row[1])

    async def save_market_snapshots(
        self,
        ts: datetime,
        mints: Sequence[str],
        data: dict[str, MarketSnapshot],
        *,
        sol_brl_rate: Decimal | None,
        source: str,
        dead_liquidity_sol: Decimal,
        onchain: dict[str, OnchainData] | None = None,
    ) -> list[str]:
        """Grava um snapshot por token pedido e devolve os que morreram (RF1.4).

        Token sem dados no provedor também ganha uma linha (valores NULL): registra
        que foi checado e evita consultá-lo de novo a cada ciclo.
        """
        ts = ensure_utc(ts)
        rows: list[dict[str, Any]] = []
        died: list[str] = []
        onchain = onchain or {}
        for mint in mints:
            snap = data.get(mint)
            chain = onchain.get(mint)
            rows.append(
                {
                    "mint": mint,
                    "ts": ts,
                    "price_sol": snap.price_sol if snap else None,
                    "liquidity_sol": snap.liquidity_sol if snap else None,
                    "pool_sol": snap.pool_sol if snap else None,
                    "market_cap_sol": snap.market_cap_sol if snap else None,
                    "volume_5m_sol": snap.volume_5m_sol if snap else None,
                    "volume_1h_sol": snap.volume_1h_sol if snap else None,
                    "volume_24h_sol": snap.volume_24h_sol if snap else None,
                    "holders": chain.holders if chain else None,
                    "top10_pct_adjusted": chain.top10_pct_adjusted if chain else None,
                    "top_holders": chain.top_holders if chain else None,
                    "sol_brl_rate": sol_brl_rate,
                    "source": f"{source}+helius" if chain else source,
                }
            )
            if snap and snap.liquidity_sol is not None and snap.liquidity_sol <= dead_liquidity_sol:
                died.append(mint)

        async with self._engine.begin() as conn:
            if rows:
                await conn.execute(
                    insert(TokenSnapshot)
                    .values(rows)
                    .on_conflict_do_nothing(index_elements=[TokenSnapshot.mint, TokenSnapshot.ts])
                )
            for snap in data.values():
                # Preenche nome, símbolo e pool só quando ainda estão vazios.
                await conn.execute(
                    update(Token)
                    .where(Token.mint == snap.mint)
                    .values(
                        name=func.coalesce(Token.name, snap.name),
                        symbol=func.coalesce(Token.symbol, snap.symbol),
                        pool_address=func.coalesce(Token.pool_address, snap.pair_address),
                    )
                )
            for chain in onchain.values():
                info = chain.mint_info
                if info is None:
                    continue
                # Autoridades e casas decimais confirmadas on-chain (NULL = revogada).
                await conn.execute(
                    update(Token)
                    .where(Token.mint == info.mint)
                    .values(
                        decimals=info.decimals,
                        mint_authority=info.mint_authority,
                        freeze_authority=info.freeze_authority,
                        authorities_checked_at=ts,
                    )
                )
            if died:
                await conn.execute(
                    update(Token)
                    .where(Token.mint.in_(died), Token.dead_at.is_(None))
                    .values(dead_at=ts)
                )
        return died

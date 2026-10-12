"""Acesso ao banco do coletor (papel `botsolana_collector`: sem DELETE).

Cada função abre a própria transação curta: o coletor nunca segura uma
transação aberta enquanto espera a rede.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from botsolana.core.clock import ensure_utc
from botsolana.db.models import CollectorGap, Token, TokenSnapshot
from botsolana.providers.base import MarketSnapshot, MigrationEvent

# Padrão do protocolo pump.fun; o enriquecimento on-chain confirma (ADR 0004).
PUMPFUN_TOKEN_DECIMALS = 6
PUMPFUN_PLATFORM = "pump.fun"


@dataclass(frozen=True, slots=True)
class TrackedToken:
    mint: str
    detected_at: datetime
    last_snapshot_at: datetime | None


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
        statement = select(CollectorGap.id).where(
            CollectorGap.component == component, CollectorGap.ended_at.is_(None)
        )
        async with self._engine.connect() as conn:
            return (await conn.execute(statement)).first() is not None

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

    async def alive_tokens(self) -> list[TrackedToken]:
        """Tokens ainda vivos, com o horário do último snapshot (usa o índice mint+ts)."""
        last = (
            select(func.max(TokenSnapshot.ts))
            .where(TokenSnapshot.mint == Token.mint)
            .correlate(Token)
            .scalar_subquery()
        )
        statement = select(Token.mint, Token.detected_at, last).where(Token.dead_at.is_(None))
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [
            TrackedToken(
                mint=row[0],
                detected_at=ensure_utc(row[1]),
                last_snapshot_at=None if row[2] is None else ensure_utc(row[2]),
            )
            for row in rows
        ]

    async def save_market_snapshots(
        self,
        ts: datetime,
        mints: Sequence[str],
        data: dict[str, MarketSnapshot],
        *,
        sol_brl_rate: Decimal | None,
        source: str,
        dead_liquidity_sol: Decimal,
    ) -> list[str]:
        """Grava um snapshot por token pedido e devolve os que morreram (RF1.4).

        Token sem dados no provedor também ganha uma linha (valores NULL): registra
        que foi checado e evita consultá-lo de novo a cada ciclo.
        """
        ts = ensure_utc(ts)
        rows: list[dict[str, Any]] = []
        died: list[str] = []
        for mint in mints:
            snap = data.get(mint)
            rows.append(
                {
                    "mint": mint,
                    "ts": ts,
                    "price_sol": snap.price_sol if snap else None,
                    "liquidity_sol": snap.liquidity_sol if snap else None,
                    "market_cap_sol": snap.market_cap_sol if snap else None,
                    "volume_5m_sol": snap.volume_5m_sol if snap else None,
                    "volume_1h_sol": snap.volume_1h_sol if snap else None,
                    "volume_24h_sol": snap.volume_24h_sol if snap else None,
                    "sol_brl_rate": sol_brl_rate,
                    "source": source,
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
            if died:
                await conn.execute(
                    update(Token)
                    .where(Token.mint.in_(died), Token.dead_at.is_(None))
                    .values(dead_at=ts)
                )
        return died

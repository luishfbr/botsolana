"""Acesso ao banco do coletor (papel `botsolana_collector`: sem DELETE).

Cada função abre a própria transação curta: o coletor nunca segura uma
transação aberta enquanto espera a rede.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from botsolana.core.clock import ensure_utc
from botsolana.db.models import CollectorGap, Token, TokenSnapshot
from botsolana.providers.base import MigrationEvent

# Padrão do protocolo pump.fun; o enriquecimento on-chain confirma (ADR 0004).
PUMPFUN_TOKEN_DECIMALS = 6
PUMPFUN_PLATFORM = "pump.fun"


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

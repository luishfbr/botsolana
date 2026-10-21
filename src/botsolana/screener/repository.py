"""Acesso ao banco do screener (papel `botsolana_screener`; ADR 0012).

Lê tokens e snapshots, grava avaliações e o próprio batimento. Nada mais: o
papel não tem permissão para o resto, e nenhuma permissão de DELETE.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from botsolana.core.clock import ensure_utc
from botsolana.db.models import ScreenerResult, ServiceHeartbeat, Token, TokenSnapshot


@dataclass(frozen=True, slots=True)
class Candidate:
    """Token jovem com um snapshot ainda não avaliado (o mais recente dele)."""

    mint: str
    detected_at: datetime
    authorities_checked_at: datetime | None
    mint_authority: str | None
    freeze_authority: str | None
    snapshot_id: int
    snapshot_ts: datetime
    liquidity_sol: Decimal | None
    top10_pct_adjusted: Decimal | None
    holders: int | None
    volume_5m_sol: Decimal | None
    volume_1h_sol: Decimal | None


@dataclass(frozen=True, slots=True)
class Assessment:
    mint: str
    snapshot_id: int
    ts: datetime
    screener_version: str
    criteria: dict[str, Any]
    approved: bool


class ScreenerRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def candidates(
        self, now: datetime, max_age: timedelta, ignored: Collection[str] = ()
    ) -> list[Candidate]:
        """Tokens vivos com menos de `max_age` cujo último snapshot ainda não foi avaliado."""
        latest = (
            select(
                TokenSnapshot.mint,
                func.max(TokenSnapshot.id).label("snapshot_id"),
            )
            .join(Token, Token.mint == TokenSnapshot.mint)
            .where(Token.detected_at > ensure_utc(now) - max_age, Token.dead_at.is_(None))
            .group_by(TokenSnapshot.mint)
            .subquery()
        )
        already = select(ScreenerResult.snapshot_id).where(
            ScreenerResult.snapshot_id == latest.c.snapshot_id
        )
        statement = (
            select(
                Token.mint,
                Token.detected_at,
                Token.authorities_checked_at,
                Token.mint_authority,
                Token.freeze_authority,
                TokenSnapshot.id,
                TokenSnapshot.ts,
                TokenSnapshot.liquidity_sol,
                TokenSnapshot.top10_pct_adjusted,
                TokenSnapshot.holders,
                TokenSnapshot.volume_5m_sol,
                TokenSnapshot.volume_1h_sol,
            )
            .join(latest, latest.c.mint == Token.mint)
            .join(TokenSnapshot, TokenSnapshot.id == latest.c.snapshot_id)
            .where(~already.exists())
            .order_by(Token.detected_at)
        )
        if ignored:
            statement = statement.where(Token.mint.not_in(list(ignored)))
        async with self._engine.connect() as conn:
            rows = (await conn.execute(statement)).all()
        return [
            Candidate(
                mint=r[0],
                detected_at=ensure_utc(r[1]),
                authorities_checked_at=None if r[2] is None else ensure_utc(r[2]),
                mint_authority=r[3],
                freeze_authority=r[4],
                snapshot_id=r[5],
                snapshot_ts=ensure_utc(r[6]),
                liquidity_sol=r[7],
                top10_pct_adjusted=r[8],
                holders=r[9],
                volume_5m_sol=r[10],
                volume_1h_sol=r[11],
            )
            for r in rows
        ]

    async def approved_before(self, mints: Collection[str]) -> set[str]:
        """Quais destes tokens já tiveram alguma avaliação aprovada."""
        if not mints:
            return set()
        statement = (
            select(ScreenerResult.mint)
            .where(ScreenerResult.mint.in_(list(mints)), ScreenerResult.approved)
            .distinct()
        )
        async with self._engine.connect() as conn:
            return set((await conn.execute(statement)).scalars())

    async def save(self, assessments: Sequence[Assessment]) -> None:
        if not assessments:
            return
        rows = [
            {
                "mint": a.mint,
                "snapshot_id": a.snapshot_id,
                "ts": ensure_utc(a.ts),
                "screener_version": a.screener_version,
                "criteria": a.criteria,
                "score": None,  # pesos ainda não definidos (ADR 0012)
                "approved": a.approved,
            }
            for a in assessments
        ]
        async with self._engine.begin() as conn:
            await conn.execute(insert(ScreenerResult), rows)

    # ---------------------------------------------------------------- batimento (ADR 0012)

    async def beat(
        self, service: str, *, now: datetime, started_at: datetime, version: str
    ) -> None:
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
        # O screener não grava uso de provedor (sem permissão em provider_usage; ADR 0012).
        # Nunca é chamado: o serviço sobe o batimento sem medidores.
        raise NotImplementedError("o screener não registra uso de provedores")

"""Batimento no banco e uso dos provedores, lidos pelo painel (ADR 0008).

O arquivo de `health.py` continua servindo ao healthcheck do Docker; este
módulo leva a mesma informação ao banco, que é o único canal entre serviços.

O uso dos provedores é somado em memória pelos clientes e gravado a cada
batimento: no pior caso, uma queda perde os créditos dos últimos segundos.
O uso pendente é atribuído ao dia (UTC) do momento da gravação.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from botsolana.collector.health import HEARTBEAT_SECONDS
from botsolana.core.clock import Clock
from botsolana.core.logging import get_logger

log = get_logger("botsolana.collector.heartbeat")


class UsageCounter(Protocol):
    """Cliente de provedor que conta o próprio uso desde que foi criado."""

    @property
    def credits_spent(self) -> int: ...

    @property
    def requests_made(self) -> int: ...


class HeartbeatStore(Protocol):
    async def beat(
        self, service: str, *, now: datetime, started_at: datetime, version: str
    ) -> None: ...

    async def add_provider_usage(
        self, provider: str, day: date, *, credits: int, requests: int, now: datetime
    ) -> None: ...


class UsageMeter:
    """Guarda quanto do contador de um cliente já foi gravado no banco."""

    def __init__(self, provider: str, counter: UsageCounter) -> None:
        self.provider = provider
        self._counter = counter
        self._flushed_credits = 0
        self._flushed_requests = 0

    def pending(self) -> tuple[int, int]:
        return (
            self._counter.credits_spent - self._flushed_credits,
            self._counter.requests_made - self._flushed_requests,
        )

    def mark_flushed(self, credits: int, requests: int) -> None:
        self._flushed_credits += credits
        self._flushed_requests += requests


@dataclass(frozen=True, slots=True)
class ServiceIdentity:
    name: str
    version: str
    started_at: datetime


async def beat_once(
    store: HeartbeatStore,
    clock: Clock,
    service: ServiceIdentity,
    meters: Sequence[UsageMeter],
) -> None:
    now = clock.now()
    await store.beat(service.name, now=now, started_at=service.started_at, version=service.version)
    for meter in meters:
        credits, requests = meter.pending()
        if credits == 0 and requests == 0:
            continue
        await store.add_provider_usage(
            meter.provider, now.date(), credits=credits, requests=requests, now=now
        )
        # Só marca depois de gravar: se o banco falhar, o uso vai no próximo batimento.
        meter.mark_flushed(credits, requests)


async def write_db_heartbeats(
    store: HeartbeatStore,
    clock: Clock,
    service: ServiceIdentity,
    meters: Sequence[UsageMeter],
    interval: float = HEARTBEAT_SECONDS,
) -> None:
    """Laço do batimento. Falha de banco é registrada e não derruba o coletor."""
    while True:
        try:
            await beat_once(store, clock, service, meters)
        except (SQLAlchemyError, OSError) as exc:
            log.warning("db_heartbeat_failed", error=type(exc).__name__)
        await asyncio.sleep(interval)

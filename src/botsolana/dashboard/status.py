"""Regras puras da aba Operação: estado dos serviços e gate da Fase 0.

Gate da Fase 0 ("coletor rodando 72h seguidas com lacunas registradas"):
- conta o tempo desde o fim da última lacuna de falha;
- pausa planejada (fora da janela, ADR 0006) NÃO zera a contagem: o coletor
  continua rodando e coletando dados de mercado;
- qualquer outra lacuna zera, e uma lacuna de falha aberta mantém a contagem em zero;
- batimento parado também zera: o coletor pode ter caído sem registrar nada ainda.
- falha on-chain de um token só (provedor respondendo) não é lacuna e não zera (ADR 0009).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from botsolana.collector.windows import REASON_PLANNED_PAUSE

HUNDRED = Decimal(100)


class ServiceState(StrEnum):
    RUNNING = "running"
    STALE = "stale"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class Heartbeat:
    service: str
    last_beat_at: datetime
    started_at: datetime
    version: str


@dataclass(frozen=True, slots=True)
class Gap:
    component: str
    started_at: datetime
    ended_at: datetime | None
    reason: str

    @property
    def is_failure(self) -> bool:
        return self.reason != REASON_PLANNED_PAUSE


@dataclass(frozen=True, slots=True)
class GateProgress:
    target_hours: int
    since: datetime | None
    continuous: timedelta
    blocker: str | None  # por que a contagem está parada, quando está

    @property
    def pct(self) -> Decimal:
        target = Decimal(self.target_hours * 3600)
        done = Decimal(int(self.continuous.total_seconds()))
        return min(HUNDRED, done * HUNDRED / target)

    @property
    def reached(self) -> bool:
        return self.continuous >= timedelta(hours=self.target_hours)


def service_state(beat: Heartbeat | None, now: datetime, stale_after: timedelta) -> ServiceState:
    if beat is None:
        return ServiceState.MISSING
    if now - beat.last_beat_at > stale_after:
        return ServiceState.STALE
    return ServiceState.RUNNING


def gate_progress(
    open_gaps: Sequence[Gap],
    last_failure_end: datetime | None,
    beat: Heartbeat | None,
    now: datetime,
    *,
    stale_after: timedelta,
    target_hours: int,
) -> GateProgress:
    """`open_gaps`: lacunas abertas; `last_failure_end`: fim da última lacuna de falha."""

    def stopped(blocker: str) -> GateProgress:
        return GateProgress(target_hours, None, timedelta(0), blocker)

    if beat is None:
        return stopped("o coletor ainda não registrou nenhum batimento")
    if service_state(beat, now, stale_after) is ServiceState.STALE:
        return stopped("o coletor parou de mandar batimento")
    open_failures = [g for g in open_gaps if g.is_failure]
    if open_failures:
        first = min(open_failures, key=lambda g: g.started_at)
        return stopped(f"lacuna aberta em {first.component}: {first.reason}")
    since = last_failure_end if last_failure_end is not None else beat.started_at
    return GateProgress(target_hours, since, max(timedelta(0), now - since), None)

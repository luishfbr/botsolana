"""Regras puras da aba Operação: estado dos serviços e gate da Fase 0.

Gate da Fase 0 ("coletor rodando N horas seguidas com lacunas registradas"; ADRs 0014 e 0019):
- conta o tempo de pé do processo do coletor, desde o último início;
- zera quando o coletor reinicia (inclusive depois de uma parada inesperada) ou
  fica congelado com o PC em repouso (lacuna de suspensão; ADR 0015);
- com o batimento atrasado, a contagem fica parada em zero;
- lacunas de provedor (Helius, DexScreener, PumpPortal) e pausas planejadas NÃO
  zeram: ficam registradas e aparecem no painel, e contam no critério de dias
  sem falha da Fase 2.
"""

from __future__ import annotations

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
    beat: Heartbeat | None,
    now: datetime,
    *,
    stale_after: timedelta,
    target_hours: int,
    suspended_until: datetime | None = None,
) -> GateProgress:
    """`beat`: batimento do coletor; `suspended_until`: fim da última suspensão do PC."""

    def stopped(blocker: str) -> GateProgress:
        return GateProgress(target_hours, None, timedelta(0), blocker)

    if beat is None:
        return stopped("o coletor ainda não registrou nenhum batimento")
    if service_state(beat, now, stale_after) is ServiceState.STALE:
        return stopped("o coletor parou de mandar batimento")
    since = beat.started_at
    if suspended_until is not None and suspended_until > since:
        since = suspended_until
    return GateProgress(target_hours, since, max(timedelta(0), now - since), None)

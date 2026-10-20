"""Registro de lacunas de coleta (RF1.5).

Regras:
- Queda de conexão abre uma lacuna; a reconexão a fecha.
- Desligamento normal do coletor abre uma lacuna, fechada na próxima conexão.
- Se o coletor iniciar SEM lacuna aberta, a parada anterior foi inesperada
  (queda do PC, falta de energia, crash). A lacuna é aberta com início na
  última atividade registrada no banco: é uma estimativa conservadora e o
  motivo diz isso explicitamente.
- Fora da janela de coleta (ADR 0006), o componente fica com uma lacuna de
  motivo exatamente `planned_pause`, que não conta como falha nos gates.
"""

from __future__ import annotations

from botsolana.collector.repository import CollectorRepository
from botsolana.collector.windows import REASON_PLANNED_PAUSE
from botsolana.core.clock import Clock
from botsolana.core.logging import get_logger

log = get_logger(__name__)

REASON_SHUTDOWN = "coletor desligado normalmente"
REASON_UNEXPECTED = (
    "parada inesperada do coletor (PC desligado, queda de energia ou erro); "
    "início estimado pela última atividade registrada"
)
REASON_STARTUP = "inicialização do coletor"


class GapTracker:
    """Implementa `ConnectionListener` para um componente do coletor."""

    def __init__(self, repository: CollectorRepository, clock: Clock, component: str) -> None:
        self._repo = repository
        self._clock = clock
        self.component = component

    async def reconcile_on_startup(self) -> None:
        if await self._repo.has_open_gap(self.component):
            log.info("gap_still_open_from_previous_run", component=self.component)
            return
        last = await self._repo.last_activity()
        if last is None:
            await self._repo.open_gap(self.component, self._clock.now(), REASON_STARTUP)
            log.info("gap_opened_first_start", component=self.component)
            return
        await self._repo.open_gap(self.component, last, REASON_UNEXPECTED)
        log.warning("gap_opened_unexpected_stop", component=self.component, since=last.isoformat())

    async def on_connected(self) -> None:
        if await self._repo.close_gap(self.component, self._clock.now()):
            log.info("gap_closed", component=self.component)

    async def on_disconnected(self, reason: str) -> None:
        if await self._repo.open_gap(self.component, self._clock.now(), reason):
            log.warning("gap_opened", component=self.component, reason=reason)

    async def on_planned_pause(self) -> None:
        """Troca qualquer lacuna aberta por uma pausa planejada a partir de agora."""
        current = await self._repo.open_gap_reason(self.component)
        if current == REASON_PLANNED_PAUSE:
            return
        now = self._clock.now()
        if current is not None:
            await self._repo.close_gap(self.component, now)
        await self._repo.open_gap(self.component, now, REASON_PLANNED_PAUSE)
        log.info("gap_opened_planned_pause", component=self.component)

    async def on_shutdown(self) -> None:
        await self._repo.open_gap(self.component, self._clock.now(), REASON_SHUTDOWN)
        log.info("gap_opened_shutdown", component=self.component)

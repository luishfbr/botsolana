"""Detecção de tokens novos (RF1.1): grava cada migração recebida, só dentro da janela."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence

from botsolana.collector.gaps import GapTracker
from botsolana.collector.repository import CollectorRepository
from botsolana.collector.windows import detection_end, next_detection_start
from botsolana.core.clock import Clock
from botsolana.core.config import CollectionWindow, WindowRulesConfig
from botsolana.core.logging import get_logger
from botsolana.providers.base import MigrationSource

log = get_logger(__name__)

Sleep = Callable[[float], Awaitable[None]]


class MigrationDetector:
    def __init__(
        self,
        source: MigrationSource,
        repository: CollectorRepository,
        clock: Clock,
        *,
        source_name: str,
        ignored: Mapping[str, str] | None = None,
    ) -> None:
        self._source = source
        self._repo = repository
        self._clock = clock
        self._source_name = source_name
        self._ignored = ignored or {}

    async def run(self) -> None:
        async for event in self._source.events():
            if (reason := self._ignored.get(event.mint)) is not None:
                # Não é memecoin (ex.: pool pump-amm de USDC); ADR 0009.
                log.info("token_ignored", mint=event.mint, reason=reason, pool=event.pool)
                continue
            inserted = await self._repo.insert_migrated_token(
                event, source=self._source_name, detected_at=self._clock.now()
            )
            log.info(
                "token_detected" if inserted else "token_already_known",
                mint=event.mint,
                pool=event.pool,
                signature=event.signature,
            )


class WindowedDetector:
    """Liga o detector só durante a janela de detecção (RF1.6; ADR 0006).

    Fora dela, o componente fica com uma lacuna `planned_pause` e o loop dorme até
    a próxima janela, conferindo de tempos em tempos (a configuração pode mudar
    com um restart, e o relógio do PC pode ter pulado).
    """

    def __init__(
        self,
        detector: MigrationDetector,
        gaps: GapTracker,
        clock: Clock,
        windows: Sequence[CollectionWindow],
        rules: WindowRulesConfig,
        *,
        sleep: Sleep = asyncio.sleep,
        max_sleep_seconds: float = 3600,
    ) -> None:
        self._detector = detector
        self._gaps = gaps
        self._clock = clock
        self._windows = windows
        self._rules = rules
        self._sleep = sleep
        self._max_sleep = max_sleep_seconds

    async def run(self) -> None:
        while await self.step():
            pass

    async def step(self) -> bool:
        """Uma volta do loop. `False` se o detector terminou sozinho (stream encerrado)."""
        now = self._clock.now()
        end = detection_end(self._windows, self._rules, now)
        if end is None:
            await self._gaps.on_planned_pause()
            start = next_detection_start(self._windows, self._rules, now)
            if start is None:
                log.warning("no_future_collection_window")
                wait = self._max_sleep
            else:
                wait = min(self._max_sleep, (start - now).total_seconds())
            log.info("detection_paused", next_window=None if start is None else start.isoformat())
            await self._sleep(max(wait, 1.0))
            return True
        log.info("detection_window_open", until=end.isoformat())
        try:
            async with asyncio.timeout((end - now).total_seconds()) as scope:
                await self._detector.run()
        except TimeoutError:
            if not scope.expired():
                raise
            log.info("detection_window_closed")
            return True
        return False

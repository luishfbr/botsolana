"""Detecção de tokens novos (RF1.1): grava cada migração recebida."""

from __future__ import annotations

from botsolana.collector.repository import CollectorRepository
from botsolana.core.clock import Clock
from botsolana.core.logging import get_logger
from botsolana.providers.base import MigrationSource

log = get_logger(__name__)


class MigrationDetector:
    def __init__(
        self,
        source: MigrationSource,
        repository: CollectorRepository,
        clock: Clock,
        *,
        source_name: str,
    ) -> None:
        self._source = source
        self._repo = repository
        self._clock = clock
        self._source_name = source_name

    async def run(self) -> None:
        async for event in self._source.events():
            inserted = await self._repo.insert_migrated_token(
                event, source=self._source_name, detected_at=self._clock.now()
            )
            log.info(
                "token_detected" if inserted else "token_already_known",
                mint=event.mint,
                pool=event.pool,
                signature=event.signature,
            )

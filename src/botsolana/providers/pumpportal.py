"""Stream de migrações do pump.fun via WebSocket do PumpPortal (ADR 0004).

Comportamento:
- Conecta, assina `subscribeMigration` e entrega cada migração como `MigrationEvent`.
- Mensagens que não são migração (confirmação de assinatura, avisos) são ignoradas.
- Mensagens inválidas são registradas no log e descartadas; nunca derrubam o stream.
- Em qualquer queda, avisa o `ConnectionListener` (para registrar a lacuna) e
  reconecta com backoff exponencial com jitter, até o limite configurado.
- Mensagens acima de 1 MiB são recusadas pela biblioteca (proteção contra abuso).
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any

import websockets
from pydantic import ValidationError
from websockets.asyncio.client import ClientConnection

from botsolana.core.config import PumpPortalConfig
from botsolana.core.logging import get_logger
from botsolana.providers.base import ConnectionListener, MigrationEvent

log = get_logger(__name__)

MAX_MESSAGE_BYTES = 1 * 1024 * 1024
OPEN_TIMEOUT_SECONDS = 15
SUBSCRIBE_MESSAGE = json.dumps({"method": "subscribeMigration"})
_LOG_PAYLOAD_CHARS = 300

Connect = Callable[..., Any]
Sleep = Callable[[float], Awaitable[None]]


def parse_message(raw: str | bytes) -> MigrationEvent | None:
    """Converte uma mensagem do PumpPortal em evento; `None` se não for migração."""
    if isinstance(raw, bytes):
        log.warning("pumpportal_binary_message_ignored", size=len(raw))
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("pumpportal_invalid_json", payload=raw[:_LOG_PAYLOAD_CHARS])
        return None
    if not isinstance(data, dict) or "mint" not in data:
        # Confirmação de assinatura ou mensagem informativa.
        log.debug("pumpportal_non_event_message", payload=raw[:_LOG_PAYLOAD_CHARS])
        return None
    try:
        return MigrationEvent.model_validate(data)
    except ValidationError as exc:
        log.warning(
            "pumpportal_invalid_event",
            errors=exc.errors(include_url=False, include_input=False),
            payload=raw[:_LOG_PAYLOAD_CHARS],
        )
        return None


def backoff_delay(attempt: int, initial: float, maximum: float, rng: Callable[[], float]) -> float:
    """Backoff exponencial com "full jitter": evita reconexões sincronizadas."""
    ceiling = min(maximum, initial * 2.0**attempt)
    return max(initial, ceiling * rng())


class PumpPortalMigrationStream:
    def __init__(
        self,
        config: PumpPortalConfig,
        listener: ConnectionListener,
        *,
        connect: Connect = websockets.connect,
        sleep: Sleep = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._config = config
        self._listener = listener
        self._connect = connect
        self._sleep = sleep
        self._rng = rng

    async def events(self) -> AsyncGenerator[MigrationEvent]:
        attempt = 0
        while True:
            reason = "conexão encerrada pelo servidor"
            try:
                async with self._connect(
                    self._config.ws_url,
                    open_timeout=OPEN_TIMEOUT_SECONDS,
                    ping_interval=self._config.ping_interval_seconds,
                    ping_timeout=self._config.ping_interval_seconds,
                    max_size=MAX_MESSAGE_BYTES,
                ) as ws:
                    await self._subscribe(ws)
                    attempt = 0
                    async for raw in ws:
                        event = parse_message(raw)
                        if event is not None:
                            yield event
            except (OSError, TimeoutError, websockets.exceptions.WebSocketException) as exc:
                reason = f"{type(exc).__name__}: {exc}"[:500]

            delay = backoff_delay(
                attempt,
                self._config.reconnect_initial_seconds,
                self._config.reconnect_max_seconds,
                self._rng,
            )
            log.warning("pumpportal_disconnected", reason=reason, retry_in_seconds=round(delay, 1))
            await self._listener.on_disconnected(reason)
            attempt += 1
            await self._sleep(delay)

    async def _subscribe(self, ws: ClientConnection) -> None:
        await ws.send(SUBSCRIBE_MESSAGE)
        log.info("pumpportal_connected", url=self._config.ws_url)
        await self._listener.on_connected()

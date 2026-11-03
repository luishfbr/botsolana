"""Logs de programas da Solana em tempo real pela RPC pública (`logsSubscribe`; ADR 0025).

- Um WebSocket só. Os endereços fixos (programas) e os dinâmicos (pools com posição)
  são assinados de novo a cada reconexão.
- Notificações validadas com Pydantic. Transações que falharam e assinaturas já
  vistas (a mesma transação chega mais de uma vez) são descartadas aqui.
- Em queda, reconecta com backoff exponencial com jitter (mesmo cálculo do PumpPortal).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import random
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

import websockets
from pydantic import BaseModel, ConfigDict, ValidationError
from websockets.asyncio.client import ClientConnection

from botsolana.core.logging import get_logger
from botsolana.lab.config import FeedConfig
from botsolana.providers.pumpportal import backoff_delay

log = get_logger(__name__)

MAX_MESSAGE_BYTES = 4 * 1024 * 1024
OPEN_TIMEOUT_SECONDS = 15
# Sem nenhuma mensagem nesse tempo, a conexão é considerada morta.
SILENCE_TIMEOUT_SECONDS = 60

Sleep = Callable[[float], Awaitable[None]]
LogsHandler = Callable[[str, list[str]], None]  # (assinatura, linhas de log)


class _Value(BaseModel):
    model_config = ConfigDict(extra="ignore")
    signature: str
    err: Any = None
    logs: list[str] | None = None


class _Result(BaseModel):
    model_config = ConfigDict(extra="ignore")
    value: _Value


class _Params(BaseModel):
    model_config = ConfigDict(extra="ignore")
    result: _Result
    subscription: int


class _Notification(BaseModel):
    model_config = ConfigDict(extra="ignore")
    method: str
    params: _Params


class _Dedup:
    """Conjunto com tamanho limitado: esquece as assinaturas mais antigas."""

    def __init__(self, size: int) -> None:
        self._size = size
        self._order: deque[str] = deque()
        self._seen: set[str] = set()

    def first_time(self, key: str) -> bool:
        if key in self._seen:
            return False
        self._seen.add(key)
        self._order.append(key)
        if len(self._order) > self._size:
            self._seen.discard(self._order.popleft())
        return True


class LogsFeed:
    def __init__(
        self,
        config: FeedConfig,
        programs: tuple[str, ...],
        handler: LogsHandler,
        *,
        connect: Callable[..., Any] = websockets.connect,
        sleep: Sleep = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._config = config
        self._programs = programs
        self._handler = handler
        self._connect = connect
        self._sleep = sleep
        self._rng = rng
        self._dynamic: set[str] = set()
        self._ws: ClientConnection | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, str] = {}  # id do pedido -> endereço
        self._subs: dict[str, int] = {}  # endereço -> id da assinatura
        self._dedup = _Dedup(config.dedup_signatures)
        self.messages = 0
        self.failed = 0
        self.connected = False

    # ------------------------------------------------------------- assinaturas

    async def subscribe(self, address: str) -> None:
        if address in self._dynamic or address in self._programs:
            return
        self._dynamic.add(address)
        if self._ws is not None:
            await self._send_subscribe(self._ws, address)

    async def unsubscribe(self, address: str) -> None:
        if address not in self._dynamic:
            return
        self._dynamic.discard(address)
        sub = self._subs.pop(address, None)
        if self._ws is not None and sub is not None:
            await self._ws.send(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": next(self._ids),
                        "method": "logsUnsubscribe",
                        "params": [sub],
                    }
                )
            )

    async def _send_subscribe(self, ws: ClientConnection, address: str) -> None:
        request_id = next(self._ids)
        self._pending[request_id] = address
        await ws.send(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "logsSubscribe",
                    "params": [{"mentions": [address]}, {"commitment": self._config.commitment}],
                }
            )
        )

    # ------------------------------------------------------------------- laço

    async def run(self) -> None:
        attempt = 0
        while True:
            reason = "conexão encerrada pelo servidor"
            try:
                async with self._connect(
                    self._config.rpc_ws_url,
                    open_timeout=OPEN_TIMEOUT_SECONDS,
                    ping_interval=self._config.ping_interval_seconds,
                    ping_timeout=self._config.ping_interval_seconds,
                    max_size=MAX_MESSAGE_BYTES,
                ) as ws:
                    self._ws = ws
                    self._pending.clear()
                    self._subs.clear()
                    for address in (*self._programs, *sorted(self._dynamic)):
                        await self._send_subscribe(ws, address)
                    self.connected = True
                    attempt = 0
                    log.info("lab_feed_connected", url=self._config.rpc_ws_url)
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), SILENCE_TIMEOUT_SECONDS)
                        self._dispatch(raw)
            except TimeoutError:
                reason = f"sem mensagens por {SILENCE_TIMEOUT_SECONDS} s"
            except (OSError, websockets.exceptions.WebSocketException) as exc:
                reason = f"{type(exc).__name__}: {exc}"[:300]
            finally:
                self._ws = None
                self.connected = False
            delay = backoff_delay(
                attempt,
                self._config.reconnect_initial_seconds,
                self._config.reconnect_max_seconds,
                self._rng,
            )
            log.warning("lab_feed_disconnected", reason=reason, retry_in_seconds=round(delay, 1))
            attempt += 1
            await self._sleep(delay)

    def _dispatch(self, raw: str | bytes) -> None:
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            log.warning("lab_feed_invalid_json")
            return
        if not isinstance(data, dict):
            return
        if "id" in data:
            self._on_response(data)
            return
        try:
            note = _Notification.model_validate(data)
        except ValidationError:
            log.debug("lab_feed_unexpected_message", keys=sorted(data)[:5])
            return
        value = note.params.result.value
        self.messages += 1
        if value.err is not None or value.logs is None:
            self.failed += 1
            return
        if not self._dedup.first_time(value.signature):
            return
        self._handler(value.signature, value.logs)

    def _on_response(self, data: dict[str, Any]) -> None:
        address = self._pending.pop(data["id"], None) if isinstance(data["id"], int) else None
        if address is None:
            return
        result = data.get("result")
        if isinstance(result, int):
            self._subs[address] = result
            log.info("lab_feed_subscribed", address=address)
        else:
            log.warning("lab_feed_subscribe_failed", address=address, error=str(data)[:300])

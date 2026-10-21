"""Base HTTP comum a todos os provedores (CLAUDE.md §6: timeout, retry, rate limit).

- Toda chamada tem timeout.
- Retentativas com backoff exponencial e jitter para falhas transitórias
  (rede, 429 e 5xx), respeitando o cabeçalho `Retry-After` quando vier.
- Limite de requisições por minuto por provedor, aplicado antes de cada chamada.
- JSON lido com `Decimal` no lugar de float: nenhum preço perde precisão na entrada.
- Respostas acima de um tamanho máximo são recusadas.
- Só https; redirecionamentos não são seguidos (evita ser levado a outro host).
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import httpx

from botsolana import __version__
from botsolana.core.logging import get_logger

log = get_logger(__name__)

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER_SECONDS = 60.0
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
# O provedor respondeu, mas recusou o pedido (ex.: mint inválido): é falha do
# pedido, não do provedor (ADR 0009). 401/403 ficam de fora: indicam bloqueio.
REQUEST_ERROR_STATUS = frozenset({400, 404, 422})
USER_AGENT = f"botsolana/{__version__} (+https://github.com/luishfbr/botsolana)"

Sleep = Callable[[float], Awaitable[None]]


class ProviderError(RuntimeError):
    """Falha ao obter dados de um provedor depois das retentativas."""


class ProviderResponseError(ProviderError):
    """O provedor respondeu, mas recusou este pedido (ex.: um token específico).

    Não indica provedor fora do ar: quem chama decide se isola a falha (ADR 0009).
    """


class RateLimiter:
    """Espaça as chamadas para não passar de N por minuto (intervalo mínimo fixo)."""

    def __init__(
        self,
        per_minute: int,
        *,
        sleep: Sleep = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._interval = 60.0 / per_minute
        self._sleep = sleep
        self._monotonic = monotonic
        self._next_slot = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = self._monotonic()
            wait = self._next_slot - now
            if wait > 0:
                await self._sleep(wait)
                now += wait
            self._next_slot = now + self._interval


def build_client(
    timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds),
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=False,
        transport=transport,
    )


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return min(MAX_RETRY_AFTER_SECONDS, max(0.0, float(value)))
    except ValueError:
        return None


def _decode(response: httpx.Response) -> Any:
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ProviderError(f"resposta grande demais ({len(response.content)} bytes)")
    try:
        return json.loads(response.content, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ProviderError("resposta não é JSON válido") from exc


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    provider: str,
    limiter: RateLimiter | None = None,
    sleep: Sleep = asyncio.sleep,
    rng: Callable[[], float] = random.random,
) -> Any:
    """GET com retentativas; devolve o JSON (com Decimal) ou lança `ProviderError`."""
    return await _request_json(
        client, "GET", url, None, provider=provider, limiter=limiter, sleep=sleep, rng=rng
    )


async def post_json(
    client: httpx.AsyncClient,
    url: str,
    body: Any,
    *,
    provider: str,
    limiter: RateLimiter | None = None,
    sleep: Sleep = asyncio.sleep,
    rng: Callable[[], float] = random.random,
) -> Any:
    """POST de um corpo JSON, com as mesmas garantias de `get_json`.

    A URL nunca aparece em logs nem em erros: alguns provedores (Helius) exigem a
    chave de API na query string.
    """
    return await _request_json(
        client, "POST", url, body, provider=provider, limiter=limiter, sleep=sleep, rng=rng
    )


async def _request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    body: Any,
    *,
    provider: str,
    limiter: RateLimiter | None,
    sleep: Sleep,
    rng: Callable[[], float],
) -> Any:
    if not url.startswith("https://"):
        raise ProviderError(f"{provider}: URL sem https recusada")

    last_error = "erro desconhecido"
    for attempt in range(MAX_ATTEMPTS):
        if limiter is not None:
            await limiter.acquire()
        delay: float | None = None
        try:
            response = await client.request(method, url, json=body)
        except httpx.TransportError as exc:
            # Só o tipo do erro: a mensagem do httpx pode conter a URL (e a chave de API).
            last_error = type(exc).__name__
        else:
            if response.status_code == 200:
                return _decode(response)
            last_error = f"HTTP {response.status_code}"
            if response.status_code in REQUEST_ERROR_STATUS:
                raise ProviderResponseError(f"{provider}: {last_error}")
            if response.status_code not in RETRYABLE_STATUS:
                break
            delay = _retry_after_seconds(response)

        if attempt + 1 < MAX_ATTEMPTS:
            delay = delay if delay is not None else min(30.0, (2.0**attempt) * (0.5 + rng()))
            log.warning(
                "provider_retry",
                provider=provider,
                attempt=attempt + 1,
                error=last_error,
                retry_in_seconds=round(delay, 1),
            )
            await sleep(delay)

    raise ProviderError(f"{provider}: {last_error}")

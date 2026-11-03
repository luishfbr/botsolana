"""Pedidos pagos do token no DexScreener: perfil, anúncios e boosts (ADR 0029).

Endpoint público, sem chave: `GET {base}/orders/v1/solana/{mint}`. Em 31/10 ele
devolvia `{"orders": [{"type", "status", ...}], "boosts": [{"amount", ...}]}`.

Pagar o perfil (`tokenProfile`) ou um boost custa dinheiro ao dev. A hipótese (A9/B
do estudo) é que isso separa projetos com alguém por trás dos lançamentos sem
esforço. Só registro, no `entry_metrics`, no momento da entrada:

- `dex`: `ok` ou `falhou`;
- `dex_perfil_pago`: 1 se há um `tokenProfile` que não foi cancelado nem recusado;
- `dex_pedidos`: os pedidos, como `tipo:status`, ou `nenhum`;
- `dex_boosts`: a soma dos boosts.

A compra não espera pela consulta.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from decimal import Decimal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from botsolana.core.logging import get_logger
from botsolana.lab.config import DexConfig
from botsolana.providers.http import ProviderError, RateLimiter, build_client, get_json

log = get_logger(__name__)

PROVIDER = "dexscreener"
POLL_SECONDS = 0.5
NOT_PAID = frozenset({"cancelled", "rejected"})

Fields = dict[str, str]


class _Order(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str = Field(max_length=40)
    status: str = Field(max_length=20)


class _Boost(BaseModel):
    model_config = ConfigDict(extra="ignore")
    amount: Decimal = Field(default=Decimal(0), ge=0)


class _Orders(BaseModel):
    model_config = ConfigDict(extra="ignore")
    orders: list[_Order] = Field(default_factory=list, max_length=100)
    boosts: list[_Boost] = Field(default_factory=list, max_length=100)


def parse_orders(raw: object) -> Fields:
    try:
        data = _Orders.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("dexscreener: formato inesperado") from exc
    paid = any(o.type == "tokenProfile" and o.status not in NOT_PAID for o in data.orders)
    orders = sorted({f"{o.type}:{o.status}" for o in data.orders})
    boosts = sum((b.amount for b in data.boosts), Decimal(0))
    return {
        "dex": "ok",
        "dex_perfil_pago": "1" if paid else "0",
        "dex_pedidos": ",".join(orders) or "nenhum",
        "dex_boosts": f"{boosts:f}",
    }


async def fetch_orders(
    mint: str, config: DexConfig, client: httpx.AsyncClient, limiter: RateLimiter
) -> Fields:
    url = f"{config.base_url}/orders/v1/solana/{mint}"
    return parse_orders(await get_json(client, url, provider=PROVIDER, limiter=limiter))


async def dex_loop(
    get_config: Callable[[], DexConfig | None],
    take_requests: Callable[[], set[str]],
    deliver: Callable[[str, Fields], None],
) -> None:
    """Consulta os tokens pedidos pelo motor, um por vez, com rate limit."""
    session: tuple[DexConfig, httpx.AsyncClient, RateLimiter] | None = None
    try:
        while True:
            config = get_config()
            if config is None:
                take_requests()  # desligado: descarta os pedidos
                await asyncio.sleep(POLL_SECONDS)
                continue
            if session is None or session[0] != config:
                if session is not None:
                    await session[1].aclose()
                session = (
                    config,
                    build_client(config.timeout_seconds),
                    RateLimiter(config.per_minute),
                )
            _, client, limiter = session
            for mint in sorted(take_requests()):
                try:
                    fields = await fetch_orders(mint, config, client, limiter)
                except ProviderError as exc:
                    log.warning("lab_dex_failed", mint=mint, error=str(exc))
                    fields = {"dex": "falhou"}
                deliver(mint, fields)
            await asyncio.sleep(POLL_SECONDS)
    finally:
        if session is not None:
            await session[1].aclose()

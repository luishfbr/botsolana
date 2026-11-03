"""Cotação de troca pelo agregador Jupiter, sem executar (RF3.2; ADR 0021).

Endpoint: GET {base}/order?inputMint=...&outputMint=...&amount=...  (sem chave)

- Sem `taker`, o Jupiter devolve só a cotação (`transaction: null`).
- `outAmount` já vem sem a taxa do agregador (`feeBps`), antes do slippage.
- `priceImpactPct` é uma fração, e negativo significa perda (ex.: -0,0101 = 1,01%).
  Aqui vira percentual positivo de perda, na unidade de `entry.max_price_impact_pct`.
- Sem `taker`, as taxas de prioridade e o aluguel vêm zerados: ficam com o modelo de
  custos (RF3.3), não com a cotação.
- Mint inválido (HTTP 400), resposta fora do formato ou sem rota viram
  `ProviderResponseError`: falha só deste pedido (ADR 0009). Numa venda, o motor
  trata "sem rota" como venda impossível (RF3.4).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from botsolana.core.config import JupiterConfig
from botsolana.core.logging import get_logger
from botsolana.core.solana import SolanaAddress
from botsolana.providers.base import SwapQuote
from botsolana.providers.http import ProviderResponseError, RateLimiter, get_json

log = get_logger(__name__)

PROVIDER = "jupiter"
HUNDRED = Decimal(100)
MAX_ROUTE_LEGS = 10


class _SwapInfo(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    amm_key: SolanaAddress | None = Field(default=None, alias="ammKey")
    label: str = Field(default="", max_length=50)


class _Leg(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    percent: int = Field(ge=0, le=100)
    swap_info: _SwapInfo = Field(alias="swapInfo")


class _Order(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    input_mint: SolanaAddress = Field(alias="inputMint")
    output_mint: SolanaAddress = Field(alias="outputMint")
    in_amount: int = Field(alias="inAmount", ge=0)
    out_amount: int = Field(alias="outAmount", ge=0)
    price_impact_pct: Decimal = Field(alias="priceImpactPct")
    fee_bps: int = Field(default=0, alias="feeBps", ge=0)
    router: str = Field(default="", max_length=20)
    route_plan: list[_Leg] = Field(default_factory=list, alias="routePlan")
    error_code: int | str | None = Field(default=None, alias="errorCode")
    error_message: str | None = Field(default=None, alias="errorMessage")


def parse_order(input_mint: str, output_mint: str, amount: int, raw: object) -> SwapQuote:
    """Converte a resposta do `/order`; `ProviderResponseError` se não servir de cotação."""
    if isinstance(raw, dict) and "error" in raw:
        raise ProviderResponseError(f"{PROVIDER}: {str(raw['error'])[:200]}")
    try:
        order = _Order.model_validate(raw)
    except ValidationError as exc:
        log.warning(
            "jupiter_invalid_order",
            input_mint=input_mint,
            output_mint=output_mint,
            errors=exc.errors(include_url=False, include_input=False),
        )
        raise ProviderResponseError(f"{PROVIDER}: cotação inválida") from None
    if order.error_code is not None or order.error_message:
        raise ProviderResponseError(f"{PROVIDER}: sem rota ({str(order.error_message)[:200]})")
    if (order.input_mint, order.output_mint, order.in_amount) != (input_mint, output_mint, amount):
        raise ProviderResponseError(f"{PROVIDER}: cotação de outro par ou valor")
    if order.out_amount == 0 or not order.route_plan:
        raise ProviderResponseError(f"{PROVIDER}: sem rota")
    return SwapQuote(
        input_mint=order.input_mint,
        output_mint=order.output_mint,
        in_amount=order.in_amount,
        out_amount=order.out_amount,
        price_impact_pct=-order.price_impact_pct * HUNDRED,
        fee_bps=order.fee_bps,
        router=order.router[:20],
        route=tuple(_leg(leg) for leg in order.route_plan[:MAX_ROUTE_LEGS]),
    )


def _leg(leg: _Leg) -> dict[str, Any]:
    return {"dex": leg.swap_info.label, "pool": leg.swap_info.amm_key, "percent": leg.percent}


class JupiterClient:
    """Implementa `QuoteSource`."""

    def __init__(
        self, config: JupiterConfig, client: httpx.AsyncClient, limiter: RateLimiter | None = None
    ) -> None:
        self._config = config
        self._client = client
        self._limiter = limiter or RateLimiter(config.max_requests_per_minute)
        self.requests_made = 0

    async def quote(self, input_mint: str, output_mint: str, amount: int) -> SwapQuote:
        if amount <= 0:
            raise ValueError("amount deve ser positivo")
        query = urlencode({"inputMint": input_mint, "outputMint": output_mint, "amount": amount})
        self.requests_made += 1
        raw = await get_json(
            self._client,
            f"{self._config.base_url}/order?{query}",
            provider=PROVIDER,
            limiter=self._limiter,
        )
        return parse_order(input_mint, output_mint, amount, raw)

"""Cotação SOL/BRL: Binance (par SOLBRL) com CoinGecko de reserva (ADR 0004).

- A cotação fica em cache pelo tempo configurado (padrão 60s).
- Se as duas fontes falharem, lança `ProviderError`. O agendador grava o
  snapshot mesmo assim, com `sol_brl_rate` NULL: os valores em SOL continuam
  válidos e o BRL pode ser reconstituído depois.
- Valores absurdos (zero, negativos) são recusados.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from decimal import Decimal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from botsolana.core.config import SolBrlConfig
from botsolana.core.logging import get_logger
from botsolana.core.money import MoneyError, to_decimal
from botsolana.providers.http import ProviderError, get_json

log = get_logger(__name__)


class _BinanceTicker(BaseModel):
    model_config = ConfigDict(extra="ignore")
    symbol: str
    price: str


def _positive(value: object, source: str) -> Decimal:
    try:
        rate = to_decimal(value)
    except MoneyError as exc:
        raise ProviderError(f"{source}: cotação inválida") from exc
    if rate <= 0:
        raise ProviderError(f"{source}: cotação não positiva")
    return rate


def parse_binance(raw: object) -> Decimal:
    try:
        ticker = _BinanceTicker.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("binance: resposta inesperada") from exc
    if ticker.symbol != "SOLBRL":
        raise ProviderError(f"binance: par inesperado {ticker.symbol}")
    return _positive(ticker.price, "binance")


def parse_coingecko(raw: object) -> Decimal:
    if not isinstance(raw, dict):
        raise ProviderError("coingecko: resposta inesperada")
    solana = raw.get("solana")
    if not isinstance(solana, dict) or "brl" not in solana:
        raise ProviderError("coingecko: cotação ausente")
    return _positive(solana["brl"], "coingecko")


class SolBrlRate:
    def __init__(
        self,
        config: SolBrlConfig,
        client: httpx.AsyncClient,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._client = client
        self._monotonic = monotonic
        self._cached: Decimal | None = None
        self._cached_at = 0.0

    async def sol_brl(self) -> Decimal:
        now = self._monotonic()
        if self._cached is not None and now - self._cached_at < self._config.cache_seconds:
            return self._cached

        sources = (
            ("binance", self._config.binance_url, parse_binance),
            ("coingecko", self._config.coingecko_url, parse_coingecko),
        )
        errors: list[str] = []
        for name, url, parse in sources:
            try:
                rate = parse(await get_json(self._client, url, provider=name))
            except ProviderError as exc:
                errors.append(str(exc))
                log.warning("sol_brl_source_failed", source=name, error=str(exc))
                continue
            self._cached, self._cached_at = rate, now
            return rate
        raise ProviderError("sem cotação SOL/BRL: " + "; ".join(errors))

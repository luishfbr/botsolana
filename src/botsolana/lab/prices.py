"""Cotação SOL/USD do laboratório: Binance (SOLUSDT) com CoinGecko de reserva.

Os filtros do padre são em dólar (volume, market cap). Mesmo padrão de
`providers/exchange_rate.py`: valores validados, `Decimal`, falha vira `ProviderError`.
"""

from __future__ import annotations

from decimal import Decimal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from botsolana.core.logging import get_logger
from botsolana.lab.config import SolUsdConfig
from botsolana.providers.exchange_rate import _positive
from botsolana.providers.http import ProviderError, get_json

log = get_logger(__name__)


class _BinanceTicker(BaseModel):
    model_config = ConfigDict(extra="ignore")
    symbol: str
    price: str


def parse_binance_usd(raw: object) -> Decimal:
    try:
        ticker = _BinanceTicker.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("binance: resposta inesperada") from exc
    if ticker.symbol != "SOLUSDT":
        raise ProviderError(f"binance: par inesperado {ticker.symbol}")
    return _positive(ticker.price, "binance")


def parse_coingecko_usd(raw: object) -> Decimal:
    if not isinstance(raw, dict):
        raise ProviderError("coingecko: resposta inesperada")
    solana = raw.get("solana")
    if not isinstance(solana, dict) or "usd" not in solana:
        raise ProviderError("coingecko: cotação ausente")
    return _positive(solana["usd"], "coingecko")


async def fetch_sol_usd(config: SolUsdConfig, client: httpx.AsyncClient) -> Decimal:
    errors: list[str] = []
    sources = (
        ("binance", config.binance_url, parse_binance_usd),
        ("coingecko", config.coingecko_url, parse_coingecko_usd),
    )
    for name, url, parse in sources:
        try:
            return parse(await get_json(client, url, provider=name))
        except ProviderError as exc:
            errors.append(str(exc))
            log.warning("sol_usd_source_failed", source=name, error=str(exc))
    raise ProviderError("sem cotação SOL/USD: " + "; ".join(errors))

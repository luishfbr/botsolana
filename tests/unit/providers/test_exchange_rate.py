from decimal import Decimal

import httpx
import pytest

from botsolana.core.config import SolBrlConfig
from botsolana.providers.exchange_rate import SolBrlRate, parse_binance, parse_coingecko
from botsolana.providers.http import ProviderError, build_client

CONFIG = SolBrlConfig(
    binance_url="https://api.binance.com/api/v3/ticker/price?symbol=SOLBRL",
    coingecko_url="https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=brl",
    cache_seconds=60,
    timeout_seconds=5,
)


def test_parsers() -> None:
    assert parse_binance({"symbol": "SOLBRL", "price": "850.12000000"}) == Decimal("850.12")
    assert parse_coingecko({"solana": {"brl": Decimal("849.5")}}) == Decimal("849.5")


@pytest.mark.parametrize(
    "raw",
    [
        {"symbol": "SOLUSDT", "price": "150"},
        {"symbol": "SOLBRL", "price": "0"},
        {"symbol": "SOLBRL", "price": "abc"},
        {"code": -1121, "msg": "Invalid symbol."},
    ],
)
def test_binance_rejects_bad_quotes(raw: object) -> None:
    with pytest.raises(ProviderError):
        parse_binance(raw)


async def test_falls_back_to_coingecko_and_caches() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.binance.com":
            return httpx.Response(451)  # bloqueio regional, por exemplo
        return httpx.Response(200, json={"solana": {"brl": 851}})

    clock = [0.0]
    async with build_client(5, transport=httpx.MockTransport(handler)) as http:
        rates = SolBrlRate(CONFIG, http, monotonic=lambda: clock[0])
        assert await rates.sol_brl() == Decimal(851)
        clock[0] = 30
        assert await rates.sol_brl() == Decimal(851)  # do cache
        assert calls == ["api.binance.com", "api.coingecko.com"]
        clock[0] = 61
        await rates.sol_brl()
    assert len(calls) == 4


async def test_both_sources_down() -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(404))
    async with build_client(5, transport=transport) as http:
        with pytest.raises(ProviderError, match="sem cotação"):
            await SolBrlRate(CONFIG, http).sol_brl()

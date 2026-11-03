import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from botsolana.core.config import load_config
from botsolana.providers.http import ProviderResponseError, RateLimiter, build_client
from botsolana.providers.jupiter import JupiterClient, parse_order

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml")
JUPITER = CONFIG.providers.jupiter
# Cotação real do Jupiter (22/10/2026): 0,019 SOL em SpaceXSI, sem `taker`.
FIXTURE = Path(__file__).parent / "fixtures" / "jupiter_order_buy.json"
WSOL = "So11111111111111111111111111111111111111112"
MINT = "H1vPVJTpwWDjzGznqTjQotfLYvoSG6moCzNUegPYpump"
AMOUNT = 19_000_000


def _raw(**over: Any) -> dict[str, Any]:
    # Como `get_json` entrega: números com casa decimal viram Decimal.
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"), parse_float=Decimal)
    data.update(over)
    return data


def test_parses_real_quote() -> None:
    quote = parse_order(WSOL, MINT, AMOUNT, _raw())

    assert (quote.input_mint, quote.output_mint) == (WSOL, MINT)
    assert (quote.in_amount, quote.out_amount) == (AMOUNT, 1_033_720_573_644)
    assert (quote.fee_bps, quote.router) == (10, "metis")
    assert quote.route == (
        {
            "dex": "Pump.fun Amm",
            "pool": "9aG8xAQZs7aQGB1ackfxLPCm61MiXDB5JWMJkSzxPpGF",
            "percent": 100,
        },
    )


def test_price_impact_becomes_positive_loss_percent() -> None:
    # O Jupiter manda fração negativa para perda: -0,0101... = 1,01...% de perda.
    quote = parse_order(WSOL, MINT, AMOUNT, _raw())
    assert quote.price_impact_pct == Decimal("1.0127906629182231")
    favorable = parse_order(WSOL, MINT, AMOUNT, _raw(priceImpactPct="0.002"))
    assert favorable.price_impact_pct == Decimal("-0.2")


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"errorCode": 1, "errorMessage": "No routes found"}, "sem rota"),
        ({"outAmount": "0"}, "sem rota"),
        ({"routePlan": []}, "sem rota"),
        ({"inAmount": "1"}, "outro par ou valor"),
        ({"outputMint": WSOL}, "outro par ou valor"),
        ({"outAmount": "-5"}, "cotação inválida"),
        ({"priceImpactPct": "abc"}, "cotação inválida"),
        ({"inputMint": "not-a-mint"}, "cotação inválida"),
    ],
)
def test_unusable_quotes_fail_only_this_request(over: dict[str, Any], message: str) -> None:
    with pytest.raises(ProviderResponseError, match=message):
        parse_order(WSOL, MINT, AMOUNT, _raw(**over))


@pytest.mark.parametrize("raw", [{"error": "Invalid outputMint"}, [], None])
def test_error_bodies_are_request_errors(raw: object) -> None:
    with pytest.raises(ProviderResponseError):
        parse_order(WSOL, MINT, AMOUNT, raw)


def _client(handler: Any) -> tuple[JupiterClient, httpx.AsyncClient]:
    http = build_client(5, transport=httpx.MockTransport(handler))
    return JupiterClient(JUPITER, http, RateLimiter(600)), http


async def test_requests_order_without_taker() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=FIXTURE.read_bytes())

    client, http = _client(handler)
    async with http:
        quote = await client.quote(WSOL, MINT, AMOUNT)

    [request] = requests
    url = urlsplit(str(request.url))
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{JUPITER.base_url}/order"
    assert parse_qs(url.query) == {
        "inputMint": [WSOL],
        "outputMint": [MINT],
        "amount": [str(AMOUNT)],
    }
    assert "x-api-key" not in request.headers
    assert quote.out_amount == 1_033_720_573_644
    assert client.requests_made == 1


async def test_invalid_mint_is_a_request_error() -> None:
    def handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "Invalid outputMint"})

    client, http = _client(handler)
    async with http:
        with pytest.raises(ProviderResponseError, match="HTTP 400"):
            await client.quote(WSOL, MINT, AMOUNT)


async def test_rejects_non_positive_amount() -> None:
    client, http = _client(lambda _r: httpx.Response(500))
    async with http:
        with pytest.raises(ValueError, match="positivo"):
            await client.quote(WSOL, MINT, 0)
    assert client.requests_made == 0

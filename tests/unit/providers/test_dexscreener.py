import json
from decimal import Decimal
from typing import Any

import httpx
import pytest

from botsolana.core.config import DexScreenerConfig
from botsolana.providers.dexscreener import WSOL_MINT, DexScreenerClient, select_pairs
from botsolana.providers.http import RateLimiter, build_client

MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
POOL_A = "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj"
POOL_B = "58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def _pair(
    pool: str,
    liquidity_usd: str,
    quote: str = WSOL_MINT,
    pool_sol: str | None = None,
    **over: Any,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "chainId": "solana",
        "dexId": "pumpswap",
        "pairAddress": pool,
        "baseToken": {"address": MINT, "name": "Meme", "symbol": "MEME"},
        "quoteToken": {"address": quote, "symbol": "SOL"},
        "priceNative": "0.0000020",
        "priceUsd": "0.0003000",  # => 1 SOL = 150 USD
        "liquidity": {
            "usd": Decimal(liquidity_usd),
            # Por padrão, pool equilibrado: metade do valor em SOL (1 SOL = 150 USD).
            "quote": Decimal(pool_sol) if pool_sol else Decimal(liquidity_usd) / 300,
        },
        "volume": {"m5": Decimal("150"), "h1": Decimal("1500"), "h24": Decimal("15000")},
        "marketCap": Decimal("300000"),
    }
    data.update(over)
    return data


def test_converts_usd_values_to_sol_with_pair_rate() -> None:
    snap = select_pairs([_pair(POOL_A, "30000")], [MINT])[MINT]
    assert snap.price_sol == Decimal("0.0000020")
    assert snap.liquidity_sol == Decimal("200")
    assert snap.pool_sol == Decimal("100")
    assert snap.market_cap_sol == Decimal("2000")
    assert (snap.volume_5m_sol, snap.volume_1h_sol, snap.volume_24h_sol) == (
        Decimal(1),
        Decimal(10),
        Decimal(100),
    )
    assert (snap.name, snap.symbol, snap.pair_address) == ("Meme", "MEME", POOL_A)


def test_picks_deepest_sol_pair_and_ignores_others() -> None:
    raw = [
        _pair(POOL_A, "3000"),
        _pair(POOL_B, "30000"),
        _pair(POOL_A, "900000", quote=USDC),  # par em USDC: ignorado
        _pair(POOL_A, "900000", chainId="base"),  # outra rede: ignorado
        {"chainId": "solana", "garbage": True},  # inválido: ignorado
    ]
    snap = select_pairs(raw, [MINT])[MINT]
    assert snap.pair_address == POOL_B


def test_dead_token_shows_provider_liquidity_but_almost_no_sol() -> None:
    """Caso real (Gemini, 21/10): ~US$ 1.900 de "liquidez" e 0,27 SOL no pool."""
    snap = select_pairs([_pair(POOL_A, "1916.8", pool_sol="0.2676")], [MINT])[MINT]
    assert snap.liquidity_sol is not None
    assert snap.liquidity_sol > 10
    assert snap.pool_sol == Decimal("0.2676")


def test_pair_choice_follows_sol_in_the_pool() -> None:
    raw = [
        _pair(POOL_A, "90000", pool_sol="0.5"),  # liquidez inflada pelo próprio token
        _pair(POOL_B, "30000", pool_sol="100"),
    ]
    assert select_pairs(raw, [MINT])[MINT].pair_address == POOL_B


def test_missing_quote_gives_none_pool_sol() -> None:
    pair = _pair(POOL_A, "3000")
    pair["liquidity"] = {"usd": Decimal("3000")}
    assert select_pairs([pair], [MINT])[MINT].pool_sol is None


def test_unrequested_tokens_and_bad_payloads() -> None:
    assert select_pairs([_pair(POOL_A, "1")], ["So11111111111111111111111111111111111111112"]) == {}
    assert select_pairs({"error": "x"}, [MINT]) == {}


def test_missing_prices_give_none_values() -> None:
    snap = select_pairs([_pair(POOL_A, "100", priceUsd=None)], [MINT])[MINT]
    assert snap.liquidity_sol is None
    assert snap.price_sol == Decimal("0.0000020")


async def test_client_requests_batch_url() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, text=json.dumps([], default=str))

    config = DexScreenerConfig(
        base_url="https://api.dexscreener.com",
        max_requests_per_minute=300,
        batch_size=2,
        timeout_seconds=5,
    )
    async with build_client(5, transport=httpx.MockTransport(handler)) as http:
        client = DexScreenerClient(config, http, RateLimiter(6000))
        assert await client.fetch([MINT, POOL_A]) == {}
        with pytest.raises(ValueError, match="no máximo 2"):
            await client.fetch([MINT, POOL_A, POOL_B])
    assert seen == [f"https://api.dexscreener.com/tokens/v1/solana/{MINT},{POOL_A}"]

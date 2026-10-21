"""Dados de mercado via API pública do DexScreener (ADR 0004).

Endpoint: GET {base}/tokens/v1/solana/{mint1,mint2,...}  (até 30 tokens)

A API devolve valores em USD (liquidez, volume, market cap). Como o sistema grava
em SOL, a conversão usa a taxa implícita do próprio par: SOL/USD = priceUsd / priceNative,
válida porque só aceitamos pares cotados em SOL (wSOL). Pares em outras moedas
são ignorados.

`liquidity.usd` soma os dois lados do pool, com o token valendo o preço do
próprio pool: num token morto, quase todo o supply está no pool e a "liquidez"
fica perto do market cap (~18 SOL), com menos de 1 SOL de verdade. Por isso
gravamos também `liquidity.quote` (SOL no pool), e é ele que escolhe o par e
alimenta o filtro do screener (ADR 0016).
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from botsolana.core.config import DexScreenerConfig
from botsolana.core.logging import get_logger
from botsolana.core.solana import SolanaAddress
from botsolana.providers.base import MarketSnapshot
from botsolana.providers.http import RateLimiter, get_json

log = get_logger(__name__)

WSOL_MINT = "So11111111111111111111111111111111111111112"
PROVIDER = "dexscreener"


class _Token(BaseModel):
    model_config = ConfigDict(extra="ignore")
    address: str
    name: str | None = None
    symbol: str | None = None


class _Liquidity(BaseModel):
    model_config = ConfigDict(extra="ignore")
    usd: Decimal | None = None
    quote: Decimal | None = None  # quantidade do token cotado; aqui, SOL


class _Volume(BaseModel):
    model_config = ConfigDict(extra="ignore")
    m5: Decimal | None = None
    h1: Decimal | None = None
    h24: Decimal | None = None


class _Pair(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    chain_id: str = Field(alias="chainId")
    dex_id: str = Field(alias="dexId", max_length=50)
    pair_address: SolanaAddress = Field(alias="pairAddress")
    base_token: _Token = Field(alias="baseToken")
    quote_token: _Token = Field(alias="quoteToken")
    price_native: Decimal | None = Field(default=None, alias="priceNative")
    price_usd: Decimal | None = Field(default=None, alias="priceUsd")
    liquidity: _Liquidity | None = None
    volume: _Volume | None = None
    market_cap: Decimal | None = Field(default=None, alias="marketCap")


def _to_sol(usd: Decimal | None, sol_usd: Decimal | None) -> Decimal | None:
    if usd is None or sol_usd is None or sol_usd <= 0:
        return None
    return usd / sol_usd


def _truncate(text: str | None, limit: int) -> str | None:
    return None if text is None else text[:limit]


def to_snapshot(pair: _Pair) -> MarketSnapshot:
    sol_usd = None
    if pair.price_native and pair.price_usd and pair.price_native > 0:
        sol_usd = pair.price_usd / pair.price_native
    liquidity_usd = pair.liquidity.usd if pair.liquidity else None
    volume = pair.volume or _Volume()
    return MarketSnapshot(
        mint=pair.base_token.address,
        pair_address=pair.pair_address,
        dex_id=pair.dex_id,
        name=_truncate(pair.base_token.name, 200),
        symbol=_truncate(pair.base_token.symbol, 50),
        price_sol=pair.price_native,
        liquidity_sol=_to_sol(liquidity_usd, sol_usd),
        pool_sol=pair.liquidity.quote if pair.liquidity else None,
        market_cap_sol=_to_sol(pair.market_cap, sol_usd),
        volume_5m_sol=_to_sol(volume.m5, sol_usd),
        volume_1h_sol=_to_sol(volume.h1, sol_usd),
        volume_24h_sol=_to_sol(volume.h24, sol_usd),
    )


def _depth(snapshot: MarketSnapshot) -> tuple[Decimal, Decimal]:
    """SOL no pool primeiro; a liquidez do provedor só desempata."""
    return (snapshot.pool_sol or Decimal(0), snapshot.liquidity_sol or Decimal(0))


def select_pairs(raw: object, requested: Sequence[str]) -> dict[str, MarketSnapshot]:
    """Escolhe, para cada token pedido, o par com mais SOL no pool."""
    if not isinstance(raw, list):
        log.warning("dexscreener_unexpected_payload", type=type(raw).__name__)
        return {}
    wanted = set(requested)
    best: dict[str, MarketSnapshot] = {}
    for item in raw:
        try:
            pair = _Pair.model_validate(item)
        except ValidationError as exc:
            log.warning(
                "dexscreener_invalid_pair",
                errors=exc.errors(include_url=False, include_input=False),
            )
            continue
        mint = pair.base_token.address
        if pair.chain_id != "solana" or mint not in wanted or pair.quote_token.address != WSOL_MINT:
            continue
        try:
            snapshot = to_snapshot(pair)
        except ValidationError:
            log.warning("dexscreener_invalid_snapshot", mint=mint)
            continue
        current = best.get(mint)
        if current is None or _depth(snapshot) > _depth(current):
            best[mint] = snapshot
    return best


class DexScreenerClient:
    def __init__(
        self,
        config: DexScreenerConfig,
        client: httpx.AsyncClient,
        limiter: RateLimiter | None = None,
    ) -> None:
        self._config = config
        self._client = client
        self._limiter = limiter or RateLimiter(config.max_requests_per_minute)
        self.max_batch = config.batch_size

    async def fetch(self, mints: Sequence[str]) -> dict[str, MarketSnapshot]:
        if not mints:
            return {}
        if len(mints) > self.max_batch:
            raise ValueError(f"no máximo {self.max_batch} tokens por chamada")
        url = f"{self._config.base_url}/tokens/v1/solana/{','.join(mints)}"
        raw = await get_json(self._client, url, provider=PROVIDER, limiter=self._limiter)
        return select_pairs(raw, mints)

"""Dados on-chain via RPC da Helius (ADR 0004 e ADR 0006).

Chamadas e custo no plano gratuito:
- `getAccountInfo` do mint (jsonParsed): supply, casas decimais e autoridades — RPC.
- `getTokenLargestAccounts`: as 20 maiores contas de token do mint — RPC.
- `getMultipleAccounts` (jsonParsed): dono de cada conta de token, até 100 por chamada — RPC.
- `getTokenAccounts` (DAS): todas as contas, paginado, para contar holders — DAS por página.

A chave de API vai na query string (exigência da Helius). Por isso a URL nunca é
registrada em log nem em mensagens de erro (ver `post_json`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from botsolana.core.config import HeliusConfig
from botsolana.core.logging import get_logger
from botsolana.core.solana import SolanaAddress
from botsolana.providers.base import MintInfo, TokenAccountBalance
from botsolana.providers.http import ProviderError, RateLimiter, post_json

log = get_logger(__name__)

PROVIDER = "helius"
MAX_ACCOUNTS_PER_CALL = 100


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _MintParsedInfo(_Loose):
    decimals: int
    supply: int
    mint_authority: SolanaAddress | None = Field(alias="mintAuthority")
    freeze_authority: SolanaAddress | None = Field(alias="freezeAuthority")


class _TokenAccountParsedInfo(_Loose):
    owner: SolanaAddress
    mint: SolanaAddress


class _LargestAccount(_Loose):
    address: SolanaAddress
    amount: int = Field(ge=0)


class _DasTokenAccount(_Loose):
    owner: SolanaAddress
    amount: int = Field(ge=0)


class _DasPage(_Loose):
    token_accounts: list[_DasTokenAccount]


def _parsed_info(account: Any, expected_type: str) -> Any:
    """`data.parsed.info` de uma conta jsonParsed, ou `None` se o formato não bater."""
    if not isinstance(account, dict):
        return None
    data = account.get("data")
    if not isinstance(data, dict):
        return None
    parsed = data.get("parsed")
    if not isinstance(parsed, dict) or parsed.get("type") != expected_type:
        return None
    return parsed.get("info")


def parse_mint_info(mint: str, result: Any) -> MintInfo | None:
    value = result.get("value") if isinstance(result, dict) else None
    info = _parsed_info(value, "mint")
    if info is None:
        log.warning("helius_mint_not_found", mint=mint)
        return None
    try:
        parsed = _MintParsedInfo.model_validate(info)
    except ValidationError as exc:
        log.warning("helius_invalid_mint", mint=mint, errors=exc.errors(include_input=False))
        return None
    return MintInfo(
        mint=mint,
        decimals=parsed.decimals,
        supply=parsed.supply,
        mint_authority=parsed.mint_authority,
        freeze_authority=parsed.freeze_authority,
    )


def parse_largest_accounts(mint: str, result: Any) -> list[TokenAccountBalance]:
    value = result.get("value") if isinstance(result, dict) else None
    if not isinstance(value, list):
        log.warning("helius_unexpected_payload", method="getTokenLargestAccounts", mint=mint)
        return []
    balances: list[TokenAccountBalance] = []
    for item in value:
        try:
            account = _LargestAccount.model_validate(item)
        except ValidationError:
            log.warning("helius_invalid_largest_account", mint=mint)
            continue
        balances.append(TokenAccountBalance(address=account.address, amount=account.amount))
    return balances


def parse_owners(accounts: Sequence[str], result: Any) -> dict[str, str]:
    value = result.get("value") if isinstance(result, dict) else None
    if not isinstance(value, list) or len(value) != len(accounts):
        log.warning("helius_unexpected_payload", method="getMultipleAccounts")
        return {}
    owners: dict[str, str] = {}
    for address, account in zip(accounts, value, strict=True):
        info = _parsed_info(account, "account")
        if info is None:
            continue
        try:
            owners[address] = _TokenAccountParsedInfo.model_validate(info).owner
        except ValidationError:
            log.warning("helius_invalid_token_account", account=address)
    return owners


class HeliusClient:
    """Implementa `OnchainSource`."""

    def __init__(
        self,
        config: HeliusConfig,
        api_key: SecretStr,
        client: httpx.AsyncClient,
        limiter: RateLimiter | None = None,
    ) -> None:
        self._config = config
        self._url = f"{config.rpc_url}?api-key={api_key.get_secret_value()}"
        self._client = client
        self._limiter = limiter or RateLimiter(config.max_requests_per_minute)
        self.credits_spent = 0
        self.requests_made = 0

    async def _call(self, method: str, params: Any, *, credits: int) -> Any:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        # O crédito é cobrado mesmo quando a resposta vem com erro.
        self.credits_spent += credits
        self.requests_made += 1
        response = await post_json(
            self._client, self._url, body, provider=PROVIDER, limiter=self._limiter
        )
        if not isinstance(response, dict):
            raise ProviderError(f"{PROVIDER}: resposta JSON-RPC inválida em {method}")
        if "error" in response:
            error = response["error"]
            code = error.get("code") if isinstance(error, dict) else None
            raise ProviderError(f"{PROVIDER}: erro JSON-RPC {code} em {method}")
        return response.get("result")

    async def mint_info(self, mint: str) -> MintInfo | None:
        result = await self._call(
            "getAccountInfo",
            [mint, {"encoding": "jsonParsed", "commitment": "confirmed"}],
            credits=self._config.rpc_credits,
        )
        return parse_mint_info(mint, result)

    async def largest_accounts(self, mint: str) -> list[TokenAccountBalance]:
        result = await self._call(
            "getTokenLargestAccounts",
            [mint, {"commitment": "confirmed"}],
            credits=self._config.rpc_credits,
        )
        return parse_largest_accounts(mint, result)

    async def owners(self, accounts: Sequence[str]) -> dict[str, str]:
        owners: dict[str, str] = {}
        for start in range(0, len(accounts), MAX_ACCOUNTS_PER_CALL):
            chunk = list(accounts[start : start + MAX_ACCOUNTS_PER_CALL])
            result = await self._call(
                "getMultipleAccounts",
                [chunk, {"encoding": "jsonParsed", "commitment": "confirmed"}],
                credits=self._config.rpc_credits,
            )
            owners.update(parse_owners(chunk, result))
        return owners

    async def holder_count(self, mint: str) -> int | None:
        """Donos distintos com saldo > 0; `None` se passar do limite de páginas."""
        holders: set[str] = set()
        size = self._config.holder_count_page_size
        for page in range(1, self._config.holder_count_max_pages + 1):
            result = await self._call(
                "getTokenAccounts",
                {"mint": mint, "page": page, "limit": size},
                credits=self._config.das_credits,
            )
            try:
                accounts = _DasPage.model_validate(result).token_accounts
            except ValidationError:
                log.warning("helius_unexpected_payload", method="getTokenAccounts", mint=mint)
                return None
            holders.update(a.owner for a in accounts if a.amount > 0)
            if len(accounts) < size:
                return len(holders)
        log.info("holder_count_truncated", mint=mint, max_pages=self._config.holder_count_max_pages)
        return None

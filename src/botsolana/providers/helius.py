"""Dados on-chain via RPC da Helius (ADR 0004 e ADR 0006).

Chamadas e custo no plano gratuito:
- `getAccountInfo` do mint (jsonParsed): supply, casas decimais e autoridades — RPC.
- `getTokenLargestAccounts`: as 20 maiores contas de token do mint — RPC.
- `getMultipleAccounts` (jsonParsed): dono de cada conta de token, até 100 por chamada — RPC.
- `getTokenAccounts` (DAS): todas as contas, paginado, para contar holders — DAS por página.
- `getSignaturesForAddress` e `getTransaction` (jsonParsed): histórico da carteira de
  teste, lido pelo endereço público (ADR 0008) — RPC.

A chave de API vai na query string (exigência da Helius). Por isso a URL nunca é
registrada em log nem em mensagens de erro (ver `post_json`).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from botsolana.core.config import HeliusConfig
from botsolana.core.logging import get_logger
from botsolana.core.money import lamports_to_sol
from botsolana.core.solana import SolanaAddress, TxSignature
from botsolana.providers.base import (
    MintInfo,
    SignatureInfo,
    TokenAccountBalance,
    TokenDelta,
    WalletTransactionData,
)
from botsolana.providers.http import (
    ProviderError,
    ProviderResponseError,
    RateLimiter,
    post_json,
)

log = get_logger(__name__)

PROVIDER = "helius"
# Erros JSON-RPC causados pelo próprio pedido, não pelo provedor (ADR 0009):
# pedido inválido (ex.: mint com contas demais, como o USDC), parâmetros inválidos e
# conta fora dos índices secundários. Qualquer outro código (limite de taxa -32429,
# erro interno) continua como falha do provedor.
REQUEST_ERROR_CODES = frozenset({-32600, -32602, -32010})
_ERROR_MESSAGE_CHARS = 200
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


class _Signature(_Loose):
    signature: TxSignature
    slot: int = Field(ge=0)
    block_time: int | None = Field(default=None, alias="blockTime")


class _AccountKey(_Loose):
    pubkey: SolanaAddress


class _UiTokenAmount(_Loose):
    amount: int = Field(ge=0)
    decimals: int = Field(ge=0, le=255)


class _TokenBalance(_Loose):
    mint: SolanaAddress
    owner: SolanaAddress | None = None
    ui_token_amount: _UiTokenAmount = Field(alias="uiTokenAmount")


class _TxMeta(_Loose):
    err: Any = None
    fee: int = Field(ge=0)
    pre_balances: list[int] = Field(alias="preBalances")
    post_balances: list[int] = Field(alias="postBalances")
    pre_token_balances: list[_TokenBalance] = Field(default_factory=list, alias="preTokenBalances")
    post_token_balances: list[_TokenBalance] = Field(
        default_factory=list, alias="postTokenBalances"
    )


class _TxMessage(_Loose):
    account_keys: list[_AccountKey] = Field(alias="accountKeys", min_length=1)


class _TxBody(_Loose):
    message: _TxMessage


class _Transaction(_Loose):
    slot: int = Field(ge=0)
    block_time: int | None = Field(default=None, alias="blockTime")
    meta: _TxMeta
    transaction: _TxBody


def _utc(timestamp: int | None) -> datetime | None:
    return None if timestamp is None else datetime.fromtimestamp(timestamp, tz=UTC)


def parse_signatures(result: Any) -> list[SignatureInfo]:
    if not isinstance(result, list):
        raise ProviderError(f"{PROVIDER}: resposta inesperada em getSignaturesForAddress")
    signatures: list[SignatureInfo] = []
    for item in result:
        try:
            parsed = _Signature.model_validate(item)
        except ValidationError:
            # Pular uma assinatura deixaria um buraco silencioso no histórico.
            raise ProviderError(f"{PROVIDER}: assinatura inválida no histórico") from None
        signatures.append(
            SignatureInfo(
                signature=parsed.signature, slot=parsed.slot, block_time=_utc(parsed.block_time)
            )
        )
    return signatures


def _token_deltas(meta: _TxMeta, wallet: str) -> tuple[TokenDelta, ...]:
    """Soma, por mint, a variação das contas de token cujo dono é a carteira."""
    raw: dict[str, int] = {}
    decimals: dict[str, int] = {}
    for sign, balances in ((-1, meta.pre_token_balances), (1, meta.post_token_balances)):
        for balance in balances:
            if balance.owner != wallet:
                continue
            raw[balance.mint] = raw.get(balance.mint, 0) + sign * balance.ui_token_amount.amount
            decimals[balance.mint] = balance.ui_token_amount.decimals
    return tuple(
        TokenDelta(mint=mint, delta=Decimal(amount).scaleb(-decimals[mint]))
        for mint, amount in sorted(raw.items())
        if amount != 0
    )


def parse_wallet_transaction(
    signature: str, wallet: str, result: Any
) -> WalletTransactionData | None:
    """Efeito da transação na carteira; `None` se ela não existir (ainda) no nó."""
    if result is None:
        return None
    try:
        tx = _Transaction.model_validate(result)
    except ValidationError as exc:
        log.warning(
            "helius_invalid_transaction",
            signature=signature,
            errors=exc.errors(include_input=False),
        )
        raise ProviderError(f"{PROVIDER}: transação em formato inesperado") from None
    keys = [key.pubkey for key in tx.transaction.message.account_keys]
    meta = tx.meta
    if not len(keys) == len(meta.pre_balances) == len(meta.post_balances):
        raise ProviderError(f"{PROVIDER}: saldos não batem com as contas da transação")
    block_time = _utc(tx.block_time)
    if block_time is None:
        raise ProviderError(f"{PROVIDER}: transação sem horário do bloco")
    sol_delta = Decimal(0)
    if wallet in keys:
        index = keys.index(wallet)
        sol_delta = lamports_to_sol(meta.post_balances[index] - meta.pre_balances[index])
    # A taxa é paga pela primeira conta (fee payer).
    fee_sol = lamports_to_sol(meta.fee) if keys[0] == wallet else Decimal(0)
    return WalletTransactionData(
        signature=signature,
        slot=tx.slot,
        block_time=block_time,
        succeeded=meta.err is None,
        fee_sol=fee_sol,
        sol_delta=sol_delta,
        token_deltas=_token_deltas(meta, wallet),
        raw=result,
    )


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
            message = error.get("message") if isinstance(error, dict) else None
            detail = f"{PROVIDER}: erro JSON-RPC {code} em {method}"
            if isinstance(message, str) and message:
                detail += f": {message[:_ERROR_MESSAGE_CHARS]}"
            if code in REQUEST_ERROR_CODES:
                raise ProviderResponseError(detail)
            raise ProviderError(detail)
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

    async def signatures(
        self, address: str, *, limit: int, before: str | None = None, until: str | None = None
    ) -> list[SignatureInfo]:
        """Assinaturas do endereço, da mais recente para a mais antiga."""
        options: dict[str, Any] = {"limit": limit, "commitment": "finalized"}
        if before is not None:
            options["before"] = before
        if until is not None:
            options["until"] = until
        result = await self._call(
            "getSignaturesForAddress", [address, options], credits=self._config.rpc_credits
        )
        return parse_signatures(result)

    async def wallet_transaction(self, signature: str, wallet: str) -> WalletTransactionData | None:
        result = await self._call(
            "getTransaction",
            [
                signature,
                {
                    "encoding": "jsonParsed",
                    "commitment": "finalized",
                    "maxSupportedTransactionVersion": 0,
                },
            ],
            credits=self._config.rpc_credits,
        )
        return parse_wallet_transaction(signature, wallet, result)

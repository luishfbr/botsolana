import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from botsolana.core.config import HeliusConfig
from botsolana.core.logging import configure_logging
from botsolana.providers.helius import HeliusClient, parse_mint_info, parse_owners
from botsolana.providers.http import ProviderError, RateLimiter, build_client, post_json

MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
AUTHORITY_ADDRESS = "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj"
ACCOUNT = "58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2"
OWNER = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
API_KEY = "super-secret-key"
CONFIG = HeliusConfig(
    rpc_url="https://rpc.example.test/",
    monthly_credits=1_000_000,
    credit_reserve_pct="10",  # type: ignore[arg-type]
    rpc_credits=1,
    das_credits=10,
    max_requests_per_minute=600,
    holder_count_page_size=2,
    holder_count_max_pages=3,
    timeout_seconds=5,
)


def _mint_result(**info: Any) -> dict[str, Any]:
    base = {"decimals": 6, "supply": "1000000000000000", "mintAuthority": None}
    base.update(info)
    base.setdefault("freezeAuthority", None)
    return {"value": {"data": {"parsed": {"type": "mint", "info": base}}}}


class Rpc:
    """Servidor JSON-RPC simulado: responde por método e guarda as requisições."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        result = self.responses[body["method"]]
        if callable(result):
            result = result(body["params"])
        if isinstance(result, dict) and "error" in result:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, **result})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})


def _client(rpc: Rpc) -> tuple[HeliusClient, httpx.AsyncClient]:
    http = build_client(5, transport=httpx.MockTransport(rpc))
    return HeliusClient(CONFIG, SecretStr(API_KEY), http, RateLimiter(600)), http


def test_parse_mint_info_revoked_and_active_authorities() -> None:
    revoked = parse_mint_info(MINT, _mint_result())
    assert revoked is not None
    assert (revoked.mint_authority, revoked.freeze_authority) == (None, None)
    assert revoked.supply == 10**15

    active = parse_mint_info(
        MINT, _mint_result(mintAuthority=AUTHORITY_ADDRESS, freezeAuthority=AUTHORITY_ADDRESS)
    )
    assert active is not None
    assert active.mint_authority == AUTHORITY_ADDRESS


@pytest.mark.parametrize(
    "result",
    [
        {"value": None},  # conta inexistente
        {"value": {"data": {"parsed": {"type": "account", "info": {}}}}},  # não é mint
        _mint_result(mintAuthority="not-base58!"),  # endereço inválido
        "garbage",
    ],
)
def test_parse_mint_info_rejects_unexpected(result: Any) -> None:
    assert parse_mint_info(MINT, result) is None


def test_parse_owners_skips_missing_accounts() -> None:
    account = {"data": {"parsed": {"type": "account", "info": {"owner": OWNER, "mint": MINT}}}}
    assert parse_owners([ACCOUNT, AUTHORITY_ADDRESS], {"value": [account, None]}) == {
        ACCOUNT: OWNER
    }
    assert parse_owners([ACCOUNT], {"value": []}) == {}  # tamanho não bate


async def test_calls_count_credits_and_parse_results() -> None:
    rpc = Rpc(
        {
            "getAccountInfo": _mint_result(),
            "getTokenLargestAccounts": {
                "value": [{"address": ACCOUNT, "amount": "123", "decimals": 6}]
            },
            "getMultipleAccounts": {
                "value": [
                    {
                        "data": {
                            "parsed": {"type": "account", "info": {"owner": OWNER, "mint": MINT}}
                        }
                    }
                ]
            },
        }
    )
    client, http = _client(rpc)
    async with http:
        assert (await client.mint_info(MINT)) is not None
        largest = await client.largest_accounts(MINT)
        owners = await client.owners([ACCOUNT])
    assert [(b.address, b.amount) for b in largest] == [(ACCOUNT, 123)]
    assert owners == {ACCOUNT: OWNER}
    assert client.credits_spent == 3
    assert client.requests_made == 3
    assert all(r.url.params["api-key"] == API_KEY for r in rpc.requests)


async def test_holder_count_paginates_and_counts_distinct_owners() -> None:
    pages = {
        1: [{"owner": OWNER, "amount": 5}, {"owner": OWNER, "amount": 1}],
        2: [
            {"owner": AUTHORITY_ADDRESS, "amount": 0}
        ],  # saldo zero não conta; página curta encerra
    }
    rpc = Rpc({"getTokenAccounts": lambda p: {"token_accounts": pages[p["page"]]}})
    client, http = _client(rpc)
    async with http:
        assert await client.holder_count(MINT) == 1
    assert client.credits_spent == 20
    assert client.requests_made == 2


async def test_holder_count_returns_none_past_page_limit() -> None:
    full = [{"owner": OWNER, "amount": 1}, {"owner": AUTHORITY_ADDRESS, "amount": 1}]
    rpc = Rpc({"getTokenAccounts": {"token_accounts": full}})
    client, http = _client(rpc)
    async with http:
        assert await client.holder_count(MINT) is None
    assert client.credits_spent == 30


async def test_rpc_error_raises_and_never_leaks_api_key(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(service="test", cache=False)
    rpc = Rpc({"getAccountInfo": {"error": {"code": -32429, "message": "rate limited"}}})
    client, http = _client(rpc)
    async with http:
        with pytest.raises(ProviderError, match="-32429") as exc:
            await client.mint_info(MINT)
    assert API_KEY not in str(exc.value)
    assert API_KEY not in capsys.readouterr().out


async def test_network_error_message_hides_url() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    async def no_sleep(_s: float) -> None:
        return None

    url = f"https://rpc.example.test/?api-key={API_KEY}"
    async with build_client(5, transport=httpx.MockTransport(fail)) as http:
        with pytest.raises(ProviderError) as exc:
            await post_json(http, url, {}, provider="helius", sleep=no_sleep)
    assert API_KEY not in str(exc.value)

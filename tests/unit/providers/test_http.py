from decimal import Decimal

import httpx
import pytest

from botsolana.providers.http import (
    MAX_RESPONSE_BYTES,
    ProviderError,
    ProviderResponseError,
    RateLimiter,
    build_client,
    get_json,
)

URL = "https://example.test/data"


class Recorder:
    def __init__(self) -> None:
        self.sleeps: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return build_client(5, transport=handler)


async def test_json_numbers_become_decimal() -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, text='{"price": 0.1}'))
    async with _client(transport) as client:
        data = await get_json(client, URL, provider="t")
    assert data == {"price": Decimal("0.1")}
    assert isinstance(data["price"], Decimal)


async def test_retries_on_429_respecting_retry_after() -> None:
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json={"ok": 1})]
    )
    rec = Recorder()
    async with _client(httpx.MockTransport(lambda _r: next(responses))) as client:
        data = await get_json(client, URL, provider="t", sleep=rec.sleep)
    assert data == {"ok": 1}
    assert rec.sleeps == [7.0]


async def test_retry_after_is_capped() -> None:
    responses = iter(
        [httpx.Response(503, headers={"Retry-After": "9999"}), httpx.Response(200, json={})]
    )
    rec = Recorder()
    async with _client(httpx.MockTransport(lambda _r: next(responses))) as client:
        await get_json(client, URL, provider="t", sleep=rec.sleep)
    assert rec.sleeps == [60.0]


async def test_client_errors_are_not_retried() -> None:
    calls = 0

    def handler(_r: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    async with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderError, match="HTTP 404"):
            await get_json(client, URL, provider="t", sleep=Recorder().sleep)
    assert calls == 1


@pytest.mark.parametrize("status", [400, 404, 422])
async def test_request_errors_are_isolated_not_retried(status: int) -> None:
    calls = 0

    def handler(_r: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status)

    async with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderResponseError, match=f"HTTP {status}"):
            await get_json(client, URL, provider="t", sleep=Recorder().sleep)
    assert calls == 1


@pytest.mark.parametrize("status", [401, 403])
async def test_blocked_access_is_a_provider_failure(status: int) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(status))
    async with _client(transport) as client:
        with pytest.raises(ProviderError) as exc:
            await get_json(client, URL, provider="t", sleep=Recorder().sleep)
    assert not isinstance(exc.value, ProviderResponseError)


async def test_network_errors_retry_then_fail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    rec = Recorder()
    async with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderError, match="ConnectError"):
            await get_json(client, URL, provider="t", sleep=rec.sleep, rng=lambda: 0.5)
    assert rec.sleeps == [1.0, 2.0]


async def test_rejects_oversized_and_invalid_responses() -> None:
    big = httpx.Response(200, content=b"[" + b"1," * (MAX_RESPONSE_BYTES // 2) + b"1]")
    async with _client(httpx.MockTransport(lambda _r: big)) as client:
        with pytest.raises(ProviderError, match="grande demais"):
            await get_json(client, URL, provider="t")
    async with _client(httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>"))) as c:
        with pytest.raises(ProviderError, match="JSON"):
            await get_json(c, URL, provider="t")


async def test_plain_http_is_refused() -> None:
    async with _client(httpx.MockTransport(lambda _r: httpx.Response(200, json={}))) as client:
        with pytest.raises(ProviderError, match="https"):
            await get_json(client, "http://example.test", provider="t")


async def test_redirects_are_not_followed() -> None:
    redirect = httpx.Response(302, headers={"Location": "https://evil.test/"})
    async with _client(httpx.MockTransport(lambda _r: redirect)) as client:
        with pytest.raises(ProviderError, match="HTTP 302"):
            await get_json(client, URL, provider="t")


async def test_rate_limiter_spaces_calls() -> None:
    clock = [100.0]
    rec = Recorder()

    async def sleep(seconds: float) -> None:
        rec.sleeps.append(seconds)
        clock[0] += seconds

    limiter = RateLimiter(60, sleep=sleep, monotonic=lambda: clock[0])
    for _ in range(3):
        await limiter.acquire()
    assert rec.sleeps == [1.0, 1.0]

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from typing import Any

import pytest
from websockets.asyncio.server import ServerConnection, serve

from botsolana.core.config import PumpPortalConfig
from botsolana.providers.base import MigrationEvent
from botsolana.providers.pumpportal import (
    SUBSCRIBE_MESSAGE,
    PumpPortalMigrationStream,
    backoff_delay,
    parse_message,
)

MINT_A = "So11111111111111111111111111111111111111112"
MINT_B = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SIG = "5" * 88


def _event(mint: str, **extra: Any) -> str:
    return json.dumps({"mint": mint, "signature": SIG, "pool": "pump-amm", **extra})


# ----------------------------------------------------------------- parse_message


def test_parses_migration_and_ignores_extra_fields() -> None:
    event = parse_message(_event(MINT_A, txType="migrate", unknown=1))
    assert event == MigrationEvent(mint=MINT_A, signature=SIG, pool="pump-amm")


@pytest.mark.parametrize(
    "raw",
    [
        json.dumps({"message": "Successfully subscribed to keys."}),  # confirmação
        "not json",
        json.dumps([1, 2, 3]),
        json.dumps({"mint": "invalid mint!"}),
        json.dumps({"mint": MINT_A, "pool": "x" * 51}),
        b"\x00\x01",
    ],
)
def test_non_events_and_invalid_messages_are_dropped(raw: str | bytes) -> None:
    assert parse_message(raw) is None


# ----------------------------------------------------------------- backoff


def test_backoff_grows_and_is_capped() -> None:
    def full() -> float:
        return 1.0

    assert [backoff_delay(a, 1, 60, full) for a in range(8)] == [1, 2, 4, 8, 16, 32, 60, 60]


def test_backoff_never_below_initial() -> None:
    def zero() -> float:
        return 0.0

    assert backoff_delay(5, 1, 60, zero) == 1


# ----------------------------------------------------------------- stream


class RecordingListener:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def on_connected(self) -> None:
        self.calls.append("connected")

    async def on_disconnected(self, reason: str) -> None:
        self.calls.append("disconnected")


def _config(port: int) -> PumpPortalConfig:
    # model_construct pula a validação: o servidor de teste é ws:// local.
    return PumpPortalConfig.model_construct(
        ws_url=f"ws://127.0.0.1:{port}",
        reconnect_initial_seconds=1,
        reconnect_max_seconds=60,
        ping_interval_seconds=20,
    )


async def _take(stream: AsyncGenerator[MigrationEvent], n: int) -> list[MigrationEvent]:
    events: list[MigrationEvent] = []
    try:
        async for event in stream:
            events.append(event)
            if len(events) == n:
                break
    finally:
        await stream.aclose()  # fecha a conexão do cliente
    return events


async def test_stream_subscribes_parses_and_reconnects() -> None:
    connections = 0
    received: list[str] = []

    async def handler(ws: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        received.append(str(await ws.recv()))
        await ws.send(json.dumps({"message": "Successfully subscribed"}))
        if connections == 1:
            await ws.send(_event(MINT_A))
            await ws.send(json.dumps({"mint": "bad"}))  # descartado
            return  # servidor fecha: o cliente deve reconectar
        await ws.send(_event(MINT_B))
        await ws.wait_closed()

    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        listener = RecordingListener()
        stream = PumpPortalMigrationStream(
            _config(port), listener, sleep=fake_sleep, rng=lambda: 1.0
        )
        events = await asyncio.wait_for(_take(stream.events(), 2), timeout=10)

    assert [e.mint for e in events] == [MINT_A, MINT_B]
    assert received == [SUBSCRIBE_MESSAGE, SUBSCRIBE_MESSAGE]
    assert listener.calls == ["connected", "disconnected", "connected"]
    assert sleeps == [1]


async def test_stream_reports_connection_failures() -> None:
    listener = RecordingListener()
    attempts = 0

    def failing_connect(*_args: Any, **_kwargs: Any) -> Any:
        nonlocal attempts
        attempts += 1
        raise OSError("connection refused")

    sleeps: list[float] = []
    stop_after: Callable[[], bool] = lambda: len(sleeps) >= 3  # noqa: E731

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if stop_after():
            raise asyncio.CancelledError

    stream = PumpPortalMigrationStream(
        _config(1), listener, connect=failing_connect, sleep=fake_sleep, rng=lambda: 1.0
    )
    with pytest.raises(asyncio.CancelledError):
        await _take(stream.events(), 1)

    assert attempts == 3
    assert listener.calls == ["disconnected"] * 3
    assert sleeps == [1, 2, 4]

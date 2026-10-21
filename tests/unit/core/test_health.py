import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from botsolana.core.clock import FrozenClock
from botsolana.core.health import health_file, is_healthy, write_heartbeats


def test_each_service_has_its_own_file() -> None:
    assert health_file("collector") != health_file("screener")
    assert health_file("screener").name == "botsolana-screener.health"


def test_missing_file_is_unhealthy(tmp_path: Path) -> None:
    assert not is_healthy(tmp_path / "missing")


def test_fresh_and_stale_heartbeat(tmp_path: Path) -> None:
    path = tmp_path / "health"
    path.write_text("x", encoding="utf-8")
    mtime = path.stat().st_mtime
    assert is_healthy(path, max_age=90, now=mtime + 60)
    assert not is_healthy(path, max_age=90, now=mtime + 120)


async def test_heartbeat_writes_current_time(tmp_path: Path) -> None:
    path = tmp_path / "health"
    clock = FrozenClock(datetime(2026, 10, 12, 12, 0, tzinfo=UTC))
    task = asyncio.create_task(write_heartbeats(path, clock, interval=3600))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert path.read_text(encoding="utf-8") == "2026-10-12T12:00:00+00:00"
    assert os.access(path, os.R_OK)

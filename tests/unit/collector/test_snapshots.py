from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from botsolana.collector.repository import TrackedToken
from botsolana.collector.snapshots import batches, is_due
from botsolana.core.config import load_config

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml").collector
T0 = datetime(2026, 10, 12, 12, 0, tzinfo=UTC)


def _token(age: timedelta, since_last: timedelta | None) -> tuple[TrackedToken, datetime]:
    now = T0 + age
    last = None if since_last is None else now - since_last
    return TrackedToken(mint="m", detected_at=T0, last_snapshot_at=last), now


@pytest.mark.parametrize(
    ("age", "since_last", "due"),
    [
        (timedelta(minutes=1), None, True),  # nunca teve snapshot
        (timedelta(minutes=30), timedelta(seconds=40), False),  # faixa de 60s
        (timedelta(minutes=30), timedelta(seconds=55), True),  # meio ciclo de tolerância
        (timedelta(hours=5), timedelta(minutes=10), False),  # faixa de 15 min
        (timedelta(hours=5), timedelta(minutes=15), True),
        (timedelta(days=3), timedelta(minutes=50), False),  # faixa de 1h
        (timedelta(days=10), timedelta(hours=20), False),  # cauda longa: 1/dia
        (timedelta(days=10), timedelta(hours=24), True),
    ],
)
def test_is_due(age: timedelta, since_last: timedelta | None, due: bool) -> None:
    token, now = _token(age, since_last)
    assert is_due(token, now, CONFIG) is due


def test_batches() -> None:
    assert [list(b) for b in batches(["a", "b", "c"], 2)] == [["a", "b"], ["c"]]

from datetime import UTC, datetime, timedelta

import pytest
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError
from pydantic import SecretStr

from botsolana.core.clock import FrozenClock
from botsolana.core.config import DashboardConfig
from botsolana.dashboard.auth import (
    LoginLimiter,
    PasswordVerifier,
    SessionStore,
    tokens_match,
)

T0 = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
FAST = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
CONFIG = DashboardConfig(
    port=8080,
    session_idle_minutes=30,
    session_max_hours=12,
    login_max_failures=3,
    login_window_minutes=15,
    login_lockout_minutes=15,
    heartbeat_stale_seconds=90,
    refresh_seconds=30,
    gate_continuous_hours=72,
    paper_gate_min_trades=50,
    paper_gate_max_drawdown_pct="30",  # type: ignore[arg-type]
    screener_gate_min_tokens=200,
    screener_review_sample=20,
)


def test_password_verifier() -> None:
    verifier = PasswordVerifier(SecretStr(FAST.hash("senha-forte-de-teste")), FAST)
    assert verifier.verify("senha-forte-de-teste")
    assert not verifier.verify("errada")
    assert not verifier.verify("")


def test_invalid_hash_is_rejected_at_startup() -> None:
    with pytest.raises(InvalidHashError):
        PasswordVerifier(SecretStr("não-é-um-hash"))


def test_limiter_locks_after_failures_and_unlocks_later() -> None:
    clock = FrozenClock(T0)
    limiter = LoginLimiter(CONFIG, clock)
    for _ in range(2):
        limiter.record_failure()
    assert limiter.locked_until() is None
    limiter.record_failure()
    assert limiter.locked_until() == T0 + timedelta(minutes=15)
    clock.advance(timedelta(minutes=15))
    assert limiter.locked_until() is None


def test_old_failures_leave_the_window() -> None:
    clock = FrozenClock(T0)
    limiter = LoginLimiter(CONFIG, clock)
    limiter.record_failure()
    limiter.record_failure()
    clock.advance(timedelta(minutes=16))
    limiter.record_failure()
    assert limiter.locked_until() is None


def test_success_resets_failures() -> None:
    limiter = LoginLimiter(CONFIG, FrozenClock(T0))
    limiter.record_failure()
    limiter.record_failure()
    limiter.record_success()
    limiter.record_failure()
    assert limiter.locked_until() is None


def test_session_expires_when_idle() -> None:
    clock = FrozenClock(T0)
    store = SessionStore(CONFIG, clock)
    session = store.create()
    clock.advance(timedelta(minutes=29))
    assert store.get(session.id) is session  # uso renova
    clock.advance(timedelta(minutes=29))
    assert store.get(session.id) is session
    clock.advance(timedelta(minutes=31))
    assert store.get(session.id) is None


def test_session_has_absolute_limit() -> None:
    clock = FrozenClock(T0)
    store = SessionStore(CONFIG, clock)
    session = store.create()
    for _ in range(25):  # 12h30 em uso contínuo
        clock.advance(timedelta(minutes=30))
        store.get(session.id)
    assert store.get(session.id) is None


def test_sessions_are_unique_and_deletable() -> None:
    store = SessionStore(CONFIG, FrozenClock(T0))
    first, second = store.create(), store.create()
    assert first.id != second.id
    assert first.csrf_token != first.id
    store.delete(first.id)
    assert store.get(first.id) is None
    assert store.get(None) is None
    assert store.get("inexistente") is None


def test_tokens_match() -> None:
    assert tokens_match("abc", "abc")
    assert not tokens_match("abc", "abd")
    assert not tokens_match("abc", None)
    assert not tokens_match("abc", "")

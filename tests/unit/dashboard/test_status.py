from datetime import UTC, datetime, timedelta

from botsolana.dashboard.status import Heartbeat, ServiceState, gate_progress, service_state

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
STALE = timedelta(seconds=90)
BEAT = Heartbeat("collector", NOW - timedelta(seconds=20), NOW - timedelta(hours=100), "0.0.1")


def _gate(beat: Heartbeat | None = BEAT):
    return gate_progress(beat, NOW, stale_after=STALE, target_hours=72)


def test_service_states() -> None:
    assert service_state(None, NOW, STALE) is ServiceState.MISSING
    assert service_state(BEAT, NOW, STALE) is ServiceState.RUNNING
    old = Heartbeat("collector", NOW - timedelta(seconds=91), BEAT.started_at, "0.0.1")
    assert service_state(old, NOW, STALE) is ServiceState.STALE


def test_counts_collector_uptime_since_process_start() -> None:
    started = NOW - timedelta(hours=30)
    gate = _gate(Heartbeat("collector", NOW - timedelta(seconds=20), started, "0.0.1"))
    assert (gate.since, gate.continuous, gate.blocker) == (started, timedelta(hours=30), None)
    assert not gate.reached
    assert round(gate.pct) == 42


def test_reached_after_72h_up() -> None:
    gate = _gate()  # de pé há 100h
    assert gate.reached
    assert gate.pct == 100


def test_restart_starts_the_count_again() -> None:
    restarted = Heartbeat("collector", NOW, NOW - timedelta(minutes=5), "0.0.1")
    assert _gate(restarted).continuous == timedelta(minutes=5)


def test_stale_heartbeat_stops_the_count() -> None:
    old = Heartbeat("collector", NOW - timedelta(minutes=5), BEAT.started_at, "0.0.1")
    gate = _gate(old)
    assert gate.continuous == timedelta(0)
    assert gate.blocker == "o coletor parou de mandar batimento"


def test_missing_heartbeat() -> None:
    assert _gate(None).blocker is not None


def test_suspension_restarts_the_count_without_a_restart() -> None:
    woke = NOW - timedelta(hours=2)
    gate = gate_progress(BEAT, NOW, stale_after=STALE, target_hours=72, suspended_until=woke)
    assert (gate.since, gate.continuous) == (woke, timedelta(hours=2))


def test_suspension_before_the_last_start_is_irrelevant() -> None:
    old = BEAT.started_at - timedelta(hours=1)
    gate = gate_progress(BEAT, NOW, stale_after=STALE, target_hours=72, suspended_until=old)
    assert gate.since == BEAT.started_at

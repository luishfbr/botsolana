from datetime import UTC, datetime, timedelta

from botsolana.dashboard.status import Gap, Heartbeat, ServiceState, gate_progress, service_state

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
STALE = timedelta(seconds=90)
BEAT = Heartbeat("collector", NOW - timedelta(seconds=20), NOW - timedelta(hours=100), "0.0.1")


def _gate(open_gaps: list[Gap], last_end: datetime | None, beat: Heartbeat | None = BEAT):
    return gate_progress(open_gaps, last_end, beat, NOW, stale_after=STALE, target_hours=72)


def test_service_states() -> None:
    assert service_state(None, NOW, STALE) is ServiceState.MISSING
    assert service_state(BEAT, NOW, STALE) is ServiceState.RUNNING
    old = Heartbeat("collector", NOW - timedelta(seconds=91), BEAT.started_at, "0.0.1")
    assert service_state(old, NOW, STALE) is ServiceState.STALE


def test_counts_from_last_failure_end() -> None:
    gate = _gate([], NOW - timedelta(hours=30))
    assert gate.continuous == timedelta(hours=30)
    assert gate.blocker is None
    assert not gate.reached
    assert round(gate.pct) == 42


def test_planned_pause_does_not_stop_the_count() -> None:
    pause = Gap("onchain_data", NOW - timedelta(hours=5), None, "planned_pause")
    gate = _gate([pause], NOW - timedelta(hours=80))
    assert gate.blocker is None
    assert gate.reached
    assert gate.pct == 100


def test_open_failure_gap_stops_the_count() -> None:
    gap = Gap("detector", NOW - timedelta(minutes=3), None, "pumpportal: conexão caiu")
    gate = _gate([gap], NOW - timedelta(hours=80))
    assert gate.continuous == timedelta(0)
    assert gate.blocker == "lacuna aberta em detector: pumpportal: conexão caiu"


def test_stale_heartbeat_stops_the_count() -> None:
    old = Heartbeat("collector", NOW - timedelta(minutes=5), BEAT.started_at, "0.0.1")
    gate = _gate([], NOW - timedelta(hours=80), old)
    assert gate.continuous == timedelta(0)
    assert gate.blocker == "o coletor parou de mandar batimento"


def test_missing_heartbeat() -> None:
    assert _gate([], None, None).blocker is not None


def test_without_failures_counts_from_process_start() -> None:
    assert _gate([], None).since == BEAT.started_at

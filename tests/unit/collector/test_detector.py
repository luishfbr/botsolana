import asyncio
from datetime import UTC, datetime, timedelta
from typing import cast

from botsolana.collector.detector import MigrationDetector, WindowedDetector
from botsolana.collector.gaps import GapTracker
from botsolana.core.clock import FrozenClock
from botsolana.core.config import CollectionWindow, WindowRulesConfig

START = datetime(2026, 11, 1, tzinfo=UTC)
WINDOWS = (CollectionWindow(start=START, end=START + timedelta(days=10)),)
RULES = WindowRulesConfig(stop_detection_before_end_hours=48, stop_entries_before_end_hours=6)


class FakeDetector:
    def __init__(self) -> None:
        self.runs = 0

    async def run(self) -> None:
        self.runs += 1
        await asyncio.Event().wait()  # fica rodando até ser cancelado


class FakeGaps:
    def __init__(self) -> None:
        self.paused = 0

    async def on_planned_pause(self) -> None:
        self.paused += 1


def _windowed(clock: FrozenClock) -> tuple[WindowedDetector, FakeDetector, FakeGaps, list[float]]:
    detector, gaps, sleeps = FakeDetector(), FakeGaps(), []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    windowed = WindowedDetector(
        cast(MigrationDetector, detector),
        cast(GapTracker, gaps),
        clock,
        WINDOWS,
        RULES,
        sleep=sleep,
    )
    return windowed, detector, gaps, sleeps


async def test_before_window_pauses_and_sleeps_until_start_capped() -> None:
    clock = FrozenClock(START - timedelta(minutes=10))
    windowed, detector, gaps, sleeps = _windowed(clock)
    assert await windowed.step()
    assert (detector.runs, gaps.paused) == (0, 1)
    assert sleeps == [600.0]

    clock.set(START - timedelta(days=2))
    await windowed.step()
    assert sleeps[-1] == 3600.0  # acorda de hora em hora para reconferir


async def test_inside_window_runs_until_detection_cutoff() -> None:
    cutoff = START + timedelta(days=8)
    clock = FrozenClock(cutoff - timedelta(milliseconds=50))
    windowed, detector, gaps, sleeps = _windowed(clock)
    assert await windowed.step()  # termina sozinho quando o prazo de detecção vence
    assert (detector.runs, gaps.paused, sleeps) == (1, 0, [])


async def test_stream_ending_inside_window_stops_the_loop() -> None:
    class EndingDetector(FakeDetector):
        async def run(self) -> None:
            self.runs += 1

    clock = FrozenClock(START + timedelta(hours=1))
    windowed, _, _, _ = _windowed(clock)
    ending = EndingDetector()
    windowed._detector = cast(MigrationDetector, ending)
    await windowed.run()
    assert ending.runs == 1


async def test_after_last_window_keeps_paused() -> None:
    clock = FrozenClock(START + timedelta(days=9))  # depois do corte de 48h
    windowed, detector, gaps, sleeps = _windowed(clock)
    await windowed.step()
    assert (detector.runs, gaps.paused, sleeps) == (0, 1, [3600.0])

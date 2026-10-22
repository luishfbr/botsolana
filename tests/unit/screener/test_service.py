from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.exc import OperationalError

from botsolana.core.config import load_config
from botsolana.providers.base import TokenRisk, TokenRiskReport
from botsolana.providers.http import ProviderError, ProviderResponseError
from botsolana.screener.repository import Assessment, Candidate, ScreenerRepository
from botsolana.screener.rules import evaluate, screener_version
from botsolana.screener.service import Screener, ranking_data, screener_input

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml").screener
NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
MINT_2 = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"
CREATOR = "DZuwhWYJVVwDMbxxQrbqfZUFY86DFGVHmuoHvTex3Gt2"

GOOD = Candidate(
    mint=MINT,
    detected_at=NOW - timedelta(minutes=30),
    authorities_checked_at=NOW - timedelta(minutes=29),
    mint_authority=None,
    freeze_authority=None,
    snapshot_id=10,
    snapshot_ts=NOW - timedelta(seconds=20),
    pool_sol=Decimal("20"),
    top10_pct_adjusted=Decimal("15"),
    holders=150,
    volume_5m_sol=Decimal("2"),
    volume_1h_sol=Decimal("30"),
)


def _report(mint: str = MINT, **over: Any) -> TokenRiskReport:
    data: dict[str, Any] = {
        "mint": mint,
        "supply": 1_000_000,
        "creator": CREATOR,
        "creator_balance": 10_000,  # 1%
        "insider_networks": 0,
        "insider_pct": Decimal("2"),
        "score_normalised": Decimal("33"),
        "risks": (TokenRisk(name="Low Liquidity", level="warn"),),
        "rugged": False,
        "launchpad": "pump_fun",
        "mint_authority": None,
        "freeze_authority": None,
        "total_holders": 150,
        "extensions": ("metadataPointer", "tokenMetadata"),
    }
    data.update(over)
    return TokenRiskReport(**data)


class FakeRepo:
    def __init__(self, candidates: list[Candidate], approved: set[str] | None = None) -> None:
        self.pending = candidates
        self.approved = approved or set()
        self.saved: list[Assessment] = []
        self.queries: list[tuple[datetime, timedelta, Collection[str]]] = []

    async def candidates(
        self, now: datetime, max_age: timedelta, ignored: Collection[str] = ()
    ) -> list[Candidate]:
        self.queries.append((now, max_age, ignored))
        return self.pending

    async def approved_before(self, mints: Collection[str]) -> set[str]:
        return self.approved & set(mints)

    async def save(self, assessments: Sequence[Assessment]) -> None:
        self.saved.extend(assessments)


class FakeReports:
    def __init__(self, reports: dict[str, TokenRiskReport | Exception]) -> None:
        self.reports = reports

    async def report(self, mint: str) -> TokenRiskReport:
        result = self.reports[mint]
        if isinstance(result, Exception):
            raise result
        return result


def _screener(repo: FakeRepo, reports: FakeReports, **kwargs: Any) -> Screener:
    return Screener(
        cast(ScreenerRepository, repo), reports, CONFIG, clock_now=lambda: NOW, **kwargs
    )


async def test_good_token_is_approved_and_saved_with_version() -> None:
    repo = FakeRepo([GOOD])
    assert await _screener(repo, FakeReports({MINT: _report()})).tick() == 1

    [saved] = repo.saved
    assert saved.approved
    assert (saved.mint, saved.snapshot_id, saved.ts) == (MINT, 10, NOW)
    assert saved.screener_version == screener_version(CONFIG)
    assert saved.criteria["max_creator_pct"]["outcome"] == "pass"
    assert saved.criteria["ranking"]["rugcheck_score"] == "33"


async def test_queries_young_tokens_and_skips_ignored_mints() -> None:
    repo = FakeRepo([])
    ignored = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
    assert await _screener(repo, FakeReports({}), ignored=ignored).tick() == 0
    assert repo.queries == [(NOW, timedelta(minutes=CONFIG.max_age_minutes), ignored)]
    assert repo.saved == []


@pytest.mark.parametrize(
    "error",
    [
        ProviderError("rugcheck: HTTP 503"),
        ProviderResponseError("rugcheck: HTTP 400"),
    ],
)
async def test_rugcheck_failure_rejects_with_unknown_and_keeps_going(error: Exception) -> None:
    other = replace(GOOD, mint=MINT_2, snapshot_id=11)
    repo = FakeRepo([GOOD, other])
    reports = FakeReports({MINT: error, MINT_2: _report(MINT_2)})

    assert await _screener(repo, reports).tick() == 2

    failed, ok = repo.saved
    assert not failed.approved
    for criterion in (
        "max_creator_pct",
        "max_insider_pct",
        "max_insider_networks",
        "allowed_token_extensions",
    ):
        assert failed.criteria[criterion]["outcome"] == "unknown"
    assert failed.criteria["min_liquidity_sol"]["outcome"] == "pass"
    assert failed.criteria["ranking"]["rugcheck_score"] is None
    assert ok.approved


async def test_each_assessment_is_saved_right_away_with_its_own_time() -> None:
    times = iter([NOW, NOW + timedelta(seconds=40), NOW + timedelta(seconds=90)])
    other = replace(GOOD, mint=MINT_2, snapshot_id=11)

    class Repo(FakeRepo):
        def __init__(self, candidates: list[Candidate]) -> None:
            super().__init__(candidates)
            self.saves: list[int] = []

        async def save(self, assessments: Sequence[Assessment]) -> None:
            self.saves.append(len(assessments))
            await super().save(assessments)

    repo = Repo([GOOD, other])
    reports = FakeReports({MINT: _report(), MINT_2: _report(MINT_2)})
    screener = Screener(
        cast(ScreenerRepository, repo), reports, CONFIG, clock_now=lambda: next(times)
    )

    assert await screener.tick() == 2
    assert repo.saves == [1, 1]
    assert [a.ts for a in repo.saved] == [NOW + timedelta(seconds=40), NOW + timedelta(seconds=90)]
    assert (
        repo.saved[1].criteria["ranking"]["evaluated_at"]
        == (NOW + timedelta(seconds=90)).isoformat()
    )


def test_authorities_not_checked_yet_are_unknown() -> None:
    data = screener_input(replace(GOOD, authorities_checked_at=None), _report(), NOW)
    assert (data.mint_authority_revoked, data.freeze_authority_revoked) == (None, None)


def test_active_authority_is_not_revoked() -> None:
    data = screener_input(replace(GOOD, freeze_authority=CREATOR), _report(), NOW)
    assert (data.mint_authority_revoked, data.freeze_authority_revoked) == (True, False)


def test_dangerous_extension_from_report_rejects() -> None:
    data = screener_input(GOOD, _report(extensions=("permanentDelegate", "tokenMetadata")), NOW)
    assert data.token_extensions == ("permanentDelegate", "tokenMetadata")
    assert not evaluate(data, CONFIG).approved


def test_creator_pct_uses_supply_from_the_report() -> None:
    assert screener_input(GOOD, _report(), NOW).creator_pct == Decimal(1)
    assert screener_input(GOOD, _report(supply=None), NOW).creator_pct is None


async def test_stale_snapshot_rejects_even_with_good_data() -> None:
    # ADR 0020: snapshot de antes de um repouso do PC não aprova.
    repo = FakeRepo([replace(GOOD, snapshot_ts=NOW - timedelta(minutes=8))])
    assert await _screener(repo, FakeReports({MINT: _report()})).tick() == 1

    [saved] = repo.saved
    assert not saved.approved
    assert saved.criteria["max_snapshot_age_seconds"] == {
        "outcome": "fail",
        "value": "480",
        "limit": "180",
    }


def test_snapshot_age_counts_until_the_decision() -> None:
    later = NOW + timedelta(minutes=3)  # ciclo lento do RugCheck
    assert screener_input(GOOD, _report(), NOW).snapshot_age_seconds == 20
    assert screener_input(GOOD, _report(), later).snapshot_age_seconds == 200
    ahead = replace(GOOD, snapshot_ts=NOW + timedelta(seconds=2))  # relógios defasados
    assert screener_input(ahead, _report(), NOW).snapshot_age_seconds == 0


def test_ranking_keeps_raw_values() -> None:
    ranking = ranking_data(GOOD, _report(), NOW)
    assert ranking == {
        "age_minutes": 29,
        "holders": 150,
        "volume_5m_per_liquidity": "0.1000",
        "volume_1h_per_liquidity": "1.5000",
        "rugcheck_score": "33",
        "rugcheck_risks": [{"name": "Low Liquidity", "level": "warn", "value": ""}],
        "rugcheck_rugged": False,
        "evaluated_at": NOW.isoformat(),
    }


def test_ranking_without_liquidity_or_report() -> None:
    ranking = ranking_data(replace(GOOD, pool_sol=Decimal(0)), None, NOW)
    assert ranking["volume_1h_per_liquidity"] is None
    assert (ranking["rugcheck_score"], ranking["rugcheck_risks"]) == (None, [])


async def test_database_failure_does_not_stop_the_loop() -> None:
    class Flaky(FakeRepo):
        calls = 0

        async def candidates(
            self, now: datetime, max_age: timedelta, ignored: Collection[str] = ()
        ) -> list[Candidate]:
            self.calls += 1
            if self.calls == 1:
                raise OperationalError("SELECT", {}, Exception("conexão perdida"))
            if self.calls == 3:
                raise _StopLoopError
            return []

    class _StopLoopError(Exception):
        pass

    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    repo = Flaky([])
    with pytest.raises(_StopLoopError):
        await _screener(repo, FakeReports({}), sleep=sleep).run()
    assert sleeps == [CONFIG.tick_seconds, CONFIG.tick_seconds]

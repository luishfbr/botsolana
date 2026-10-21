from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest

from botsolana.collector.gaps import GapTracker
from botsolana.collector.onchain import (
    CreditBudget,
    OnchainEnricher,
    estimate_spent,
    top10_pct_adjusted,
    top_holders,
)
from botsolana.collector.repository import TrackedToken
from botsolana.collector.windows import REASON_PLANNED_PAUSE
from botsolana.core.clock import FrozenClock
from botsolana.core.config import CollectionWindow, load_config
from botsolana.providers.base import MintInfo, TokenAccountBalance
from botsolana.providers.http import ProviderError, ProviderResponseError

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml")
HELIUS = CONFIG.providers.helius
ONCHAIN = CONFIG.collector.onchain
START = datetime(2026, 11, 1, tzinfo=UTC)
WINDOWS = (CollectionWindow(start=START, end=datetime(2026, 11, 11, tzinfo=UTC)),)
MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
POOL = "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj"
BURN = "1nc1nerator11111111111111111111111111111111"
SUPPLY = 1_000_000
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _acct(n: int) -> str:
    # Endereços sintéticos válidos em base58 (só para os testes).
    return "Acct" + _B58[n] + "1" * 36


def _owner(n: int) -> str:
    return "Ownr" + _B58[n] + "1" * 36


# --------------------------------------------------------------------- orçamento


def test_daily_budget_splits_month_over_window_days() -> None:
    budget = CreditBudget(HELIUS, WINDOWS, spent_today=0, now=START)
    # 1M menos 10% de reserva, em 10 dias de janela.
    assert budget.daily_budget(START) == 90_000
    assert budget.daily_budget(datetime(2026, 10, 15, tzinfo=UTC)) == 0  # mês sem janela


def test_young_tokens_use_whole_budget_older_follow_day_pace() -> None:
    noon = START + timedelta(hours=12)
    budget = CreditBudget(HELIUS, WINDOWS, spent_today=50_000, now=noon)
    assert budget.allows(young=True, now=noon)
    assert not budget.allows(young=False, now=noon)  # ritmo ao meio-dia: 45 mil
    budget.spent_today = 40_000
    assert budget.allows(young=False, now=noon)


def test_budget_exhausted_and_resets_next_day() -> None:
    budget = CreditBudget(HELIUS, WINDOWS, spent_today=90_000, now=START)
    assert not budget.allows(young=True, now=START + timedelta(hours=23))
    next_day = START + timedelta(days=1, minutes=1)
    assert budget.allows(young=True, now=next_day)
    assert budget.spent_today == 0


def test_spend_estimate_is_conservative() -> None:
    assert estimate_spent(100, 2, HELIUS) == 100 * 3 * 1 + 2 * 5 * 10


# --------------------------------------------------------------------- top holders


def test_top_holders_group_by_owner_and_exclude_pool_and_burn() -> None:
    balances = [
        TokenAccountBalance(address=_acct(0), amount=500_000),  # vault do pool
        TokenAccountBalance(address=_acct(1), amount=100_000),  # queima
        TokenAccountBalance(address=_acct(2), amount=30_000),
        TokenAccountBalance(address=_acct(3), amount=20_000),  # mesmo dono que a 2
        TokenAccountBalance(address=_acct(4), amount=40_000),
    ]
    owners = {_acct(0): POOL, _acct(1): BURN, _acct(2): _owner(1), _acct(3): _owner(1)}
    holders = top_holders(balances, owners, pool=POOL, excluded=dict(ONCHAIN.excluded_owners))

    assert [h["amount"] for h in holders] == [500_000, 100_000, 50_000, 40_000]
    assert holders[0]["excluded"] == "pool do token"
    assert holders[1]["excluded"] == "queima"
    assert holders[2]["accounts"] == [_acct(2), _acct(3)]
    assert holders[3]["owner"] is None  # dono desconhecido: conta pelo endereço da conta
    # Só os não excluídos contam: (50k + 40k) / 1M.
    assert top10_pct_adjusted(holders, SUPPLY) == Decimal("9.0000")


def test_top10_uses_only_ten_largest_counted_holders() -> None:
    holders = [
        {"amount": 10_000, "excluded": None, "owner": _owner(i), "accounts": []} for i in range(15)
    ]
    assert top10_pct_adjusted(holders, SUPPLY) == Decimal("10.0000")
    assert top10_pct_adjusted(holders, 0) is None


# --------------------------------------------------------------------- enriquecedor


class FakeSource:
    def __init__(self) -> None:
        self.credits_spent = 0
        self.calls: list[str] = []
        self.fail = False
        self.refused: set[str] = set()  # mints que o provedor recusa (ex.: USDC)

    async def mint_info(self, mint: str) -> MintInfo | None:
        self._spend("mint_info", 1)
        return MintInfo(
            mint=mint, decimals=6, supply=SUPPLY, mint_authority=None, freeze_authority=None
        )

    async def largest_accounts(self, mint: str) -> list[TokenAccountBalance]:
        self._spend("largest_accounts", 1)
        if mint in self.refused:
            raise ProviderResponseError("helius: erro JSON-RPC -32600 em getTokenLargestAccounts")
        return [
            TokenAccountBalance(address=_acct(0), amount=600_000),
            TokenAccountBalance(address=_acct(1), amount=50_000),
        ]

    async def owners(self, accounts: Sequence[str]) -> dict[str, str]:
        self._spend("owners", 1)
        return {_acct(0): POOL, _acct(1): _owner(1)}

    async def holder_count(self, mint: str) -> int | None:
        self._spend("holder_count", 10)
        return 321

    def _spend(self, name: str, credits: int) -> None:
        if self.fail:
            raise ProviderError("helius: HTTP 503")
        self.calls.append(name)
        self.credits_spent += credits


class FakeGaps:
    def __init__(self) -> None:
        self.events: list[str] = []

    async def on_connected(self) -> None:
        self.events.append("connected")

    async def on_disconnected(self, reason: str) -> None:
        self.events.append("disconnected")

    async def on_planned_pause(self) -> None:
        self.events.append(REASON_PLANNED_PAUSE)


def _enricher(clock: FrozenClock) -> tuple[OnchainEnricher, FakeSource, FakeGaps]:
    source, gaps = FakeSource(), FakeGaps()
    enricher = OnchainEnricher(
        source=source,
        budget=CreditBudget(HELIUS, WINDOWS, spent_today=0, now=clock.now()),
        config=ONCHAIN,
        windows=WINDOWS,
        gaps=cast(GapTracker, gaps),
        tick_seconds=15,
        clock_now=clock.now,
    )
    return enricher, source, gaps


def _token(**over: Any) -> TrackedToken:
    data: dict[str, Any] = {
        "mint": MINT,
        "detected_at": START,
        "last_snapshot_at": None,
        "last_onchain_at": None,
        "holder_counts": 0,
        "pool_address": None,
    }
    data.update(over)
    return TrackedToken(**data)


async def test_collects_holders_authorities_and_first_holder_count() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, _, gaps = _enricher(clock)

    result = (await enricher.collect([_token()], {MINT: POOL}))[MINT]

    assert result.top10_pct_adjusted == Decimal("5.0000")  # pool excluído
    assert result.holders == 321
    assert result.mint_info is not None
    assert result.top_holders[0]["excluded"] == "pool do token"
    assert result.top_holders[1]["pct"] == "5.0000"
    assert enricher.budget.spent_today == 13
    assert gaps.events == ["connected"]


async def test_caches_mint_and_owners_and_skips_counted_points() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, source, _ = _enricher(clock)
    await enricher.collect([_token()], {MINT: POOL})
    source.calls.clear()

    clock.advance(timedelta(minutes=1))
    token = _token(last_onchain_at=START + timedelta(minutes=1), holder_counts=1)
    result = (await enricher.collect([token], {MINT: POOL}))[MINT]

    assert source.calls == ["largest_accounts"]  # mint e donos vêm do cache
    assert result.holders is None
    assert result.mint_info is None
    assert result.top10_pct_adjusted == Decimal("5.0000")  # supply do cache


async def test_unknown_pool_leaves_concentration_null() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, _, _ = _enricher(clock)
    result = (await enricher.collect([_token()], {}))[MINT]
    assert result.top10_pct_adjusted is None


@pytest.mark.parametrize(
    ("age", "since_last", "wanted"),
    [
        (timedelta(minutes=30), None, True),
        (timedelta(minutes=30), timedelta(seconds=30), False),
        (timedelta(minutes=30), timedelta(seconds=55), True),
        (timedelta(hours=5), timedelta(minutes=30), False),  # faixa de 1h
        (timedelta(hours=5), timedelta(hours=1), True),
        (timedelta(hours=49), None, False),  # depois de 48h, só mercado
    ],
)
def test_wants_follows_onchain_schedule(
    age: timedelta, since_last: timedelta | None, wanted: bool
) -> None:
    now = START + age
    enricher, _, _ = _enricher(FrozenClock(now))
    last = None if since_last is None else now - since_last
    assert enricher.wants(_token(last_onchain_at=last), now) is wanted


async def test_outside_window_is_planned_pause_and_spends_nothing() -> None:
    clock = FrozenClock(START - timedelta(hours=1))
    enricher, source, gaps = _enricher(clock)
    assert await enricher.collect([_token(detected_at=clock.now())], {MINT: POOL}) == {}
    assert source.calls == []
    assert gaps.events == [REASON_PLANNED_PAUSE]


async def test_provider_failure_opens_gap_and_still_counts_credits() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, source, gaps = _enricher(clock)
    source.fail = True
    assert await enricher.collect([_token()], {MINT: POOL}) == {}
    assert gaps.events == ["disconnected"]


async def test_budget_exhausted_skips_tokens() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, source, _ = _enricher(clock)
    enricher.budget.spent_today = enricher.budget.daily_budget(clock.now())
    assert await enricher.collect([_token()], {MINT: POOL}) == {}
    assert source.calls == []


async def test_refused_token_fails_alone_without_gap() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, source, gaps = _enricher(clock)
    source.refused = {USDC}
    # O token recusado vem antes: os outros do ciclo ainda são coletados.
    tokens = [_token(mint=USDC), _token()]

    result = await enricher.collect(tokens, {MINT: POOL})

    assert list(result) == [MINT]
    assert gaps.events == ["connected"]


async def test_refused_token_backs_off_doubling_up_to_the_cap() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, source, _ = _enricher(clock)
    source.refused = {USDC}
    token = _token(mint=USDC)
    base = timedelta(seconds=ONCHAIN.token_failure_backoff_seconds)
    cap = timedelta(seconds=ONCHAIN.token_failure_backoff_max_seconds)

    waits = []
    for _ in range(8):
        await enricher.collect([token], {})
        assert not enricher.wants(token, clock.now())
        retry_at = enricher._failures[USDC].retry_at
        waits.append(retry_at - clock.now())
        clock.set(retry_at)
        assert enricher.wants(token, clock.now())

    assert waits[:3] == [base, base * 2, base * 4]
    assert waits[-1] == cap


async def test_success_after_refusal_clears_the_backoff() -> None:
    clock = FrozenClock(START + timedelta(minutes=1))
    enricher, source, _ = _enricher(clock)
    source.refused = {MINT}
    await enricher.collect([_token()], {MINT: POOL})
    source.refused = set()
    clock.advance(timedelta(seconds=ONCHAIN.token_failure_backoff_seconds))

    assert MINT in await enricher.collect([_token()], {MINT: POOL})
    assert MINT not in enricher._failures

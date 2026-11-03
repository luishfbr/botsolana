from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest

from botsolana.core.config import load_config
from botsolana.core.enums import CostKind, ExitReason, FillSide
from botsolana.core.solana import WSOL_MINT
from botsolana.paper.costs import CostEstimate
from botsolana.paper.repository import (
    Approval,
    DayStats,
    Fill,
    MarketState,
    OpenPosition,
    PaperRepository,
)
from botsolana.paper.service import PaperTrader, raw_amount, ui_amount
from botsolana.paper.signals import ScreenerOnly
from botsolana.providers.base import SwapQuote
from botsolana.providers.http import ProviderError, ProviderResponseError
from botsolana.screener.rules import screener_version

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml")
NOW = datetime(2026, 11, 22, 15, 0, tzinfo=UTC)
RATE = Decimal("500")  # R$ 10 = 0,02 SOL; R$ 180 = 0,36 SOL
MINT = "H1vPVJTpwWDjzGznqTjQotfLYvoSG6moCzNUegPYpump"
DECIMALS = 6
APPROVAL = Approval(screener_result_id=7, mint=MINT, decimals=DECIMALS, approved_at=NOW)


@dataclass
class OpenTrade:
    mint: str
    screener_result_id: int
    entry_reason: str
    fill: Fill
    costs: Sequence[CostEstimate]


@dataclass
class Sell:
    trade_id: int
    fill: Fill
    costs: Sequence[CostEstimate]
    closes_with: ExitReason | None


@dataclass
class FakeRepo:
    bankroll: Decimal | None = Decimal("0.36")
    is_stopped: bool = False
    day: DayStats = field(default_factory=lambda: DayStats(0, Decimal(0)))
    approvals: list[Approval] = field(default_factory=list)
    positions: list[OpenPosition] = field(default_factory=list)
    market_state: MarketState = field(
        default_factory=lambda: MarketState(Decimal(100), Decimal(100), False)
    )
    initial: list[Decimal] = field(default_factory=list)
    stops: list[str] = field(default_factory=list)
    opened: list[OpenTrade] = field(default_factory=list)
    sells: list[Sell] = field(default_factory=list)
    approval_queries: list[tuple[datetime, timedelta, str]] = field(default_factory=list)

    async def balance(self) -> Decimal | None:
        return self.bankroll

    async def stopped(self) -> bool:
        return self.is_stopped

    async def record_initial(self, now: datetime, sol: Decimal, rate: Decimal) -> None:
        self.initial.append(sol)
        self.bankroll = sol

    async def record_stop(self, now: datetime, rate: Decimal, note: str) -> None:
        self.stops.append(note)
        self.is_stopped = True

    async def day_stats(self, day_start: datetime) -> DayStats:
        return self.day

    async def new_approvals(
        self, now: datetime, max_age: timedelta, version: str
    ) -> list[Approval]:
        self.approval_queries.append((now, max_age, version))
        return [a for a in self.approvals if not any(o.mint == a.mint for o in self.opened)]

    async def open_trade(
        self,
        *,
        mint: str,
        screener_result_id: int,
        entry_reason: str,
        fill: Fill,
        costs: Sequence[CostEstimate],
        rate: Decimal,
    ) -> int:
        self.opened.append(OpenTrade(mint, screener_result_id, entry_reason, fill, costs))
        return len(self.opened)

    async def open_positions(self) -> list[OpenPosition]:
        return self.positions

    async def market(self, mint: str, now: datetime, window: timedelta) -> MarketState:
        return self.market_state

    async def add_sell(
        self,
        trade_id: int,
        *,
        fill: Fill,
        costs: Sequence[CostEstimate],
        rate: Decimal,
        closes_with: ExitReason | None,
    ) -> None:
        self.sells.append(Sell(trade_id, fill, costs, closes_with))


QuoteRule = Callable[[str, str, int], SwapQuote | Exception]


class FakeQuotes:
    def __init__(self, rule: QuoteRule) -> None:
        self.rule = rule
        self.calls: list[tuple[str, str, int]] = []

    async def quote(self, input_mint: str, output_mint: str, amount: int) -> SwapQuote:
        self.calls.append((input_mint, output_mint, amount))
        result = self.rule(input_mint, output_mint, amount)
        if isinstance(result, Exception):
            raise result
        return result


class FakeRates:
    def __init__(self, rate: Decimal | Exception = RATE) -> None:
        self.rate = rate

    async def sol_brl(self) -> Decimal:
        if isinstance(self.rate, Exception):
            raise self.rate
        return self.rate


def _quote(input_mint: str, output_mint: str, amount: int, out: int, impact: str) -> SwapQuote:
    return SwapQuote(
        input_mint=input_mint,
        output_mint=output_mint,
        in_amount=amount,
        out_amount=out,
        price_impact_pct=Decimal(impact),
        fee_bps=10,
        router="metis",
        route=({"dex": "Pump.fun Amm", "pool": None, "percent": 100},),
    )


def buy_at(tokens_per_sol: int, impact: str = "1.0") -> QuoteRule:
    """Compra: cada SOL rende `tokens_per_sol` tokens."""

    def rule(i: str, o: str, amount: int) -> SwapQuote:
        out = amount * tokens_per_sol * 10**DECIMALS // 10**9
        return _quote(i, o, amount, out, impact)

    return rule


def sell_at(sol_per_token: Decimal) -> QuoteRule:
    """Venda: cada token rende `sol_per_token` SOL."""

    def rule(i: str, o: str, amount: int) -> SwapQuote:
        out = int(ui_amount(amount, DECIMALS) * sol_per_token * 10**9)
        return _quote(i, o, amount, out, "1.0")

    return rule


# Posição comprada a 0,0001 SOL por token: 200 tokens por 0,02 SOL.
POSITION = OpenPosition(
    trade_id=1,
    mint=MINT,
    decimals=DECIMALS,
    opened_at=NOW - timedelta(minutes=10),
    entry_price_sol=Decimal("0.0001"),
    bought_tokens=Decimal(200),
    sold_tokens=Decimal(0),
    buy_sol=Decimal("0.02"),
    partial_taken=False,
)


def _trader(repo: FakeRepo, quotes: FakeQuotes, rates: FakeRates | None = None) -> PaperTrader:
    return PaperTrader(
        cast(PaperRepository, repo),
        quotes,
        rates or FakeRates(),
        CONFIG,
        ScreenerOnly(),
        clock_now=lambda: NOW,
    )


# ------------------------------------------------------------------ banca


async def test_first_tick_starts_the_bankroll_with_trading_capital() -> None:
    repo = FakeRepo(bankroll=None)
    await _trader(repo, FakeQuotes(buy_at(10_000))).tick()
    assert repo.initial == [Decimal("0.36")]  # R$ 180 a R$ 500


async def test_without_rate_nothing_happens() -> None:
    repo = FakeRepo(bankroll=None, approvals=[APPROVAL], positions=[POSITION])
    quotes = FakeQuotes(buy_at(10_000))
    await _trader(repo, quotes, FakeRates(ProviderError("binance: HTTP 503"))).tick()
    assert (repo.initial, repo.opened, repo.sells, quotes.calls) == ([], [], [], [])


async def test_bankroll_stop_is_recorded_once_and_blocks_entries() -> None:
    repo = FakeRepo(bankroll=Decimal("0.19"), approvals=[APPROVAL])  # R$ 95
    trader = _trader(repo, FakeQuotes(buy_at(10_000)))
    await trader.tick()
    await trader.tick()
    assert len(repo.stops) == 1
    assert repo.opened == []


# ------------------------------------------------------------------ entradas


async def test_first_recent_approval_opens_a_position() -> None:
    repo = FakeRepo(approvals=[APPROVAL])
    quotes = FakeQuotes(buy_at(10_000))
    await _trader(repo, quotes).tick()

    assert quotes.calls == [(WSOL_MINT, MINT, 20_000_000)]  # R$ 10 = 0,02 SOL
    [trade] = repo.opened
    assert (trade.mint, trade.screener_result_id) == (MINT, 7)
    assert trade.entry_reason == "screener_only: primeira aprovação do screener"
    assert trade.fill.side is FillSide.BUY
    assert (trade.fill.sol_amount, trade.fill.token_amount) == (Decimal("0.02"), Decimal(200))
    assert trade.fill.price_sol == Decimal("0.0001")
    assert trade.fill.price_impact_pct == Decimal("1.0")
    assert {c.kind for c in trade.costs} == {
        CostKind.NETWORK,
        CostKind.PRIORITY,
        CostKind.RENT,
        CostKind.SLIPPAGE_PENALTY,
    }
    [(_, max_age, version)] = repo.approval_queries
    assert max_age == timedelta(seconds=60)
    assert version == screener_version(CONFIG.screener)


async def test_high_price_impact_blocks_and_is_not_retried() -> None:
    repo = FakeRepo(approvals=[APPROVAL])
    quotes = FakeQuotes(buy_at(10_000, impact="2.5"))
    trader = _trader(repo, quotes)
    await trader.tick()
    await trader.tick()
    assert repo.opened == []
    assert len(quotes.calls) == 1


async def test_no_route_on_entry_blocks() -> None:
    repo = FakeRepo(approvals=[APPROVAL])
    quotes = FakeQuotes(lambda *_: ProviderResponseError("jupiter: sem rota"))
    await _trader(repo, quotes).tick()
    assert repo.opened == []


async def test_quote_outage_retries_the_entry_next_tick() -> None:
    repo = FakeRepo(approvals=[APPROVAL])
    answers: list[SwapQuote | Exception] = [ProviderError("jupiter: HTTP 503")]

    def rule(i: str, o: str, amount: int) -> SwapQuote | Exception:
        return answers.pop(0) if answers else buy_at(10_000)(i, o, amount)

    trader = _trader(repo, FakeQuotes(rule))
    await trader.tick()
    assert repo.opened == []
    await trader.tick()
    assert len(repo.opened) == 1


@pytest.mark.parametrize(
    "repo_change",
    [
        {
            "positions": [
                replace(POSITION, trade_id=n, mint=f"{MINT[:-1]}{n + 1}") for n in range(4)
            ]
        },
        {"day": DayStats(5, Decimal(0))},
        {"day": DayStats(1, Decimal("-20"))},
    ],
)
async def test_bankroll_limits_block_before_quoting(repo_change: dict[str, Any]) -> None:
    repo = replace(FakeRepo(approvals=[APPROVAL]), **repo_change)
    quotes = FakeQuotes(
        lambda i, o, a: (
            buy_at(10_000)(i, o, a) if i == WSOL_MINT else sell_at(Decimal("0.0001"))(i, o, a)
        )
    )
    await _trader(repo, quotes).tick()
    assert repo.opened == []
    assert all(call[0] != WSOL_MINT for call in quotes.calls)  # nenhuma cotação de compra


# ------------------------------------------------------------------ saídas


async def test_holds_while_no_exit_applies() -> None:
    repo = FakeRepo(positions=[POSITION])
    quotes = FakeQuotes(sell_at(Decimal("0.00012")))
    await _trader(repo, quotes).tick()
    assert quotes.calls == [(MINT, WSOL_MINT, 200 * 10**DECIMALS)]
    assert repo.sells == []


async def test_stop_loss_sells_everything_and_refunds_rent() -> None:
    repo = FakeRepo(positions=[POSITION])
    await _trader(repo, FakeQuotes(sell_at(Decimal("0.00005")))).tick()

    [sell] = repo.sells
    assert (sell.trade_id, sell.closes_with) == (1, ExitReason.STOP_LOSS)
    assert (sell.fill.token_amount, sell.fill.sol_amount) == (Decimal(200), Decimal("0.01"))
    assert sell.fill.reason is ExitReason.STOP_LOSS
    assert CostKind.RENT_REFUND in {c.kind for c in sell.costs}


async def test_take_profit_requotes_and_sells_half() -> None:
    repo = FakeRepo(positions=[POSITION])
    quotes = FakeQuotes(sell_at(Decimal("0.0002")))
    await _trader(repo, quotes).tick()

    assert [c[2] for c in quotes.calls] == [200 * 10**DECIMALS, 100 * 10**DECIMALS]
    [sell] = repo.sells
    assert sell.closes_with is None
    assert (sell.fill.reason, sell.fill.token_amount) == (
        ExitReason.TAKE_PROFIT_PARTIAL,
        Decimal(100),
    )
    assert sell.fill.sol_amount == Decimal("0.02")
    assert CostKind.RENT_REFUND not in {c.kind for c in sell.costs}


async def test_sell_failed_after_three_no_route_quotes() -> None:
    repo = FakeRepo(positions=[POSITION])
    trader = _trader(repo, FakeQuotes(lambda *_: ProviderResponseError("jupiter: sem rota")))
    await trader.tick()
    await trader.tick()
    assert repo.sells == []
    await trader.tick()

    [sell] = repo.sells
    assert sell.closes_with is ExitReason.SELL_FAILED
    assert (sell.fill.sol_amount, sell.fill.price_sol) == (Decimal(0), Decimal(0))
    assert sell.costs == ()  # sem devolução do aluguel (RF3.4)


async def test_quote_outage_does_not_count_as_no_route() -> None:
    repo = FakeRepo(positions=[POSITION])
    answers: list[Exception] = [
        ProviderResponseError("jupiter: sem rota"),
        ProviderError("jupiter: HTTP 503"),
        ProviderResponseError("jupiter: sem rota"),
    ]
    trader = _trader(repo, FakeQuotes(lambda *_: answers.pop(0)))
    for _ in range(3):
        await trader.tick()
    assert repo.sells == []  # só 2 "sem rota"


async def test_a_good_quote_resets_the_no_route_streak() -> None:
    repo = FakeRepo(positions=[POSITION])
    no_route = ProviderResponseError("jupiter: sem rota")
    good = sell_at(Decimal("0.00012"))
    answers: list[QuoteRule] = [
        lambda *_: no_route,
        lambda *_: no_route,
        good,
        lambda *_: no_route,
        lambda *_: no_route,
    ]
    trader = _trader(repo, FakeQuotes(lambda i, o, a: answers.pop(0)(i, o, a)))
    for _ in range(5):
        await trader.tick()
    assert repo.sells == []


async def test_emergency_exit_on_liquidity_drop() -> None:
    repo = FakeRepo(
        positions=[POSITION], market_state=MarketState(Decimal(40), Decimal(100), False)
    )
    await _trader(repo, FakeQuotes(sell_at(Decimal("0.0001")))).tick()
    [sell] = repo.sells
    assert sell.closes_with is ExitReason.EMERGENCY_LIQUIDITY


def test_raw_amount_never_rounds_up() -> None:
    assert raw_amount(Decimal("1.2345679"), 6) == 1_234_567
    assert ui_amount(1_234_567, 6) == Decimal("1.234567")

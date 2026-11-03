from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from botsolana.lab.chain.pumpfun import CurveComplete
from botsolana.lab.config import EntryFilters, ExitRules
from botsolana.lab.ledger import Ledger, Phase, TokenState
from botsolana.lab.strategies import ExitReason, entry_blockers, exit_decision

from .helpers import CREATOR, LAB_CONFIG, FakeCurve

T0 = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
SOL_USD = Decimal(200)
MINT = "Mint111111111111111111111111111111111111111"
PADRE = LAB_CONFIG.strategies["padre_soon"].entry


def _hot_token(buyers: int = 30, sol_each: Decimal = Decimal(1)) -> tuple[Ledger, TokenState]:
    """Token com `buyers` compradores distintos de `sol_each` SOL, 1 por segundo."""
    ledger = Ledger(LAB_CONFIG.tracking)
    fake = FakeCurve(MINT, T0)
    ledger.apply(fake.create(), T0)
    token = None
    for i in range(buyers):
        at = T0 + timedelta(seconds=i + 1)
        token = ledger.apply(fake.buy(f"user{i}", sol_each, at), at)
    assert token is not None
    return ledger, token


def test_ledger_metrics_follow_the_trades() -> None:
    _ledger, token = _hot_token(buyers=10)
    assert token.seen_from_creation
    assert token.holders == 10
    assert token.trades == 10
    # Volume líquido das taxas (10 SOL menos 1,25%).
    assert Decimal("9.8") < token.volume_sol < Decimal(10)
    assert Decimal("0.12") < token.fees_sol < Decimal("0.13")
    assert token.progress_pct is not None
    assert token.progress_pct > 0
    assert token.dev_pct() == 0  # o criador não comprou


def test_sell_reduces_holder_balance_and_count() -> None:
    ledger = Ledger(LAB_CONFIG.tracking)
    fake = FakeCurve(MINT, T0)
    ledger.apply(fake.create(), T0)
    buy = fake.buy(CREATOR, Decimal(1), T0)
    ledger.apply(buy, T0)
    token = ledger.tokens[MINT]
    assert token.dev_pct() is not None
    assert token.dev_pct() > 0
    ledger.apply(fake.sell(CREATOR, buy.token_amount, T0), T0)
    assert token.holders == 0
    assert token.dev_pct() == 0


def test_tokens_not_seen_from_creation_are_ignored_unless_watched() -> None:
    ledger = Ledger(LAB_CONFIG.tracking)
    fake = FakeCurve(MINT, T0)
    assert ledger.apply(fake.buy("u", Decimal(1), T0), T0) is None
    ledger.watched.add(MINT)
    token = ledger.apply(fake.buy("u", Decimal(1), T0), T0)
    assert token is not None
    assert not token.seen_from_creation


def test_complete_moves_token_to_migrating() -> None:
    ledger, token = _hot_token(buyers=2)
    ledger.apply(CurveComplete(mint=MINT, timestamp=0), T0)
    assert token.phase is Phase.MIGRATING
    assert not token.tradable


def test_expire_keeps_tokens_with_positions() -> None:
    ledger, _ = _hot_token(buyers=2)
    later = T0 + timedelta(hours=2)
    assert ledger.expire(later, keep={MINT}) == 0
    assert ledger.expire(later, keep=set()) == 1
    assert MINT not in ledger.tokens


def test_window_measures_price_change_and_flow() -> None:
    _, token = _hot_token(buyers=30)
    change, buys, sells = token.window(T0 + timedelta(seconds=31), 10)
    assert buys == 10
    assert sells == 0
    assert change is not None
    assert change > 0


# ---------------------------------------------------------------- entrada


def test_padre_filter_accepts_a_hot_young_token() -> None:
    _, token = _hot_token(buyers=30)
    assert entry_blockers(token, PADRE, T0 + timedelta(seconds=31), SOL_USD) == []


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"max_age_minutes": "0.1"}, "idade_min"),
        ({"min_volume_usd": "999999"}, "volume_usd"),
        ({"min_market_cap_usd": "999999"}, "mcap_usd"),
        ({"min_holders": 31}, "holders"),
        ({"min_fees_sol": "1"}, "fees_sol"),
        ({"max_progress_pct": "1"}, "progresso_pct"),
        ({"max_top10_pct": "1"}, "top10_pct"),
        ({"min_net_buys": 100}, "compras_menos_vendas"),
        ({"max_price_change_pct": "10"}, "variacao_pct"),
        ({"min_drawdown_from_peak_pct": "10"}, "queda_do_pico_pct"),
    ],
)
def test_each_filter_blocks(override: dict[str, object], reason: str) -> None:
    _, token = _hot_token(buyers=30)
    filters = EntryFilters.model_validate({**PADRE.model_dump(), **override})
    blockers = entry_blockers(token, filters, T0 + timedelta(seconds=31), SOL_USD)
    assert any(b.startswith(reason) for b in blockers), blockers


def test_usd_filters_block_without_a_rate() -> None:
    _, token = _hot_token(buyers=30)
    assert entry_blockers(token, PADRE, T0 + timedelta(seconds=31), None)


def test_never_enters_tokens_without_full_history() -> None:
    _, token = _hot_token(buyers=30)
    token.seen_from_creation = False
    assert entry_blockers(token, EntryFilters(), T0, SOL_USD) == ["token não visto desde a criação"]


# ---------------------------------------------------------------- saída

RULES = ExitRules(
    stop_loss_pct=Decimal(25),
    take_profit_multiple=Decimal("1.5"),
    take_profit_sell_fraction=Decimal("0.5"),
    max_holding_minutes=Decimal(15),
    stale_exit_minutes=Decimal(3),
)


def _exit(
    multiple: str, held_min: int = 1, idle_s: int = 0, partial: bool = False
) -> ExitReason | None:
    decision = exit_decision(
        rules=RULES,
        multiple=Decimal(multiple),
        held=timedelta(minutes=held_min),
        since_last_trade=timedelta(seconds=idle_s),
        partial_done=partial,
    )
    return decision.reason if decision else None


def test_exit_rules_in_order() -> None:
    assert _exit("1.0") is None
    assert _exit("0.75") is ExitReason.STOP_LOSS
    assert _exit("0.76") is None
    assert _exit("1.5") is ExitReason.TAKE_PROFIT
    assert _exit("1.2", held_min=15) is ExitReason.TIME
    assert _exit("2.0", idle_s=180) is ExitReason.STALE  # sem trades vem antes de tudo
    assert _exit("1.0", partial=True) is ExitReason.BREAKEVEN
    assert _exit("1.6", partial=True) is None  # a parcial só acontece uma vez


def test_take_profit_sells_the_configured_fraction() -> None:
    decision = exit_decision(
        rules=RULES,
        multiple=Decimal(2),
        held=timedelta(0),
        since_last_trade=timedelta(0),
        partial_done=False,
    )
    assert decision is not None
    assert decision.fraction == Decimal("0.5")


def test_drawdown_from_peak_after_a_dump() -> None:
    ledger = Ledger(LAB_CONFIG.tracking)
    fake = FakeCurve(MINT, T0)
    ledger.apply(fake.create(), T0)
    buys = [fake.buy(f"u{i}", Decimal(2), T0) for i in range(10)]
    for trade in buys:
        ledger.apply(trade, T0)
    token = ledger.tokens[MINT]
    assert token.drawdown_pct == 0
    for i in range(5):  # metade dos compradores vende
        ledger.apply(fake.sell(f"u{i}", buys[i].token_amount, T0), T0)
    drawdown = token.drawdown_pct
    assert drawdown is not None
    assert 30 < drawdown < 80

    pullback = EntryFilters(
        min_drawdown_from_peak_pct=Decimal(20), max_drawdown_from_peak_pct=Decimal(90)
    )
    assert entry_blockers(token, pullback, T0, SOL_USD) == []
    crashed = EntryFilters(max_drawdown_from_peak_pct=Decimal(10))
    assert entry_blockers(token, crashed, T0, SOL_USD)[0].startswith("queda_do_pico_pct")

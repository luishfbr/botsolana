from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from botsolana.core.config import load_config
from botsolana.core.enums import ExitReason
from botsolana.paper.rules import (
    BankrollState,
    ExitDecision,
    MarketCheck,
    Position,
    bankroll_stop_hit,
    entry_blockers,
    exit_decision,
    next_trading_day,
    trade_size_sol,
    trading_day_start,
)

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml")
BANKROLL, ENTRY, EXIT = CONFIG.bankroll, CONFIG.entry, CONFIG.exit
RATE = Decimal("500")  # R$ 500 por SOL: R$ 180 = 0,36 SOL; R$ 10 = 0,02 SOL
NOW = datetime(2026, 11, 22, 15, 0, tzinfo=UTC)

FRESH = BankrollState(
    free_sol=Decimal("0.36"),
    open_cost_sol=Decimal(0),
    open_positions=0,
    trades_today=0,
    realized_today_brl=Decimal(0),
    stopped=False,
)
NEEDED = Decimal("0.0225")  # posição + custos da compra


def _blockers(state: BankrollState = FRESH, **over: Any) -> tuple[str, ...]:
    kwargs: dict[str, Any] = {
        "bankroll": BANKROLL,
        "entry": ENTRY,
        "sol_brl_rate": RATE,
        "needed_sol": NEEDED,
        "has_open_position": False,
        "price_impact_pct": Decimal("1.0"),
    }
    kwargs.update(over)
    return entry_blockers(state, **kwargs)


# ------------------------------------------------------------------ banca e entrada


def test_config_holds_the_business_rules() -> None:
    # Regras de negócio do documento e ADR 0023: mudar exige decisão do autor.
    assert (BANKROLL.total_brl, BANKROLL.fee_reserve_brl) == (Decimal(200), Decimal(20))
    assert BANKROLL.trade_size_brl == Decimal(10)
    assert (BANKROLL.max_open_positions, BANKROLL.max_trades_per_day) == (4, 5)
    assert (BANKROLL.max_daily_loss_brl, BANKROLL.stop_below_brl) == (Decimal(20), Decimal(100))
    assert ENTRY.max_price_impact_pct == Decimal("2.0")
    assert (EXIT.stop_loss_pct, EXIT.take_profit_multiple) == (Decimal(40), Decimal(2))
    assert (EXIT.take_profit_sell_fraction, EXIT.max_holding_hours) == (Decimal("0.5"), 6)
    assert EXIT.emergency_liquidity_drop_pct == Decimal(50)
    assert EXIT.emergency_liquidity_window_minutes == 5
    assert EXIT.sell_failed_after_no_route == 3


def test_fresh_bankroll_can_enter() -> None:
    assert _blockers() == ()


def test_trade_size_uses_the_rate_of_the_moment() -> None:
    assert trade_size_sol(BANKROLL, RATE) == Decimal("0.02")
    assert trade_size_sol(BANKROLL, Decimal("1000")) == Decimal("0.01")


@pytest.mark.parametrize(
    ("state_change", "reason"),
    [
        ({"open_positions": 4}, "máximo de posições abertas"),
        ({"trades_today": 5}, "máximo de trades do dia"),
        ({"realized_today_brl": Decimal("-20")}, "perda diária atingida"),
        # Capital preso em posições abertas: livre não cobre a posição, banca acima do stop.
        (
            {"free_sol": Decimal("0.02"), "open_cost_sol": Decimal("0.3")},
            "capital livre insuficiente",
        ),
        ({"stopped": True}, "stop da banca"),
    ],
)
def test_each_bankroll_limit_blocks_alone(state_change: dict[str, Any], reason: str) -> None:
    assert _blockers(replace(FRESH, **state_change)) == (reason,)


def test_limits_just_below_the_cap_still_allow_entry() -> None:
    state = replace(FRESH, open_positions=3, trades_today=4, realized_today_brl=Decimal("-19.99"))
    assert _blockers(state) == ()


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"has_open_position": True}, "já há posição aberta no token"),
        ({"price_impact_pct": Decimal("2.01")}, "impacto de preço acima do máximo"),
        ({"price_impact_pct": None}, "sem cotação"),
    ],
)
def test_token_rules_block_entry(over: dict[str, Any], reason: str) -> None:
    assert _blockers(**over) == (reason,)


def test_impact_exactly_at_the_limit_passes() -> None:
    assert _blockers(price_impact_pct=Decimal("2.0")) == ()


def test_bankroll_stop_counts_open_positions_at_cost() -> None:
    # R$ 100 = 0,2 SOL a R$ 500.
    below = replace(FRESH, free_sol=Decimal("0.15"), open_cost_sol=Decimal("0.0499"))
    at_stop = replace(FRESH, free_sol=Decimal("0.15"), open_cost_sol=Decimal("0.05"))
    assert bankroll_stop_hit(below, BANKROLL, RATE)
    assert not bankroll_stop_hit(at_stop, BANKROLL, RATE)
    assert "stop da banca" in _blockers(below)


def test_bankroll_stop_follows_the_sol_price() -> None:
    # O mesmo saldo em SOL vale menos em reais se o SOL cair.
    assert not bankroll_stop_hit(FRESH, BANKROLL, RATE)
    assert bankroll_stop_hit(FRESH, BANKROLL, Decimal("250"))


def test_trading_day_follows_brasilia() -> None:
    # 02:30 UTC de 22/11 ainda é 21/11 em Brasília (UTC-3).
    late = datetime(2026, 11, 22, 2, 30, tzinfo=UTC)
    assert trading_day_start(late, BANKROLL) == datetime(2026, 11, 21, 3, 0, tzinfo=UTC)
    assert next_trading_day(late, BANKROLL) == datetime(2026, 11, 22, 3, 0, tzinfo=UTC)
    assert trading_day_start(NOW, BANKROLL) == datetime(2026, 11, 22, 3, 0, tzinfo=UTC)


# ------------------------------------------------------------------ saída

POSITION = Position(entry_price_sol=Decimal("0.0001"), opened_at=NOW, partial_taken=False)
CALM = MarketCheck(
    sell_price_sol=Decimal("0.0001"),
    no_route_streak=0,
    pool_sol_now=Decimal(100),
    pool_sol_recent_max=Decimal(100),
    authority_active=False,
)


def _exit(
    market: MarketCheck = CALM, position: Position = POSITION, minutes: int = 10
) -> ExitDecision | None:
    return exit_decision(position, market, NOW + timedelta(minutes=minutes), EXIT)


def _price(value: str) -> MarketCheck:
    return replace(CALM, sell_price_sol=Decimal(value))


def test_calm_market_holds() -> None:
    assert _exit() is None


def test_stop_loss_at_minus_40_percent() -> None:
    assert _exit(_price("0.00006001")) is None
    assert _exit(_price("0.00006")) == ExitDecision(ExitReason.STOP_LOSS, Decimal(1))


def test_take_profit_sells_half_at_2x() -> None:
    assert _exit(_price("0.00019999")) is None
    assert _exit(_price("0.0002")) == ExitDecision(ExitReason.TAKE_PROFIT_PARTIAL, Decimal("0.5"))


def test_after_partial_the_stop_moves_to_entry_and_no_second_partial() -> None:
    after = replace(POSITION, partial_taken=True)
    assert _exit(_price("0.0003"), after) is None
    assert _exit(_price("0.00010001"), after) is None
    assert _exit(_price("0.0001"), after) == ExitDecision(ExitReason.BREAKEVEN_STOP, Decimal(1))


def test_time_exit_after_6_hours() -> None:
    assert _exit(minutes=6 * 60 - 1) is None
    assert _exit(minutes=6 * 60) == ExitDecision(ExitReason.TIME_EXIT, Decimal(1))


def test_time_exit_also_closes_the_rest_after_partial() -> None:
    # ADR 0023: nenhuma posição passa de 6h.
    after = replace(POSITION, partial_taken=True)
    assert _exit(_price("0.0003"), after, minutes=6 * 60) == ExitDecision(
        ExitReason.TIME_EXIT, Decimal(1)
    )


def test_emergency_on_liquidity_drop_over_50_percent() -> None:
    assert _exit(replace(CALM, pool_sol_now=Decimal(50))) is None  # exatamente 50%: ainda não
    assert _exit(replace(CALM, pool_sol_now=Decimal("49.9"))) == ExitDecision(
        ExitReason.EMERGENCY_LIQUIDITY, Decimal(1)
    )


def test_liquidity_rule_needs_both_snapshots() -> None:
    assert _exit(replace(CALM, pool_sol_now=None)) is None
    assert _exit(replace(CALM, pool_sol_recent_max=None, pool_sol_now=Decimal(1))) is None


def test_emergency_on_reactivated_authority() -> None:
    assert _exit(replace(CALM, authority_active=True)) == ExitDecision(
        ExitReason.EMERGENCY_AUTHORITY, Decimal(1)
    )


def test_sell_failed_only_after_consecutive_no_route_quotes() -> None:
    no_route = replace(CALM, sell_price_sol=None)
    assert _exit(replace(no_route, no_route_streak=2)) is None
    assert _exit(replace(no_route, no_route_streak=3)) == ExitDecision(
        ExitReason.SELL_FAILED, Decimal(1)
    )


def test_without_a_price_other_exits_wait() -> None:
    # Sem cotação não há preço efetivo: nem tempo nem emergência decidem sozinhos.
    no_route = replace(CALM, sell_price_sol=None, no_route_streak=1, authority_active=True)
    assert _exit(no_route, minutes=7 * 60) is None


def test_exit_priority_order() -> None:
    crash = replace(
        CALM,
        sell_price_sol=Decimal("0.00001"),
        pool_sol_now=Decimal(1),
        authority_active=True,
    )
    assert _exit(crash, minutes=7 * 60) == ExitDecision(ExitReason.EMERGENCY_AUTHORITY, Decimal(1))
    no_authority = replace(crash, authority_active=False)
    assert _exit(no_authority, minutes=7 * 60) == ExitDecision(
        ExitReason.EMERGENCY_LIQUIDITY, Decimal(1)
    )
    calm_pool = replace(no_authority, pool_sol_now=Decimal(100))
    assert _exit(calm_pool, minutes=7 * 60) == ExitDecision(ExitReason.STOP_LOSS, Decimal(1))

from decimal import Decimal

from botsolana.dashboard.metrics import max_drawdown, performance


def d(*values: str) -> list[Decimal]:
    return [Decimal(v) for v in values]


def test_no_trades_has_no_rates() -> None:
    result = performance([])
    assert result.trades == 0
    assert result.win_rate_pct is None
    assert result.expectancy is None
    assert result.total == 0


def test_win_rate_and_expectancy_after_costs() -> None:
    result = performance(d("3.20", "-1.10", "-1.10", "0.00"))
    assert result.wins == 1  # zero não é acerto
    assert result.win_rate_pct == Decimal(25)
    assert result.expectancy == Decimal("0.25")
    assert result.total == Decimal("1.00")


def test_only_losses_have_negative_expectancy() -> None:
    result = performance(d("-1", "-2"))
    assert result.win_rate_pct == 0
    assert result.expectancy == Decimal("-1.5")


def test_drawdown_uses_previous_peak() -> None:
    dd = max_drawdown(d("180", "200", "150", "190", "140", "210"))
    assert dd is not None
    assert (dd.peak, dd.trough) == (Decimal(200), Decimal(140))
    assert dd.pct == Decimal(30)


def test_drawdown_of_rising_curve_is_zero() -> None:
    dd = max_drawdown(d("100", "110", "120"))
    assert dd is not None
    assert dd.pct == 0


def test_drawdown_without_balances() -> None:
    assert max_drawdown([]) is None

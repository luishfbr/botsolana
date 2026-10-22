from datetime import timedelta
from decimal import Decimal

from botsolana.core.enums import CostKind, ExitReason
from botsolana.dashboard import formatting as fmt


def test_brazilian_number_format() -> None:
    assert fmt.brl(Decimal("1234.5")) == "R$ 1.234,50"
    assert fmt.brl(Decimal("-8.505")) == f"{fmt.MINUS}R$ 8,50"  # arredondamento bancário
    assert fmt.sol(Decimal("0.0123456789")) == "0,012346 SOL"
    assert fmt.sol(Decimal("-0.000005"), 9) == f"{fmt.MINUS}0,000005000 SOL"
    assert fmt.number(1234567) == "1.234.567"
    assert fmt.pct(Decimal("42.25")) == "42,2%"
    assert fmt.brl(None) == fmt.sol(None) == fmt.pct(None) == "—"


def test_duration() -> None:
    assert fmt.duration(timedelta(hours=73, minutes=5, seconds=59)) == "73h 05min"


def test_every_enum_has_a_label() -> None:
    assert set(fmt.EXIT_REASONS) == set(ExitReason)
    assert set(fmt.COST_KINDS) == set(CostKind)

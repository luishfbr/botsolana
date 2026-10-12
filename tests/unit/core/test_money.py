from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from botsolana.core.money import (
    MoneyError,
    StrictDecimal,
    brl_to_sol,
    lamports_to_sol,
    quantize_brl,
    sol_to_brl,
    sol_to_lamports,
    to_decimal,
)


@pytest.mark.parametrize(("raw", "expected"), [("10.50", "10.50"), (" 3 ", "3"), (7, "7")])
def test_to_decimal_accepts_exact_inputs(raw: object, expected: str) -> None:
    assert to_decimal(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [0.1, True, "abc", "NaN", "Infinity", None, [1]])
def test_to_decimal_rejects_unsafe_inputs(raw: object) -> None:
    with pytest.raises(MoneyError):
        to_decimal(raw)


def test_brl_sol_round_trip_uses_given_rate() -> None:
    rate = Decimal("850.00")
    sol = brl_to_sol(Decimal("10.00"), rate)
    assert sol == Decimal("0.011764705")  # truncado em lamports
    assert sol_to_brl(sol, rate) == Decimal("10.00")


def test_brl_to_sol_never_rounds_up() -> None:
    assert brl_to_sol(Decimal("2"), Decimal("3")) == Decimal("0.666666666")


@pytest.mark.parametrize("rate", ["0", "-1"])
def test_conversion_rejects_non_positive_rate(rate: str) -> None:
    with pytest.raises(MoneyError):
        brl_to_sol(Decimal("10"), Decimal(rate))


def test_quantize_brl_is_bankers_rounding() -> None:
    assert quantize_brl(Decimal("0.125")) == Decimal("0.12")
    assert quantize_brl(Decimal("0.135")) == Decimal("0.14")


def test_lamports_round_trip() -> None:
    assert sol_to_lamports(Decimal("1.5")) == 1_500_000_000
    assert lamports_to_sol(2_039_280) == Decimal("0.00203928")


def test_strict_decimal_in_pydantic_rejects_float() -> None:
    class Model(BaseModel):
        amount: StrictDecimal

    assert Model(amount="1.10").amount == Decimal("1.10")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Model(amount=1.1)  # type: ignore[arg-type]

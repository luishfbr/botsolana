from decimal import Decimal

import pytest

from botsolana.lab import curve

START = curve.Reserves(
    sol=30_000_000_000, tokens=1_073_000_000_000_000, real_sol=0, real_tokens=793_100_000_000_000
)


def test_initial_price_and_market_cap_match_pump_fun() -> None:
    # 30 SOL / 1,073 bi de tokens: mcap inicial de ~27,96 SOL.
    assert curve.market_cap_sol(START).quantize(Decimal("0.01")) == Decimal("27.96")


def test_buy_charges_fee_on_top_and_follows_constant_product() -> None:
    swap = curve.buy(START, 1_012_500_000, fee_bps=125)  # 1 SOL líquido + 1,25%
    assert swap.fee == 12_500_000
    net = 1_000_000_000
    assert swap.tokens == START.tokens * net // (START.sol + net)


def test_round_trip_loses_fees_and_never_gains() -> None:
    bought = curve.buy(START, 250_000_000, fee_bps=125)
    after = curve.Reserves(
        sol=START.sol + bought.sol - bought.fee,
        tokens=START.tokens - bought.tokens,
        real_sol=bought.sol - bought.fee,
        real_tokens=START.real_tokens - bought.tokens if START.real_tokens else None,
    )
    sold = curve.sell(after, bought.tokens, fee_bps=125)
    assert sold.sol < 250_000_000
    # Perde as duas taxas (~2,5%) e o arredondamento, nada além.
    assert sold.sol > 250_000_000 * 0.97


def test_sell_is_capped_by_real_sol_reserves() -> None:
    reserves = curve.Reserves(sol=100_000_000_000, tokens=1_000, real_sol=5, real_tokens=0)
    assert curve.sell(reserves, 1_000_000, fee_bps=0).sol == 5


def test_buy_is_capped_by_real_token_reserves() -> None:
    reserves = curve.Reserves(sol=30, tokens=1_000_000, real_sol=0, real_tokens=10)
    assert curve.buy(reserves, 1_000_000_000, fee_bps=0).tokens == 10


def test_progress_goes_from_zero_to_hundred() -> None:
    assert curve.progress_pct(793_100_000_000_000) == 0
    assert curve.progress_pct(0) == 100
    assert curve.progress_pct(396_550_000_000_000) == 50


@pytest.mark.parametrize("amount", [0, -1])
def test_rejects_non_positive_amounts(amount: int) -> None:
    with pytest.raises(ValueError, match="positivo"):
        curve.buy(START, amount, fee_bps=0)
    with pytest.raises(ValueError, match="positivo"):
        curve.sell(START, amount, fee_bps=0)

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from botsolana.core.config import CostsConfig, load_config
from botsolana.core.enums import CostKind
from botsolana.paper.costs import buy_costs, sell_costs, total_sol

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml").costs
POSITION = Decimal("0.019")  # ~R$ 10


def _by_kind(costs: tuple[Any, ...]) -> dict[CostKind, Decimal]:
    return {c.kind: c.sol_amount for c in costs}


def test_config_holds_the_values_chosen_by_the_author() -> None:
    # Parâmetros de custo (ADR 0022): mudar aqui exige decisão do autor.
    assert CONFIG.priority_fee_sol == Decimal("0.0001")
    assert CONFIG.slippage_penalty_pct == Decimal("1.0")
    assert (CONFIG.network_fee_lamports, CONFIG.signatures_per_tx) == (5000, 1)
    assert CONFIG.token_account_rent_sol == Decimal("0.00203928")


def test_buy_pays_network_priority_rent_and_penalty() -> None:
    assert _by_kind(buy_costs(POSITION, CONFIG)) == {
        CostKind.NETWORK: Decimal("0.000005000"),
        CostKind.PRIORITY: Decimal("0.000100000"),
        CostKind.RENT: Decimal("0.002039280"),
        CostKind.SLIPPAGE_PENALTY: Decimal("0.000190000"),
    }


def test_total_sell_refunds_the_rent() -> None:
    costs = _by_kind(sell_costs(Decimal("0.02"), CONFIG, closes_account=True))
    assert costs[CostKind.RENT_REFUND] == Decimal("-0.002039280")
    assert costs[CostKind.SLIPPAGE_PENALTY] == Decimal("0.000200000")
    assert CostKind.RENT not in costs


def test_partial_sell_keeps_the_account_open() -> None:
    costs = _by_kind(sell_costs(Decimal("0.02"), CONFIG, closes_account=False))
    assert set(costs) == {CostKind.NETWORK, CostKind.PRIORITY, CostKind.SLIPPAGE_PENALTY}


def test_round_trip_costs_without_the_quote() -> None:
    # Rede + prioridade dos dois lados + 1% por lado; o aluguel volta.
    trip = buy_costs(POSITION, CONFIG) + sell_costs(POSITION, CONFIG, closes_account=True)
    assert total_sol(trip) == Decimal("0.000590000")  # ~3,1% de 0,019 SOL


def test_costs_never_use_float() -> None:
    for cost in buy_costs(POSITION, CONFIG):
        assert isinstance(cost.sol_amount, Decimal)


@pytest.mark.parametrize("bad", [Decimal(0), Decimal("-0.01")])
def test_buy_requires_positive_amount(bad: Decimal) -> None:
    with pytest.raises(ValueError, match="positivo"):
        buy_costs(bad, CONFIG)


def test_sell_rejects_negative_amount() -> None:
    with pytest.raises(ValueError, match="negativo"):
        sell_costs(Decimal("-1"), CONFIG, closes_account=True)


@pytest.mark.parametrize(
    "change",
    [
        {"priority_fee_sol": "-0.0001"},
        {"token_account_rent_sol": "0"},
        {"slippage_penalty_pct": "101"},
        {"slippage_penalty_pct": "-1"},
        {"signatures_per_tx": 0},
        {"network_fee_lamports": -1},
    ],
)
def test_invalid_costs_are_rejected(change: dict[str, Any]) -> None:
    data = {**CONFIG.model_dump(mode="json"), **change}
    with pytest.raises(ValidationError):
        CostsConfig.model_validate(data)

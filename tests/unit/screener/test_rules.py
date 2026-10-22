from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from botsolana.core.config import ScreenerConfig, load_config
from botsolana.screener.rules import (
    RULES_VERSION,
    Criterion,
    Outcome,
    ScreenerInput,
    evaluate,
    screener_version,
)

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml").screener

GOOD = ScreenerInput(
    mint_authority_revoked=True,
    freeze_authority_revoked=True,
    pool_sol=Decimal("25"),
    top10_pct_adjusted=Decimal("12.5"),
    creator_pct=Decimal("0"),
    insider_pct=Decimal("0"),
    insider_networks=0,
    token_extensions=("metadataPointer", "tokenMetadata"),
    snapshot_age_seconds=20,
)


def _outcome(data: ScreenerInput, criterion: Criterion) -> Outcome:
    return next(r.outcome for r in evaluate(data, CONFIG).results if r.criterion is criterion)


def test_config_holds_the_thresholds_chosen_by_the_author() -> None:
    # Parâmetros de risco (CLAUDE.md §1): mudar aqui exige decisão do autor.
    assert CONFIG.max_age_minutes == 120
    assert CONFIG.min_liquidity_sol == Decimal("10")
    assert CONFIG.max_top10_pct == Decimal("30")
    assert CONFIG.max_creator_pct == Decimal("5")
    assert CONFIG.max_insider_pct == Decimal("10")
    assert CONFIG.max_insider_networks == 0
    assert CONFIG.allowed_token_extensions == ("metadataPointer", "tokenMetadata")
    assert CONFIG.max_snapshot_age_seconds == 180


def test_token_meeting_every_criterion_is_approved() -> None:
    evaluation = evaluate(GOOD, CONFIG)
    assert evaluation.approved
    assert evaluation.blocking == ()
    assert {r.criterion for r in evaluation.results} == set(Criterion)


@pytest.mark.parametrize(
    ("change", "criterion"),
    [
        ({"mint_authority_revoked": False}, Criterion.MINT_AUTHORITY),
        ({"freeze_authority_revoked": False}, Criterion.FREEZE_AUTHORITY),
        ({"pool_sol": Decimal("9.999")}, Criterion.LIQUIDITY),
        ({"top10_pct_adjusted": Decimal("30.0001")}, Criterion.TOP10),
        ({"creator_pct": Decimal("5.01")}, Criterion.CREATOR),
        ({"insider_pct": Decimal("10.5")}, Criterion.INSIDER_PCT),
        ({"insider_networks": 1}, Criterion.INSIDER_NETWORKS),
        ({"token_extensions": ("metadataPointer", "permanentDelegate")}, Criterion.EXTENSIONS),
        ({"token_extensions": ("someFutureExtension",)}, Criterion.EXTENSIONS),
        ({"snapshot_age_seconds": 181}, Criterion.SNAPSHOT_AGE),
    ],
)
def test_each_criterion_alone_rejects(change: dict[str, Any], criterion: Criterion) -> None:
    evaluation = evaluate(replace(GOOD, **change), CONFIG)
    assert not evaluation.approved
    assert [(r.criterion, r.outcome) for r in evaluation.blocking] == [(criterion, Outcome.FAIL)]


@pytest.mark.parametrize(
    ("field", "criterion"),
    [
        ("mint_authority_revoked", Criterion.MINT_AUTHORITY),
        ("freeze_authority_revoked", Criterion.FREEZE_AUTHORITY),
        ("pool_sol", Criterion.LIQUIDITY),
        ("top10_pct_adjusted", Criterion.TOP10),
        ("creator_pct", Criterion.CREATOR),
        ("insider_pct", Criterion.INSIDER_PCT),
        ("insider_networks", Criterion.INSIDER_NETWORKS),
        ("token_extensions", Criterion.EXTENSIONS),
        ("snapshot_age_seconds", Criterion.SNAPSHOT_AGE),
    ],
)
def test_missing_data_never_approves(field: str, criterion: Criterion) -> None:
    evaluation = evaluate(replace(GOOD, **{field: None}), CONFIG)
    assert not evaluation.approved
    assert [(r.criterion, r.outcome) for r in evaluation.blocking] == [(criterion, Outcome.UNKNOWN)]


@pytest.mark.parametrize(
    ("change", "criterion"),
    [
        ({"pool_sol": Decimal("10")}, Criterion.LIQUIDITY),
        ({"top10_pct_adjusted": Decimal("30")}, Criterion.TOP10),
        ({"creator_pct": Decimal("5")}, Criterion.CREATOR),
        ({"insider_pct": Decimal("10")}, Criterion.INSIDER_PCT),
        ({"snapshot_age_seconds": 180}, Criterion.SNAPSHOT_AGE),
    ],
)
def test_value_exactly_at_the_limit_passes(change: dict[str, Any], criterion: Criterion) -> None:
    assert _outcome(replace(GOOD, **change), criterion) is Outcome.PASS


def test_token_without_extensions_passes() -> None:
    assert _outcome(replace(GOOD, token_extensions=()), Criterion.EXTENSIONS) is Outcome.PASS


def test_blocked_extensions_are_listed() -> None:
    data = replace(GOOD, token_extensions=("transferHook", "metadataPointer", "permanentDelegate"))
    criteria = evaluate(data, CONFIG).as_json()
    assert criteria["allowed_token_extensions"] == {
        "outcome": "fail",
        "value": "permanentDelegate,transferHook",
        "limit": "metadataPointer,tokenMetadata",
    }


def test_criteria_json_keeps_value_and_limit() -> None:
    data = replace(GOOD, mint_authority_revoked=False, creator_pct=None)
    criteria = evaluate(data, CONFIG).as_json()

    assert criteria["mint_authority_revoked"] == {
        "outcome": "fail",
        "value": "ativa",
        "limit": "revogada",
    }
    assert criteria["max_creator_pct"] == {"outcome": "unknown", "value": None, "limit": "5"}
    assert criteria["min_liquidity_sol"] == {"outcome": "pass", "value": "25", "limit": "10"}


def test_version_changes_with_the_thresholds() -> None:
    version = screener_version(CONFIG)
    assert version.startswith(f"{RULES_VERSION}+")
    assert screener_version(CONFIG) == version
    stricter = CONFIG.model_copy(update={"max_top10_pct": Decimal("20")})
    assert screener_version(stricter) != version
    slower = CONFIG.model_copy(update={"tick_seconds": 30})
    assert screener_version(slower) == version  # operacional: não muda a versão


@pytest.mark.parametrize(
    "change",
    [
        {"min_liquidity_sol": "0"},
        {"max_top10_pct": "0"},
        {"max_top10_pct": "101"},
        {"max_creator_pct": "-1"},
        {"max_insider_pct": "100.1"},
        {"max_insider_networks": -1},
        {"max_age_minutes": 0},
        {"max_snapshot_age_seconds": 0},
    ],
)
def test_invalid_thresholds_are_rejected(change: dict[str, Any]) -> None:
    data = {**CONFIG.model_dump(mode="json"), **change}
    with pytest.raises(ValidationError):
        ScreenerConfig.model_validate(data)

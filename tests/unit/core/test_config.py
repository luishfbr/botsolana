import copy
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from botsolana.core.config import AppConfig, ConfigError, load_config

REPO_CONFIG = Path(__file__).resolve().parents[3] / "config" / "config.yaml"


@pytest.fixture
def raw() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(REPO_CONFIG.read_text(encoding="utf-8"))
    return data


def _write(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _with(raw: dict[str, Any], section: str, **changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(raw)
    data[section].update(changes)
    return data


def test_repository_config_is_valid() -> None:
    config = load_config(REPO_CONFIG)
    assert config.bankroll.total_brl == Decimal("200.00")
    assert config.bankroll.trading_capital_brl == Decimal("180.00")
    assert config.entry.max_price_impact_pct == Decimal("2.0")


def test_phase_0_gate_is_the_one_chosen_by_the_author() -> None:
    # Gate da Fase 0 reduzido de 72h para 4h seguidas (ADR 0019).
    assert load_config(REPO_CONFIG).dashboard.gate_continuous_hours == 4


def test_config_is_immutable() -> None:
    config = load_config(REPO_CONFIG)
    with pytest.raises(ValueError, match="frozen"):
        config.bankroll.total_brl = Decimal("1000")  # type: ignore[misc]


@pytest.mark.parametrize(
    ("section", "changes", "message"),
    [
        ("bankroll", {"total_brl": "500.00"}, "total_brl acima do teto"),
        ("bankroll", {"trade_size_brl": "50.00"}, "trade_size_brl acima do teto"),
        ("bankroll", {"max_open_positions": 10}, "max_open_positions acima do teto"),
        ("bankroll", {"max_trades_per_day": 20}, "max_trades_per_day acima do teto"),
        ("bankroll", {"max_daily_loss_brl": "100.00"}, "max_daily_loss_brl acima do teto"),
        ("bankroll", {"fee_reserve_brl": "5.00"}, "fee_reserve_brl abaixo do mínimo"),
        ("bankroll", {"stop_below_brl": "50.00"}, "stop_below_brl abaixo do mínimo"),
        ("bankroll", {"daily_reset_timezone": "Mars/Olympus"}, "timezone desconhecido"),
        ("entry", {"max_price_impact_pct": "30"}, "teto de segurança"),
        ("exit", {"stop_loss_pct": "100"}, "não ter corte de perda"),
        ("exit", {"take_profit_multiple": "1"}, "maior que 1"),
        ("exit", {"take_profit_sell_fraction": "1.5"}, r"\(0, 1\]"),
    ],
)
def test_unsafe_values_are_rejected(
    tmp_path: Path, raw: dict[str, Any], section: str, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_config(_write(tmp_path, _with(raw, section, **changes)))


def test_more_conservative_values_are_accepted(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = _with(raw, "bankroll", trade_size_brl="5.00", max_open_positions=2, stop_below_brl="150")
    config = load_config(_write(tmp_path, data))
    assert config.bankroll.trade_size_brl == Decimal("5.00")


def test_float_money_in_yaml_is_rejected(tmp_path: Path, raw: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="float"):
        load_config(_write(tmp_path, _with(raw, "bankroll", total_brl=200.0)))


def test_unknown_field_is_rejected(tmp_path: Path, raw: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="Extra inputs"):
        load_config(_write(tmp_path, _with(raw, "bankroll", trade_sise_brl="10")))


def test_missing_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="não foi possível ler"):
        load_config(tmp_path / "missing.yaml")


def test_snapshot_interval_by_age() -> None:
    collector = load_config(REPO_CONFIG).collector
    assert collector.interval_for_age_hours(Decimal("0.5")) == 60
    assert collector.interval_for_age_hours(Decimal("2")) == 900
    assert collector.interval_for_age_hours(Decimal("48")) == 3600
    assert collector.interval_for_age_hours(Decimal("500")) == 86400


def test_schedule_must_be_increasing(tmp_path: Path, raw: dict[str, Any]) -> None:
    schedule = list(reversed(raw["collector"]["snapshot_schedule"]))
    with pytest.raises(ConfigError, match="ordem crescente"):
        load_config(_write(tmp_path, _with(raw, "collector", snapshot_schedule=schedule)))


def test_app_config_schema_version_is_pinned(raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["schema_version"] = 2
    with pytest.raises(ValueError, match="schema_version"):
        AppConfig.model_validate(data)


def test_websocket_must_be_encrypted(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["providers"]["pumpportal"]["ws_url"] = "ws://pumpportal.fun/api/data"
    with pytest.raises(ConfigError, match="wss://"):
        load_config(_write(tmp_path, data))


def test_http_providers_must_use_https(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["providers"]["dexscreener"]["base_url"] = "http://api.dexscreener.com"
    with pytest.raises(ConfigError, match="https://"):
        load_config(_write(tmp_path, data))


def test_dexscreener_batch_is_capped_at_api_limit(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["providers"]["dexscreener"]["batch_size"] = 31
    with pytest.raises(ConfigError, match="batch_size"):
        load_config(_write(tmp_path, data))


def _windows(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"start": start, "end": end} for start, end in pairs]


@pytest.mark.parametrize(
    ("windows", "message"),
    [
        (_windows(("2026-11-01T00:00:00Z", "2026-11-03T00:00:00Z")), "curta demais"),
        (
            _windows(
                ("2026-11-01T00:00:00Z", "2026-11-11T00:00:00Z"),
                ("2026-11-10T00:00:00Z", "2026-11-20T00:00:00Z"),
            ),
            "sobreposição",
        ),
        (_windows(("2026-11-01T00:00:00", "2026-11-11T00:00:00")), "timezone"),
    ],
)
def test_invalid_collection_windows(
    tmp_path: Path, raw: dict[str, Any], windows: list[dict[str, str]], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_config(_write(tmp_path, _with(raw, "collector", windows=windows)))


def test_windows_are_utc(tmp_path: Path, raw: dict[str, Any]) -> None:
    windows = _windows(("2026-11-01T00:00:00-03:00", "2026-11-11T00:00:00-03:00"))
    config = load_config(_write(tmp_path, _with(raw, "collector", windows=windows)))
    assert config.collector.windows[0].start.isoformat() == "2026-11-01T03:00:00+00:00"


def test_detection_cutoff_must_cover_onchain_tracking(tmp_path: Path, raw: dict[str, Any]) -> None:
    rules = {"stop_detection_before_end_hours": 24, "stop_entries_before_end_hours": 6}
    with pytest.raises(ConfigError, match="última faixa on-chain"):
        load_config(_write(tmp_path, _with(raw, "collector", window_rules=rules)))


def test_holder_count_points_within_onchain_schedule(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["collector"]["onchain"]["holder_count_at_hours"] = [0, 72]
    with pytest.raises(ConfigError, match="holder_count_at_hours"):
        load_config(_write(tmp_path, data))


def test_excluded_owners_must_be_valid_addresses(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["collector"]["onchain"]["excluded_owners"] = {"not-an-address": "x"}
    with pytest.raises(ConfigError, match="endereço Solana inválido"):
        load_config(_write(tmp_path, data))


def test_helius_url_must_use_https(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["providers"]["helius"]["rpc_url"] = "http://mainnet.helius-rpc.com/"
    with pytest.raises(ConfigError, match="https://"):
        load_config(_write(tmp_path, data))


def test_test_wallet_can_be_disabled(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["collector"]["test_wallet"]["address"] = None
    assert load_config(_write(tmp_path, data)).collector.test_wallet.address is None


def test_test_wallet_accepts_only_a_public_address(tmp_path: Path, raw: dict[str, Any]) -> None:
    data = copy.deepcopy(raw)
    data["collector"]["test_wallet"]["address"] = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    assert load_config(_write(tmp_path, data)).collector.test_wallet.address is not None
    # Uma chave privada em base58 tem 87-88 caracteres: não passa como endereço.
    data["collector"]["test_wallet"]["address"] = "5" * 88
    with pytest.raises(ConfigError, match="endereço Solana inválido"):
        load_config(_write(tmp_path, data))

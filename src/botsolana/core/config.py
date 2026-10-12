"""Configuração de negócio: leitura e validação de `config/config.yaml`.

- Campos desconhecidos são erro (evita parâmetro digitado errado sendo ignorado).
- Dinheiro e percentuais só como string/int no YAML (nunca float).
- Os tetos de `limits.py` são aplicados aqui: configuração acima do teto não sobe.
- Os objetos são imutáveis depois de carregados.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from botsolana.core import limits
from botsolana.core.money import StrictDecimal


class ConfigError(ValueError):
    """Configuração inválida ou acima dos tetos de segurança."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _percent(value: Decimal, field: str, *, allow_zero: bool = False) -> Decimal:
    lower_ok = value >= 0 if allow_zero else value > 0
    if not (lower_ok and value <= 100):
        raise ValueError(f"{field} deve estar entre 0 e 100: {value}")
    return value


class BankrollConfig(_Frozen):
    total_brl: StrictDecimal
    fee_reserve_brl: StrictDecimal
    trade_size_brl: StrictDecimal
    max_open_positions: int = Field(ge=1)
    max_trades_per_day: int = Field(ge=1)
    max_daily_loss_brl: StrictDecimal
    stop_below_brl: StrictDecimal
    daily_reset_timezone: str

    @field_validator("daily_reset_timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"timezone desconhecido: {value}") from exc
        return value

    @property
    def trading_capital_brl(self) -> Decimal:
        """Capital que gira entre operações (banca menos reserva)."""
        return self.total_brl - self.fee_reserve_brl

    @property
    def reset_zone(self) -> ZoneInfo:
        return ZoneInfo(self.daily_reset_timezone)

    @model_validator(mode="after")
    def _within_safety_caps(self) -> Self:
        problems: list[str] = []
        positives = {
            "total_brl": self.total_brl,
            "fee_reserve_brl": self.fee_reserve_brl,
            "trade_size_brl": self.trade_size_brl,
            "max_daily_loss_brl": self.max_daily_loss_brl,
            "stop_below_brl": self.stop_below_brl,
        }
        problems += [f"{name} deve ser positivo" for name, v in positives.items() if v <= 0]

        caps = [
            (self.total_brl > limits.MAX_BANKROLL_BRL, "total_brl", limits.MAX_BANKROLL_BRL),
            (
                self.trade_size_brl > limits.MAX_TRADE_SIZE_BRL,
                "trade_size_brl",
                limits.MAX_TRADE_SIZE_BRL,
            ),
            (
                self.max_open_positions > limits.MAX_OPEN_POSITIONS,
                "max_open_positions",
                limits.MAX_OPEN_POSITIONS,
            ),
            (
                self.max_trades_per_day > limits.MAX_TRADES_PER_DAY,
                "max_trades_per_day",
                limits.MAX_TRADES_PER_DAY,
            ),
            (
                self.max_daily_loss_brl > limits.MAX_DAILY_LOSS_BRL,
                "max_daily_loss_brl",
                limits.MAX_DAILY_LOSS_BRL,
            ),
        ]
        problems += [f"{name} acima do teto de segurança ({cap})" for hit, name, cap in caps if hit]

        if self.fee_reserve_brl < limits.MIN_FEE_RESERVE_BRL:
            problems.append(
                f"fee_reserve_brl abaixo do mínimo de segurança ({limits.MIN_FEE_RESERVE_BRL})"
            )
        if self.stop_below_brl < limits.MIN_STOP_BELOW_BRL:
            problems.append(
                f"stop_below_brl abaixo do mínimo de segurança ({limits.MIN_STOP_BELOW_BRL})"
            )
        if self.stop_below_brl >= self.total_brl:
            problems.append("stop_below_brl deve ser menor que total_brl")
        if self.trading_capital_brl <= 0:
            problems.append("fee_reserve_brl consome a banca inteira")
        elif self.trade_size_brl * self.max_open_positions > self.trading_capital_brl:
            problems.append("trade_size_brl * max_open_positions ultrapassa o capital de trade")

        if problems:
            raise ValueError("; ".join(problems))
        return self


class EntryConfig(_Frozen):
    max_price_impact_pct: StrictDecimal

    @field_validator("max_price_impact_pct")
    @classmethod
    def _cap(cls, value: Decimal) -> Decimal:
        _percent(value, "max_price_impact_pct")
        if value > limits.MAX_PRICE_IMPACT_PCT:
            raise ValueError(
                f"max_price_impact_pct acima do teto de segurança ({limits.MAX_PRICE_IMPACT_PCT})"
            )
        return value


class ExitConfig(_Frozen):
    stop_loss_pct: StrictDecimal
    take_profit_multiple: StrictDecimal
    take_profit_sell_fraction: StrictDecimal
    max_holding_hours: int = Field(ge=1)
    emergency_liquidity_drop_pct: StrictDecimal
    emergency_liquidity_window_minutes: int = Field(ge=1)

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        _percent(self.stop_loss_pct, "stop_loss_pct")
        _percent(self.emergency_liquidity_drop_pct, "emergency_liquidity_drop_pct")
        if self.stop_loss_pct >= 100:
            raise ValueError("stop_loss_pct de 100% equivale a não ter corte de perda")
        if self.take_profit_multiple <= 1:
            raise ValueError("take_profit_multiple deve ser maior que 1")
        if not (0 < self.take_profit_sell_fraction <= 1):
            raise ValueError("take_profit_sell_fraction deve estar em (0, 1]")
        return self


class SnapshotTier(_Frozen):
    until_age_hours: int = Field(ge=1)
    interval_seconds: int = Field(ge=10)


class CollectorConfig(_Frozen):
    snapshot_schedule: tuple[SnapshotTier, ...] = Field(min_length=1)
    long_tail_interval_seconds: int = Field(ge=60)
    snapshot_tick_seconds: int = Field(ge=1, le=60)
    dead_liquidity_sol: StrictDecimal

    @model_validator(mode="after")
    def _schedule_increasing(self) -> Self:
        ages = [t.until_age_hours for t in self.snapshot_schedule]
        if ages != sorted(ages) or len(set(ages)) != len(ages):
            raise ValueError("snapshot_schedule deve estar em ordem crescente de until_age_hours")
        if self.dead_liquidity_sol < 0:
            raise ValueError("dead_liquidity_sol não pode ser negativo")
        return self

    def interval_for_age_hours(self, age_hours: Decimal) -> int:
        """Intervalo de snapshot para a idade do token.

        Depois da última faixa, vale o intervalo de cauda longa: o token só
        deixa de ser monitorado quando morre (liquidez zerada).
        """
        for tier in self.snapshot_schedule:
            if age_hours < tier.until_age_hours:
                return tier.interval_seconds
        return self.long_tail_interval_seconds


class PumpPortalConfig(_Frozen):
    ws_url: str
    reconnect_initial_seconds: int = Field(ge=1)
    reconnect_max_seconds: int = Field(ge=1)
    ping_interval_seconds: int = Field(ge=5)

    @field_validator("ws_url")
    @classmethod
    def _secure_websocket(cls, value: str) -> str:
        if not value.startswith("wss://"):
            raise ValueError("ws_url deve usar wss:// (conexão criptografada)")
        return value

    @model_validator(mode="after")
    def _backoff_range(self) -> Self:
        if self.reconnect_max_seconds < self.reconnect_initial_seconds:
            raise ValueError("reconnect_max_seconds deve ser >= reconnect_initial_seconds")
        return self


def _require_https(value: str) -> str:
    if not value.startswith("https://"):
        raise ValueError("URLs de provedores devem usar https://")
    return value


class DexScreenerConfig(_Frozen):
    base_url: str
    max_requests_per_minute: int = Field(ge=1, le=300)
    batch_size: int = Field(ge=1, le=30)
    timeout_seconds: int = Field(ge=1, le=60)

    _https = field_validator("base_url")(_require_https)


class SolBrlConfig(_Frozen):
    binance_url: str
    coingecko_url: str
    cache_seconds: int = Field(ge=1, le=600)
    timeout_seconds: int = Field(ge=1, le=60)

    _https = field_validator("binance_url", "coingecko_url")(_require_https)


class ProvidersConfig(_Frozen):
    pumpportal: PumpPortalConfig
    dexscreener: DexScreenerConfig
    sol_brl: SolBrlConfig


class FiscalConfig(_Frozen):
    monthly_exempt_sales_limit_brl: StrictDecimal
    alert_thresholds_pct: tuple[StrictDecimal, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        if self.monthly_exempt_sales_limit_brl <= 0:
            raise ValueError("monthly_exempt_sales_limit_brl deve ser positivo")
        for pct in self.alert_thresholds_pct:
            _percent(pct, "alert_thresholds_pct")
        if list(self.alert_thresholds_pct) != sorted(self.alert_thresholds_pct):
            raise ValueError("alert_thresholds_pct deve estar em ordem crescente")
        return self


class AppConfig(_Frozen):
    schema_version: Literal[1]
    bankroll: BankrollConfig
    entry: EntryConfig
    exit: ExitConfig
    collector: CollectorConfig
    providers: ProvidersConfig
    fiscal: FiscalConfig


def load_config(path: Path) -> AppConfig:
    """Carrega e valida a configuração. Qualquer problema impede o sistema de iniciar."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"não foi possível ler {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido em {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} deve conter um mapeamento no topo")
    try:
        return AppConfig.model_validate(raw)
    except ValueError as exc:
        raise ConfigError(f"configuração inválida em {path}:\n{exc}") from exc

"""Configuração de negócio: leitura e validação de `config/config.yaml`.

- Campos desconhecidos são erro (evita parâmetro digitado errado sendo ignorado).
- Dinheiro e percentuais só como string/int no YAML (nunca float).
- Os tetos de `limits.py` são aplicados aqui: configuração acima do teto não sobe.
- Os objetos são imutáveis depois de carregados.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from botsolana.core import limits
from botsolana.core.clock import ensure_utc
from botsolana.core.money import StrictDecimal
from botsolana.core.solana import SolanaAddress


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
    # RF3.4 (ADR 0023): cotações seguidas sem rota até declarar venda impossível.
    sell_failed_after_no_route: int = Field(ge=1, le=20)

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


class CostsConfig(_Frozen):
    """Custos estimados de cada execução simulada (RF3.3; ADR 0022)."""

    network_fee_lamports: int = Field(ge=0)
    signatures_per_tx: int = Field(ge=1)
    priority_fee_sol: StrictDecimal
    token_account_rent_sol: StrictDecimal
    slippage_penalty_pct: StrictDecimal

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        if self.priority_fee_sol < 0:
            raise ValueError("priority_fee_sol não pode ser negativa")
        if self.token_account_rent_sol <= 0:
            raise ValueError("token_account_rent_sol deve ser positivo")
        _percent(self.slippage_penalty_pct, "slippage_penalty_pct", allow_zero=True)
        return self


class PaperConfig(_Frozen):
    """Serviço de paper trading (RF3; ADR 0024)."""

    # ADR 0021: sinal de entrada depois do screener; novos sinais entram por ADR.
    entry_signal: Literal["screener_only"]
    # Só a primeira aprovação, e só se for recente: um reinício não entra em aprovação velha.
    max_approval_age_seconds: int = Field(ge=10, le=600)
    # Checagem de saídas e entradas (ADR 0023).
    tick_seconds: int = Field(ge=5, le=300)


class SnapshotTier(_Frozen):
    until_age_hours: int = Field(ge=1)
    interval_seconds: int = Field(ge=10)


def _check_increasing(tiers: tuple[SnapshotTier, ...], field: str) -> None:
    ages = [t.until_age_hours for t in tiers]
    if ages != sorted(ages) or len(set(ages)) != len(ages):
        raise ValueError(f"{field} deve estar em ordem crescente de until_age_hours")


class CollectionWindow(_Frozen):
    """Bloco contínuo de coleta completa (ADR 0006). Horários em UTC."""

    start: AwareDatetime
    end: AwareDatetime

    @field_validator("start", "end")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class WindowRulesConfig(_Frozen):
    stop_detection_before_end_hours: int = Field(ge=0)
    stop_entries_before_end_hours: int = Field(ge=0)


class OnchainConfig(_Frozen):
    """Holders, top holders e autoridades via Helius, só dentro da janela (ADR 0006)."""

    schedule: tuple[SnapshotTier, ...] = Field(min_length=1)
    mint_refresh_seconds: int = Field(ge=60)
    holder_count_at_hours: tuple[int, ...] = Field(min_length=1)
    top_holders: int = Field(ge=10, le=20)
    # Donos que não contam como holder no top 10 (RF2.4): queima, autoridades de pool, corretoras.
    excluded_owners: dict[SolanaAddress, str]
    # Token que o provedor recusa (ex.: USDC): espera antes de tentar de novo, dobrando
    # a cada falha até o teto (ADR 0009).
    token_failure_backoff_seconds: int = Field(ge=60)
    token_failure_backoff_max_seconds: int = Field(ge=60)

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        _check_increasing(self.schedule, "onchain.schedule")
        if self.token_failure_backoff_max_seconds < self.token_failure_backoff_seconds:
            raise ValueError(
                "token_failure_backoff_max_seconds deve ser >= token_failure_backoff_seconds"
            )
        hours = list(self.holder_count_at_hours)
        if hours != sorted(hours) or len(set(hours)) != len(hours) or hours[0] < 0:
            raise ValueError("holder_count_at_hours deve ser crescente e sem negativos")
        if hours[-1] > self.schedule[-1].until_age_hours:
            raise ValueError("holder_count_at_hours não pode passar da última faixa do schedule")
        return self

    def interval_for_age_hours(self, age_hours: Decimal) -> int | None:
        """Intervalo on-chain para a idade do token; `None` depois da última faixa."""
        for tier in self.schedule:
            if age_hours < tier.until_age_hours:
                return tier.interval_seconds
        return None


class WatchedWalletConfig(_Frozen):
    """Carteira de teste lida pelo endereço público (gate da Fase 0; ADR 0008).

    Só o endereço público: nas Fases 0 a 2 nenhuma chave privada existe no sistema.
    Sem endereço, a importação fica desligada.
    """

    address: SolanaAddress | None = None
    poll_seconds: int = Field(ge=60)
    signatures_page_size: int = Field(ge=1, le=1000)
    max_pages_per_poll: int = Field(ge=1)


class CollectorConfig(_Frozen):
    snapshot_schedule: tuple[SnapshotTier, ...] = Field(min_length=1)
    long_tail_interval_seconds: int = Field(ge=60)
    snapshot_tick_seconds: int = Field(ge=1, le=60)
    dead_liquidity_sol: StrictDecimal
    windows: tuple[CollectionWindow, ...]
    window_rules: WindowRulesConfig
    onchain: OnchainConfig
    test_wallet: WatchedWalletConfig
    # Mints que não são memecoins e chegam pelo stream de migrações (ex.: pool pump-amm
    # de USDC): nunca são gravados nem acompanhados (ADR 0009).
    ignored_mints: dict[SolanaAddress, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _schedule_increasing(self) -> Self:
        _check_increasing(self.snapshot_schedule, "snapshot_schedule")
        if self.dead_liquidity_sol < 0:
            raise ValueError("dead_liquidity_sol não pode ser negativo")
        return self

    @model_validator(mode="after")
    def _windows_valid(self) -> Self:
        # A detecção para cedo o bastante para todo token ter a fase on-chain completa.
        tracking = timedelta(hours=self.onchain.schedule[-1].until_age_hours)
        cutoff = timedelta(hours=self.window_rules.stop_detection_before_end_hours)
        if cutoff < tracking:
            raise ValueError("stop_detection_before_end_hours deve cobrir a última faixa on-chain")
        previous_end: datetime | None = None
        for window in self.windows:
            if window.end - window.start <= cutoff:
                raise ValueError(
                    f"janela {window.start:%Y-%m-%d} curta demais: precisa durar mais que "
                    "stop_detection_before_end_hours"
                )
            if previous_end is not None and window.start < previous_end:
                raise ValueError("janelas devem estar em ordem e sem sobreposição")
            previous_end = window.end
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


class HeliusConfig(_Frozen):
    rpc_url: str
    monthly_credits: int = Field(ge=1)  # créditos por ciclo de cobrança
    # Dia em que os créditos renovam (ADR 0018). Até 28, para existir em todo mês.
    billing_cycle_day: int = Field(ge=1, le=28)
    credit_reserve_pct: StrictDecimal
    rpc_credits: int = Field(ge=0)
    das_credits: int = Field(ge=0)
    max_requests_per_minute: int = Field(ge=1, le=600)
    holder_count_page_size: int = Field(ge=1, le=1000)
    holder_count_max_pages: int = Field(ge=1)
    timeout_seconds: int = Field(ge=1, le=60)

    _https = field_validator("rpc_url")(_require_https)

    @field_validator("credit_reserve_pct")
    @classmethod
    def _reserve(cls, value: Decimal) -> Decimal:
        return _percent(value, "credit_reserve_pct", allow_zero=True)


class RugCheckConfig(_Frozen):
    """Relatório de risco por token (ADR 0010). API pública, sem chave."""

    base_url: str
    max_requests_per_minute: int = Field(ge=1, le=60)
    cache_seconds: int = Field(ge=0, le=3600)
    timeout_seconds: int = Field(ge=1, le=60)

    _https = field_validator("base_url")(_require_https)


class JupiterConfig(_Frozen):
    """Cotação do agregador sem executar (RF3.2; ADR 0021). Sem chave por enquanto."""

    base_url: str
    max_requests_per_minute: int = Field(ge=1, le=60)
    timeout_seconds: int = Field(ge=1, le=60)

    _https = field_validator("base_url")(_require_https)


class ProvidersConfig(_Frozen):
    pumpportal: PumpPortalConfig
    dexscreener: DexScreenerConfig
    sol_brl: SolBrlConfig
    helius: HeliusConfig
    rugcheck: RugCheckConfig
    jupiter: JupiterConfig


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


class DashboardConfig(_Frozen):
    """Painel web (RF6; ADR 0008). O host de publicação fica no Compose (127.0.0.1)."""

    port: int = Field(ge=1024, le=65535)
    session_idle_minutes: int = Field(ge=5, le=240)
    session_max_hours: int = Field(ge=1, le=24)
    login_max_failures: int = Field(ge=1, le=20)
    login_window_minutes: int = Field(ge=1, le=120)
    login_lockout_minutes: int = Field(ge=1, le=1440)
    heartbeat_stale_seconds: int = Field(ge=30)
    refresh_seconds: int = Field(ge=5, le=600)
    gate_continuous_hours: int = Field(ge=1)
    paper_gate_min_trades: int = Field(ge=1)
    paper_gate_max_drawdown_pct: StrictDecimal
    # Gate da Fase 1: tokens avaliados e tamanho da amostra de revisão manual (por grupo).
    screener_gate_min_tokens: int = Field(ge=1)
    screener_review_sample: int = Field(ge=1, le=100)

    @model_validator(mode="after")
    def _session_limits(self) -> Self:
        if self.session_idle_minutes > self.session_max_hours * 60:
            raise ValueError("session_idle_minutes não pode passar de session_max_hours")
        _percent(self.paper_gate_max_drawdown_pct, "paper_gate_max_drawdown_pct")
        return self


class ScreenerConfig(_Frozen):
    """Critérios eliminatórios do screener (RF2; ADR 0010). Parâmetros de risco."""

    max_age_minutes: int = Field(ge=1)
    min_liquidity_sol: StrictDecimal
    max_top10_pct: StrictDecimal
    max_creator_pct: StrictDecimal
    max_insider_pct: StrictDecimal
    max_insider_networks: int = Field(ge=0)
    # RF2.8 (ADR 0013): extensões Token-2022 aceitas; qualquer outra reprova.
    allowed_token_extensions: tuple[str, ...]
    # RF2.9 (ADR 0020): idade máxima do snapshot na hora da decisão.
    max_snapshot_age_seconds: int = Field(ge=1)
    # Operacional, não critério: fica fora da screener_version.
    tick_seconds: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        if self.min_liquidity_sol <= 0:
            raise ValueError("min_liquidity_sol deve ser positivo")
        _percent(self.max_top10_pct, "max_top10_pct")
        _percent(self.max_creator_pct, "max_creator_pct", allow_zero=True)
        _percent(self.max_insider_pct, "max_insider_pct", allow_zero=True)
        return self


class AppConfig(_Frozen):
    schema_version: Literal[1]
    bankroll: BankrollConfig
    entry: EntryConfig
    exit: ExitConfig
    costs: CostsConfig
    paper: PaperConfig
    screener: ScreenerConfig
    collector: CollectorConfig
    providers: ProvidersConfig
    fiscal: FiscalConfig
    dashboard: DashboardConfig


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

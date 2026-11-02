"""Configuração do laboratório: leitura e validação de `config/lab.yaml` (ADR 0025).

- Mesmo padrão de `core/config.py`: campo desconhecido é erro e dinheiro nunca é float.
- O arquivo é relido com o processo rodando (`lab/reload.py`). Um arquivo inválido é
  recusado e a versão anterior continua valendo.
- Filtro de entrada `None` (ou ausente) não é aplicado.
- Os tetos de `core/limits.py` são da operação real e não valem aqui: o laboratório
  só simula e nunca toca em carteira.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from botsolana.core.config import ConfigError, CostsConfig, _require_https
from botsolana.core.money import StrictDecimal
from botsolana.lab.smartmoney import SmartMoneyConfig

Launchpad = Literal["pumpfun"]  # LaunchLab/bonk e Meteora DBC (jup, bags) vêm depois


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FeedConfig(_Frozen):
    rpc_ws_url: str
    commitment: Literal["processed", "confirmed"]
    reconnect_initial_seconds: int = Field(ge=1)
    reconnect_max_seconds: int = Field(ge=1)
    ping_interval_seconds: int = Field(ge=5)
    # Assinaturas já vistas (a mesma transação chega mais de uma vez).
    dedup_signatures: int = Field(ge=1000)

    @model_validator(mode="after")
    def _secure(self) -> Self:
        if not self.rpc_ws_url.startswith("wss://"):
            raise ValueError("rpc_ws_url deve usar wss://")
        return self


class SolUsdConfig(_Frozen):
    binance_url: str
    coingecko_url: str
    cache_seconds: int = Field(ge=5)
    timeout_seconds: int = Field(ge=1)

    @model_validator(mode="after")
    def _https(self) -> Self:
        _require_https(self.binance_url)
        _require_https(self.coingecko_url)
        return self


class TrackingConfig(_Frozen):
    # Token sem posição sai da memória depois disso (mantém o processo leve).
    max_token_age_minutes: int = Field(ge=1)
    stale_minutes: int = Field(ge=1)  # sem nenhum trade nesse tempo: sai da memória
    history_minutes: int = Field(ge=1)  # janela guardada para variação de preço
    # Caminho do preço registrado depois de cada entrada (para o `whatif` das saídas).
    path_minutes: int = Field(default=10, ge=1, le=60)
    # Aba migrated: por quanto tempo depois da migração o pool é acompanhado (o screener
    # da Fase 1 reavaliava por 2 h).
    migrated_watch_minutes: int = Field(default=120, ge=1, le=1440)
    # Termômetro de mercado: janela das taxas por minuto e estratégia de referência
    # cujos últimos trades entram no termômetro (ADR 0027).
    market_window_minutes: int = Field(default=10, ge=1, le=120)
    market_reference_strategy: str | None = "padre_soon_fast_exit"
    # % dos tokens criados há 5 a 30 min que chegaram a este market cap (o mínimo do padre).
    market_reached_usd: StrictDecimal = Decimal(9000)
    # Onda de narrativa: tokens de nome igual ou parecido criados antes da entrada (ADR 0029).
    narrative_window_minutes: int = Field(default=30, ge=1, le=240)
    # Pools fundos (ADR 0030): o pool migrado que chega a `deep_pool_min_sol` continua
    # acompanhado até `deep_pool_watch_hours` depois da migração (ou até ficar
    # `stale_minutes` sem trades), no máximo `deep_pool_max` ao mesmo tempo.
    deep_pool_min_sol: StrictDecimal | None = None  # ausente = só a janela da aba migrated
    deep_pool_watch_hours: int = Field(default=24, ge=1, le=72)
    deep_pool_max: int = Field(default=150, ge=1, le=1000)
    # Carteiras vencedoras (ADR 0030): sempre gravadas em cada entrada.
    smart_money: SmartMoneyConfig = SmartMoneyConfig()


class ExecutionConfig(_Frozen):
    # A ordem é executada com as reservas do primeiro evento depois desse atraso.
    delay_ms: int = Field(ge=0, le=30_000)
    costs: CostsConfig


class WalletConfig(_Frozen):
    initial_sol: StrictDecimal
    trade_size_sol: StrictDecimal
    max_open_positions: int = Field(ge=1)
    stop_below_sol: StrictDecimal  # patrimônio abaixo disso: a estratégia para de entrar

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        if not (0 < self.trade_size_sol <= self.initial_sol):
            raise ValueError("trade_size_sol deve estar entre 0 e initial_sol")
        if not (0 <= self.stop_below_sol < self.initial_sol):
            raise ValueError("stop_below_sol deve ser menor que initial_sol")
        return self


class EntryFilters(_Frozen):
    """Filtros no estilo do padre. Todos opcionais; os presentes precisam passar."""

    min_volume_usd: StrictDecimal | None = None
    max_volume_usd: StrictDecimal | None = None
    min_market_cap_usd: StrictDecimal | None = None
    min_market_cap_sol: StrictDecimal | None = None
    max_market_cap_usd: StrictDecimal | None = None
    min_age_minutes: StrictDecimal | None = None
    max_age_minutes: StrictDecimal | None = None
    min_holders: int | None = Field(default=None, ge=0)
    min_fees_sol: StrictDecimal | None = None
    min_progress_pct: StrictDecimal | None = None
    max_progress_pct: StrictDecimal | None = None
    max_top10_pct: StrictDecimal | None = None
    max_dev_pct: StrictDecimal | None = None
    # Aba migrated: SOL no pool e minutos desde a migração.
    min_pool_sol: StrictDecimal | None = None
    min_minutes_since_migration: StrictDecimal | None = None
    max_minutes_since_migration: StrictDecimal | None = None
    # Janela dos filtros de momento abaixo.
    window_seconds: int = Field(default=120, ge=5, le=3600)
    min_price_change_pct: StrictDecimal | None = None  # variação do preço na janela
    max_price_change_pct: StrictDecimal | None = None  # não compra o topo da arrancada
    min_net_buys: int | None = None  # compras menos vendas na janela
    min_trades_in_window: int | None = Field(default=None, ge=0)
    min_window_volume_pct_of_mcap: StrictDecimal | None = None  # volume da janela / mcap
    # Queda desde o maior preço do token: mínimo = esperar correção; máximo = não pegar
    # token que já desabou.
    min_drawdown_from_peak_pct: StrictDecimal | None = None
    max_drawdown_from_peak_pct: StrictDecimal | None = None
    # Pools fundos (ADR 0030), pelas barras de 1 minuto do pool: queda desde a máxima
    # das últimas `high_window_minutes` e repique sobre a mínima dos últimos
    # `rebound_window_minutes` (não compra a faca caindo).
    min_drawdown_from_high_pct: StrictDecimal | None = None
    high_window_minutes: int = Field(default=30, ge=1, le=60)
    min_rebound_pct: StrictDecimal | None = None
    rebound_window_minutes: int = Field(default=5, ge=1, le=60)
    # Carteiras vencedoras que compraram o token na janela de `tracking.smart_money`.
    min_smart_wallets: int | None = Field(default=None, ge=1)


class ExitRules(_Frozen):
    """Saídas, nesta ordem: sem trades, corte de perda (ou stop na entrada), alvo, tempo.

    Alvo: `take_profit_multiple` no preço ou, se houver, `take_profit_net_pct`: vender
    tudo agora renderia esse % depois de taxas e custos (ADR 0030). O que vier primeiro.
    """

    stop_loss_pct: StrictDecimal
    take_profit_multiple: StrictDecimal
    take_profit_sell_fraction: StrictDecimal  # 1 = vende tudo no alvo
    breakeven_after_partial: bool = True  # depois da parcial, o resto sai no preço de entrada
    max_holding_minutes: StrictDecimal
    stale_exit_minutes: StrictDecimal  # sem nenhum trade no token nesse tempo: vende
    take_profit_net_pct: StrictDecimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        if not (0 < self.stop_loss_pct < 100):
            raise ValueError("stop_loss_pct deve estar entre 0 e 100")
        if self.take_profit_multiple <= 1:
            raise ValueError("take_profit_multiple deve ser maior que 1")
        if not (0 < self.take_profit_sell_fraction <= 1):
            raise ValueError("take_profit_sell_fraction deve estar em (0, 1]")
        if self.max_holding_minutes <= 0 or self.stale_exit_minutes <= 0:
            raise ValueError("tempos de saída devem ser positivos")
        return self


class StrategyConfig(_Frozen):
    enabled: bool = True
    # soon: compra na curva; migrated: compra no pool depois da migração.
    tab: Literal["soon", "migrated"] = "soon"
    launchpads: tuple[Launchpad, ...] = ("pumpfun",)
    # Latência própria da estratégia (A7 do estudo); ausente = `execution.delay_ms`.
    delay_ms: int | None = Field(default=None, ge=0, le=30_000)
    # Limites do dia (meia-noite de Brasília), em % do patrimônio no início do dia.
    # Atingido um deles, a estratégia não abre posição até o dia seguinte (ADR 0027).
    daily_stop_loss_pct: StrictDecimal | None = Field(default=None, gt=0, lt=100)
    daily_take_profit_pct: StrictDecimal | None = Field(default=None, gt=0)
    # Stop da carteira própria; ausente = `wallet.stop_below_sol`. "0" desliga (os
    # controles da rodada 6 operam o tempo todo para medir o mercado).
    stop_below_sol: StrictDecimal | None = Field(default=None, ge=0)
    # Cópias: tokens com o mesmo símbolo e mint diferente, no mesmo dia de Brasília
    # (ADR 0028). No máximo `max_entries_per_name` entradas por nome, e a próxima só
    # entra se a anterior do nome fechou com o resultado de `name_reentry_after`.
    # Ausente = sem limite por nome.
    max_entries_per_name: int | None = Field(default=None, ge=1)
    name_reentry_after: Literal["win", "loss", "any"] = "any"
    entry: EntryFilters
    exit: ExitRules


class MetadataConfig(_Frozen):
    """Busca do metadata do token (links sociais), só para registro (ADR 0027).

    A URI do token vem da blockchain e não é confiável: só o CID do IPFS é extraído
    dela, e a busca vai sempre para os gateways fixos daqui.
    """

    gateways: tuple[str, ...] = Field(min_length=1)
    timeout_seconds: int = Field(default=5, ge=1, le=30)
    per_minute: int = Field(default=60, ge=1, le=600)
    max_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)

    @model_validator(mode="after")
    def _https(self) -> Self:
        for gateway in self.gateways:
            _require_https(gateway)
            if not gateway.endswith("/ipfs/"):
                raise ValueError("gateway deve terminar em /ipfs/")
        return self


class DexConfig(_Frozen):
    """Consulta dos pedidos pagos no DexScreener, só para registro (ADR 0029)."""

    base_url: str
    timeout_seconds: int = Field(default=5, ge=1, le=30)
    per_minute: int = Field(default=60, ge=1, le=300)  # limite publicado: 60/min

    @model_validator(mode="after")
    def _https(self) -> Self:
        _require_https(self.base_url)
        return self


class ReportConfig(_Frozen):
    summary_seconds: int = Field(ge=5)


class LabConfig(_Frozen):
    schema_version: Literal[1]
    feed: FeedConfig
    sol_usd: SolUsdConfig
    tracking: TrackingConfig
    execution: ExecutionConfig
    wallet: WalletConfig
    report: ReportConfig
    metadata: MetadataConfig | None = None  # ausente = não busca
    dexscreener: DexConfig | None = None  # ausente = não consulta
    strategies: dict[str, StrategyConfig]

    @model_validator(mode="after")
    def _names(self) -> Self:
        for name in self.strategies:
            if not name.replace("_", "").isalnum() or len(name) > 40:
                raise ValueError(f"nome de estratégia inválido: {name!r}")
        for name, strategy in self.strategies.items():
            stop = strategy.stop_below_sol
            if stop is not None and stop >= self.wallet.initial_sol:
                raise ValueError(f"{name}: stop_below_sol deve ser menor que initial_sol")
        return self

    def delay_ms_for(self, strategy: str) -> int:
        """Latência simulada de uma estratégia (a geral, se ela não tem a sua)."""
        config = self.strategies.get(strategy)
        if config is not None and config.delay_ms is not None:
            return config.delay_ms
        return self.execution.delay_ms

    def stop_below_for(self, strategy: str) -> Decimal:
        """Stop da carteira de uma estratégia (o geral, se ela não tem o seu)."""
        config = self.strategies.get(strategy)
        if config is not None and config.stop_below_sol is not None:
            return config.stop_below_sol
        return self.wallet.stop_below_sol


def parse_lab_config(text: str) -> LabConfig:
    try:
        raw = yaml.safe_load(text)
        return LabConfig.model_validate(raw)
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"lab.yaml inválido: {exc}") from exc


def load_lab_config(path: Path) -> LabConfig:
    return parse_lab_config(path.read_text(encoding="utf-8"))

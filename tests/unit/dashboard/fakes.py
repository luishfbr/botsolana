"""Leitor falso do painel: devolve o que o teste colocar, sem banco."""

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from botsolana.core.config import AppConfig, load_config
from botsolana.core.enums import TradeMode
from botsolana.dashboard.pnl import TradeRow
from botsolana.dashboard.queries import (
    BankrollPoint,
    GapOverview,
    HourlyActivity,
    ScreenerEvaluation,
    ScreenerTokenRow,
    TokenCounts,
    UsageDay,
    WalletTxRow,
)
from botsolana.dashboard.status import Heartbeat
from tests.unit.dashboard.test_auth import CONFIG

REPO_CONFIG = Path(__file__).resolve().parents[3] / "config" / "config.yaml"


def app_config(**collector_wallet: object) -> AppConfig:
    config = load_config(REPO_CONFIG)
    wallet = config.collector.test_wallet.model_copy(update=collector_wallet)
    collector = config.collector.model_copy(update={"test_wallet": wallet})
    return config.model_copy(update={"dashboard": CONFIG, "collector": collector})


@dataclass
class FakeReader:
    beats: list[Heartbeat] = field(default_factory=list)
    gap_overview: GapOverview = field(default_factory=lambda: GapOverview((), (), None))
    activity: list[HourlyActivity] = field(default_factory=list)
    counts: TokenCounts = field(default_factory=lambda: TokenCounts(0, 0))
    usage: list[UsageDay] = field(default_factory=list)
    wallet_rows: list[WalletTxRow] = field(default_factory=list)
    trade_rows: list[TradeRow] = field(default_factory=list)
    bankroll_points: list[BankrollPoint] = field(default_factory=list)
    screener_rows: list[ScreenerTokenRow] = field(default_factory=list)
    screener_evaluations: dict[str, list[ScreenerEvaluation]] = field(default_factory=dict)

    async def heartbeats(self) -> list[Heartbeat]:
        return self.beats

    async def gaps(self) -> GapOverview:
        return self.gap_overview

    async def hourly_activity(self, since: datetime) -> list[HourlyActivity]:
        return self.activity

    async def token_counts(self) -> TokenCounts:
        return self.counts

    async def provider_usage(self, provider: str, since: date) -> list[UsageDay]:
        return self.usage

    async def wallet_transactions(self, wallet: str, limit: int) -> list[WalletTxRow]:
        return self.wallet_rows

    async def trades(self, mode: TradeMode) -> list[TradeRow]:
        return [t for t in self.trade_rows if t.mode is mode]

    async def bankroll(self, mode: TradeMode) -> list[BankrollPoint]:
        return self.bankroll_points

    async def screener_tokens(self, version: str | None = None) -> list[ScreenerTokenRow]:
        return [r for r in self.screener_rows if version is None or r.last_version == version]

    async def screener_history(self, mint: str, limit: int) -> list[ScreenerEvaluation]:
        return self.screener_evaluations.get(mint, [])[:limit]

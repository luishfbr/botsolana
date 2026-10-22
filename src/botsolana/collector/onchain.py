"""Dados on-chain dos tokens: holders, top holders e autoridades (RF1.2; ADR 0006).

Só roda dentro de uma janela de coleta. Fora dela, o componente `onchain_data`
fica com uma lacuna `planned_pause`, que não conta como falha.

Falhas (ADR 0009):
- provedor indisponível (rede, timeout, limite de taxa, erro interno): abre lacuna no
  componente e encerra o ciclo;
- provedor recusou o pedido de um token (`ProviderResponseError`, ex.: USDC): só esse
  token falha. Ele espera um backoff que dobra a cada falha, os outros seguem e
  nenhuma lacuna é aberta.

Orçamento de créditos da Helius:
- orçamento diário = créditos do mês, menos a reserva, divididos pelos dias de janela do mês;
- tokens na primeira faixa do schedule (os mais novos) podem usar o orçamento inteiro;
- os demais só gastam até o ritmo do dia (orçamento x fração do dia já passada), para
  não consumir de manhã o que os tokens novos vão precisar à tarde;
- ao reiniciar, o gasto do dia é estimado pelo banco, por cima (conservador).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from botsolana.collector.gaps import GapTracker
from botsolana.collector.repository import TrackedToken
from botsolana.collector.windows import active_window, window_days_in_cycle
from botsolana.core.config import CollectionWindow, HeliusConfig, OnchainConfig
from botsolana.core.logging import get_logger
from botsolana.providers.base import MintInfo, OnchainSource, TokenAccountBalance
from botsolana.providers.http import ProviderError, ProviderResponseError

log = get_logger(__name__)

PERCENT_QUANTUM = Decimal("0.0001")
# Chamadas RPC por checagem, no pior caso: mint, maiores contas e donos.
RPC_CALLS_PER_CHECK = 3
# Limite do cache de donos de contas de token (cada token tem ~20 contas no top).
OWNER_CACHE_MAX = 200_000


@dataclass(frozen=True, slots=True)
class OnchainData:
    top_holders: list[dict[str, Any]]
    top10_pct_adjusted: Decimal | None
    holders: int | None
    mint_info: MintInfo | None  # preenchido só quando foi buscado nesta checagem


class CreditBudget:
    def __init__(
        self,
        config: HeliusConfig,
        windows: Sequence[CollectionWindow],
        *,
        spent_today: int,
        now: datetime,
    ) -> None:
        self._config = config
        self._windows = windows
        self._day = now.date()
        self.spent_today = spent_today
        self._exhausted_logged = False

    def daily_budget(self, now: datetime) -> int:
        days = window_days_in_cycle(self._windows, now, self._config.billing_cycle_day)
        if days == 0:
            return 0
        usable = Decimal(self._config.monthly_credits) * (1 - self._config.credit_reserve_pct / 100)
        return math.floor(usable / days)

    def allows(self, *, young: bool, now: datetime) -> bool:
        self._roll_day(now)
        budget = self.daily_budget(now)
        if self.spent_today >= budget:
            if not self._exhausted_logged:
                log.warning("helius_daily_budget_exhausted", budget=budget, spent=self.spent_today)
                self._exhausted_logged = True
            return False
        if young:
            return True
        day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
        elapsed = Decimal((now - day_start).total_seconds()) / 86400
        return self.spent_today < budget * elapsed

    def record(self, credits: int) -> None:
        self.spent_today += credits

    def _roll_day(self, now: datetime) -> None:
        if now.date() != self._day:
            self._day = now.date()
            self.spent_today = 0
            self._exhausted_logged = False


def estimate_spent(snapshots_with_top: int, snapshots_with_count: int, config: HeliusConfig) -> int:
    """Estimativa conservadora do gasto do dia a partir do que já foi gravado."""
    return (
        snapshots_with_top * RPC_CALLS_PER_CHECK * config.rpc_credits
        + snapshots_with_count * config.holder_count_max_pages * config.das_credits
    )


def top_holders(
    balances: Sequence[TokenAccountBalance],
    owners: dict[str, str],
    *,
    pool: str | None,
    excluded: dict[str, str],
) -> list[dict[str, Any]]:
    """Agrupa as maiores contas por dono e marca quem não conta como holder (RF2.4)."""
    grouped: dict[str, dict[str, Any]] = {}
    for balance in balances:
        owner = owners.get(balance.address)
        key = owner or balance.address
        entry = grouped.setdefault(
            key, {"owner": owner, "accounts": [], "amount": 0, "excluded": None}
        )
        entry["accounts"].append(balance.address)
        entry["amount"] += balance.amount
        if pool is not None and pool in (owner, balance.address):
            entry["excluded"] = "pool do token"
        elif owner is not None and owner in excluded:
            entry["excluded"] = excluded[owner]
    return sorted(grouped.values(), key=lambda e: e["amount"], reverse=True)


def top10_pct_adjusted(holders: Sequence[dict[str, Any]], supply: int) -> Decimal | None:
    if supply <= 0:
        return None
    counted = [h["amount"] for h in holders if h["excluded"] is None][:10]
    pct = Decimal(sum(counted)) * 100 / Decimal(supply)
    return min(pct, Decimal(100)).quantize(PERCENT_QUANTUM)


def _as_json(holders: Sequence[dict[str, Any]], supply: int | None) -> list[dict[str, Any]]:
    rows = []
    for h in holders:
        pct = None
        if supply:
            pct = str((Decimal(h["amount"]) * 100 / Decimal(supply)).quantize(PERCENT_QUANTUM))
        rows.append({**h, "amount": str(h["amount"]), "pct": pct})
    return rows


@dataclass
class _MintCache:
    info: MintInfo
    fetched_at: datetime


@dataclass
class _TokenFailure:
    failures: int
    retry_at: datetime


@dataclass
class OnchainEnricher:
    source: OnchainSource
    budget: CreditBudget
    config: OnchainConfig
    windows: Sequence[CollectionWindow]
    gaps: GapTracker
    tick_seconds: int
    clock_now: Callable[[], datetime]
    _mints: dict[str, _MintCache] = field(default_factory=dict)
    _owners: dict[str, str] = field(default_factory=dict)
    # Pontos de contagem já tentados nesta execução (a contagem pode voltar NULL).
    _counted: dict[str, int] = field(default_factory=dict)
    # Tokens recusados pelo provedor, em espera até `retry_at` (ADR 0009).
    _failures: dict[str, _TokenFailure] = field(default_factory=dict)

    def wants(self, token: TrackedToken, now: datetime) -> bool:
        """O token precisa de checagem on-chain agora (ignorando orçamento)?"""
        if active_window(self.windows, now) is None:
            return False
        failure = self._failures.get(token.mint)
        if failure is not None and now < failure.retry_at:
            return False
        age_hours = Decimal((now - token.detected_at).total_seconds()) / 3600
        interval = self.config.interval_for_age_hours(max(age_hours, Decimal(0)))
        if interval is None:
            return False
        if token.last_onchain_at is None:
            return True
        elapsed = (now - token.last_onchain_at).total_seconds()
        return elapsed + self.tick_seconds / 2 >= interval

    def _points_passed(self, token: TrackedToken, now: datetime) -> int:
        age = now - token.detected_at
        return sum(1 for h in self.config.holder_count_at_hours if age >= timedelta(hours=h))

    def _holder_count_due(self, token: TrackedToken, now: datetime) -> bool:
        done = max(token.holder_counts, self._counted.get(token.mint, 0))
        return self._points_passed(token, now) > done

    def _young(self, token: TrackedToken, now: datetime) -> bool:
        return now - token.detected_at < timedelta(hours=self.config.schedule[0].until_age_hours)

    async def collect(
        self, tokens: Sequence[TrackedToken], pools: dict[str, str]
    ) -> dict[str, OnchainData]:
        now = self.clock_now()
        if active_window(self.windows, now) is None:
            await self.gaps.on_planned_pause()
            return {}
        due = sorted(
            (t for t in tokens if self.wants(t, now)),
            key=lambda t: (not self._young(t, now), t.detected_at),
        )
        results: dict[str, OnchainData] = {}
        throttled = 0
        for token in due:
            if not self.budget.allows(young=self._young(token, now), now=now):
                throttled += 1
                continue
            before = self.source.credits_spent
            try:
                results[token.mint] = await self._collect_one(
                    token, pools.get(token.mint) or token.pool_address, now
                )
                self._failures.pop(token.mint, None)
            except ProviderResponseError as exc:
                self._token_failed(token.mint, str(exc), now)
            except ProviderError as exc:
                log.warning("onchain_data_failed", error=str(exc), mint=token.mint)
                await self.gaps.on_disconnected(f"provedor on-chain: {exc}")
                break
            finally:
                self.budget.record(self.source.credits_spent - before)
        else:
            await self.gaps.on_connected()
        if throttled:
            log.info("onchain_throttled", skipped=throttled, spent_today=self.budget.spent_today)
        if results:
            log.info("onchain_collected", count=len(results), spent_today=self.budget.spent_today)
        return results

    def _token_failed(self, mint: str, error: str, now: datetime) -> None:
        """Falha só deste token: espera antes de tentar de novo, sem abrir lacuna."""
        previous = self._failures.get(mint)
        failures = 1 if previous is None else previous.failures + 1
        wait = min(
            self.config.token_failure_backoff_seconds * 2 ** (failures - 1),
            self.config.token_failure_backoff_max_seconds,
        )
        self._failures[mint] = _TokenFailure(failures, now + timedelta(seconds=wait))
        log.warning(
            "onchain_token_failed",
            mint=mint,
            error=error,
            failures=failures,
            retry_in_seconds=wait,
        )

    async def _collect_one(
        self, token: TrackedToken, pool: str | None, now: datetime
    ) -> OnchainData:
        fetched: MintInfo | None = None
        cached = self._mints.get(token.mint)
        refresh = timedelta(seconds=self.config.mint_refresh_seconds)
        if cached is None or now - cached.fetched_at >= refresh:
            fetched = await self.source.mint_info(token.mint)
            if fetched is not None:
                cached = _MintCache(fetched, now)
                self._mints[token.mint] = cached

        balances = (await self.source.largest_accounts(token.mint))[: self.config.top_holders]
        unknown = [b.address for b in balances if b.address not in self._owners]
        if unknown:
            if len(self._owners) > OWNER_CACHE_MAX:
                self._owners.clear()
            self._owners.update(await self.source.owners(unknown))

        holders = top_holders(
            balances, self._owners, pool=pool, excluded=self.config.excluded_owners
        )
        supply = cached.info.supply if cached else None
        # Sem saber o pool, ele entraria no top 10 e inflaria a concentração.
        pct = top10_pct_adjusted(holders, supply) if supply and pool else None
        count = None
        if self._holder_count_due(token, now):
            # Pontos perdidos (ex.: PC desligado) não são recuperados: conta uma vez só.
            self._counted[token.mint] = self._points_passed(token, now)
            count = await self.source.holder_count(token.mint)
        return OnchainData(
            top_holders=_as_json(holders, supply),
            top10_pct_adjusted=pct,
            holders=count,
            mint_info=fetched,
        )

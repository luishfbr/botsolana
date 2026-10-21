"""Snapshots de mercado com frequência decrescente (RF1.2, RF1.3, RF1.4).

A cada ciclo (`snapshot_tick_seconds`):
1. lista os tokens vivos e escolhe os "devidos", pela idade e pelo último snapshot;
2. busca a cotação SOL/BRL (se falhar, grava sem cotação e registra no log);
3. busca os dados de mercado em lotes e grava um snapshot por token;
4. dentro da janela de coleta, junta os dados on-chain (holders e autoridades)
   dos tokens que precisam deles (ADR 0006);
5. marca como mortos os tokens com liquidez zerada (nunca apaga nada).

Um token que precisa de checagem on-chain ganha também um snapshot de mercado,
para que os dois fiquem na mesma linha.

Falha do provedor de mercado abre uma lacuna do componente `market_data` (RF1.5),
fechada no próximo lote bem-sucedido.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import datetime
from decimal import Decimal

from botsolana.collector.gaps import GapTracker
from botsolana.collector.onchain import OnchainData, OnchainEnricher
from botsolana.collector.repository import CollectorRepository, TrackedToken
from botsolana.core.config import CollectorConfig
from botsolana.core.logging import get_logger
from botsolana.providers.base import ExchangeRateSource, MarketDataSource
from botsolana.providers.http import ProviderError

log = get_logger(__name__)

Sleep = Callable[[float], Awaitable[None]]


def is_due(token: TrackedToken, now: datetime, config: CollectorConfig) -> bool:
    """O token precisa de snapshot agora?

    Meio ciclo de tolerância: com ciclo de 15s, o intervalo de 60s vira 52 a 67s,
    em vez de acumular atraso a cada snapshot.
    """
    if token.last_snapshot_at is None:
        return True
    age_hours = Decimal((now - token.detected_at).total_seconds()) / 3600
    interval = config.interval_for_age_hours(max(age_hours, Decimal(0)))
    elapsed = (now - token.last_snapshot_at).total_seconds()
    return elapsed + config.snapshot_tick_seconds / 2 >= interval


def batches(items: Sequence[str], size: int) -> Iterator[Sequence[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


class SnapshotScheduler:
    def __init__(
        self,
        market: MarketDataSource,
        rates: ExchangeRateSource,
        repository: CollectorRepository,
        gaps: GapTracker,
        config: CollectorConfig,
        *,
        clock_now: Callable[[], datetime],
        source_name: str,
        onchain: OnchainEnricher | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._market = market
        self._rates = rates
        self._repo = repository
        self._gaps = gaps
        self._config = config
        self._now = clock_now
        self._source = source_name
        self._onchain = onchain
        self._sleep = sleep

    async def run(self) -> None:
        while True:
            await self.tick()
            await self._sleep(self._config.snapshot_tick_seconds)

    async def tick(self) -> int:
        """Executa um ciclo e devolve quantos snapshots foram gravados."""
        now = self._now()
        alive = await self._repo.alive_tokens(self._config.ignored_mints.keys())
        onchain = self._onchain
        due_tokens = [
            t
            for t in alive
            if is_due(t, now, self._config) or (onchain is not None and onchain.wants(t, now))
        ]
        if onchain is not None and not due_tokens:
            await onchain.collect([], {})  # mantém a lacuna planejada em dia fora da janela
        due = [t.mint for t in due_tokens]
        by_mint = {t.mint: t for t in due_tokens}
        if not due:
            # Nada a coletar: nenhuma informação está sendo perdida.
            await self._gaps.on_connected()
            return 0

        rate = await self._sol_brl()
        written = 0
        for chunk in batches(due, self._market.max_batch):
            try:
                data = await self._market.fetch(chunk)
            except ProviderError as exc:
                log.warning("market_data_failed", error=str(exc), pending=len(due) - written)
                await self._gaps.on_disconnected(f"provedor de mercado: {exc}")
                break  # provedor fora: tenta de novo no próximo ciclo
            await self._gaps.on_connected()
            chain: dict[str, OnchainData] = {}
            if onchain is not None:
                pools = {mint: snap.pair_address for mint, snap in data.items()}
                chain = await onchain.collect([by_mint[m] for m in chunk], pools)
            died = await self._repo.save_market_snapshots(
                self._now(),
                chunk,
                data,
                sol_brl_rate=rate,
                source=self._source,
                dead_liquidity_sol=self._config.dead_liquidity_sol,
                onchain=chain,
            )
            written += len(chunk)
            for mint in died:
                log.info("token_died", mint=mint, reason="liquidez zerada")
            missing = len(chunk) - len(data)
            if missing:
                log.info("market_data_missing", tokens=missing)
        log.info("snapshots_written", count=written, due=len(due))
        return written

    async def _sol_brl(self) -> Decimal | None:
        try:
            return await self._rates.sol_brl()
        except ProviderError as exc:
            log.warning("sol_brl_unavailable", error=str(exc))
            return None

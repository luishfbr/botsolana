"""Importação da carteira de teste pelo endereço público (gate da Fase 0; ADR 0008).

Roda sempre, inclusive fora da janela de coleta: o custo é pequeno (1 crédito
por consulta + 1 por transação nova) e o painel mostra a carteira a qualquer hora.

Somente leitura: nenhuma chave privada é lida, gerada ou pedida (CLAUDE.md §6).

A cada ciclo, busca as assinaturas mais novas que a última importada e grava
da mais antiga para a mais recente. Se o ciclo for interrompido, a próxima
consulta parte da última gravada e nada fica para trás.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from sqlalchemy.exc import SQLAlchemyError

from botsolana.collector.repository import CollectorRepository
from botsolana.core.config import WatchedWalletConfig
from botsolana.core.logging import get_logger
from botsolana.providers.base import ExchangeRateSource, SignatureInfo, WalletHistorySource
from botsolana.providers.http import ProviderError

log = get_logger(__name__)

Sleep = Callable[[float], Awaitable[None]]


class WatchedWalletImporter:
    def __init__(
        self,
        address: str,
        config: WatchedWalletConfig,
        source: WalletHistorySource,
        rates: ExchangeRateSource,
        repository: CollectorRepository,
        *,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._address = address
        self._config = config
        self._source = source
        self._rates = rates
        self._repo = repository
        self._sleep = sleep

    async def run(self) -> None:
        while True:
            try:
                await self.import_new()
            except (ProviderError, SQLAlchemyError, OSError) as exc:
                # Tenta de novo no próximo ciclo; a carteira de teste não é dado de coleta.
                log.warning("test_wallet_import_failed", error=str(exc))
            await self._sleep(self._config.poll_seconds)

    async def _new_signatures(self) -> list[SignatureInfo]:
        """Assinaturas ainda não importadas, da mais recente para a mais antiga."""
        until = await self._repo.latest_wallet_signature(self._address)
        found: list[SignatureInfo] = []
        before: str | None = None
        size = self._config.signatures_page_size
        for _ in range(self._config.max_pages_per_poll):
            page = await self._source.signatures(
                self._address, limit=size, before=before, until=until
            )
            found.extend(page)
            if len(page) < size:
                return found
            before = page[-1].signature
        log.warning(
            "test_wallet_history_truncated",
            max_pages=self._config.max_pages_per_poll,
            note="transações mais antigas que o teto não são importadas",
        )
        return found

    async def import_new(self) -> int:
        """Importa as transações novas. Devolve quantas foram gravadas."""
        pending = await self._new_signatures()
        if not pending:
            return 0
        rate = await self._rates.sol_brl()
        saved = 0
        for info in reversed(pending):
            tx = await self._source.wallet_transaction(info.signature, self._address)
            if tx is None:
                # Ainda não disponível no nó: para aqui para não pular a ordem.
                log.info("test_wallet_tx_not_available", signature=info.signature)
                break
            if await self._repo.save_wallet_transaction(self._address, tx, sol_brl_rate=rate):
                saved += 1
        log.info("test_wallet_imported", saved=saved, pending=len(pending))
        return saved

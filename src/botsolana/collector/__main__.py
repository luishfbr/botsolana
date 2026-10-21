"""Serviço do coletor: `python -m botsolana.collector`.

Tarefas concorrentes:
- detector: grava cada token migrado (RF1.1), só dentro da janela de coleta (RF1.6);
- snapshots: dados de mercado com frequência decrescente (RF1.2 a RF1.4) e, dentro
  da janela, dados on-chain da Helius (holders e autoridades);
- carteira de teste: transações lidas pelo endereço público, sempre (ADR 0008);
- batimento para o healthcheck do container e no banco, com o uso dos
  provedores, para o painel (ADR 0008);
- vigia de repouso: PC suspenso vira lacuna em todos os componentes (ADR 0015).
Cada componente registra as próprias lacunas (RF1.5).

Variáveis de ambiente: as de conexão ao banco (ver botsolana.db.session) e
BOTSOLANA_CONFIG (caminho do config.yaml), BOTSOLANA_LOG_LEVEL (padrão INFO).
Segredo obrigatório: `helius_api_key` (ver secrets/README.md).
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from botsolana import __version__
from botsolana.collector.detector import MigrationDetector, WindowedDetector
from botsolana.collector.gaps import GapTracker, SuspendWatcher
from botsolana.collector.onchain import CreditBudget, OnchainEnricher, estimate_spent
from botsolana.collector.repository import CollectorRepository
from botsolana.collector.snapshots import SnapshotScheduler
from botsolana.collector.wallet import WatchedWalletImporter
from botsolana.core.clock import SystemClock
from botsolana.core.config import ConfigError, load_config
from botsolana.core.health import (
    HEARTBEAT_SECONDS,
    MAX_AGE_SECONDS,
    health_file,
    write_heartbeats,
)
from botsolana.core.heartbeat import ServiceIdentity, UsageMeter, write_db_heartbeats
from botsolana.core.logging import configure_logging, get_logger
from botsolana.core.secrets import SecretError, read_secret
from botsolana.db.session import create_engine
from botsolana.providers.dexscreener import DexScreenerClient
from botsolana.providers.exchange_rate import SolBrlRate
from botsolana.providers.helius import PROVIDER as HELIUS_PROVIDER
from botsolana.providers.helius import HeliusClient
from botsolana.providers.http import build_client
from botsolana.providers.pumpportal import PumpPortalMigrationStream

DETECTOR_COMPONENT = "detector"
MARKET_COMPONENT = "market_data"
ONCHAIN_COMPONENT = "onchain_data"
SERVICE_NAME = "collector"
SOURCE_NAME = "pumpportal"
MARKET_SOURCE_NAME = "dexscreener"
HEALTH_FILE = health_file(SERVICE_NAME)

log = get_logger("botsolana.collector")


async def run() -> None:
    config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
    providers = config.providers
    collector = config.collector
    helius_key = read_secret("helius_api_key")
    clock = SystemClock()
    service = ServiceIdentity(SERVICE_NAME, __version__, started_at=clock.now())
    engine = create_engine(application_name="botsolana-collector")
    market_http = build_client(providers.dexscreener.timeout_seconds)
    rates_http = build_client(providers.sol_brl.timeout_seconds)
    helius_http = build_client(providers.helius.timeout_seconds)
    repository = CollectorRepository(engine)
    detector_gaps = GapTracker(repository, clock, DETECTOR_COMPONENT)
    market_gaps = GapTracker(repository, clock, MARKET_COMPONENT)
    onchain_gaps = GapTracker(repository, clock, ONCHAIN_COMPONENT)
    all_gaps = (detector_gaps, market_gaps, onchain_gaps)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        for gaps in all_gaps:
            await gaps.reconcile_on_startup()

        stream = PumpPortalMigrationStream(providers.pumpportal, detector_gaps)
        detector = WindowedDetector(
            MigrationDetector(
                stream,
                repository,
                clock,
                source_name=SOURCE_NAME,
                ignored=collector.ignored_mints,
            ),
            detector_gaps,
            clock,
            collector.windows,
            collector.window_rules,
        )
        now = clock.now()
        day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
        spent = estimate_spent(
            *await repository.onchain_snapshots_since(day_start), providers.helius
        )
        helius = HeliusClient(providers.helius, helius_key, helius_http)
        onchain = OnchainEnricher(
            source=helius,
            budget=CreditBudget(providers.helius, collector.windows, spent_today=spent, now=now),
            config=collector.onchain,
            windows=collector.windows,
            gaps=onchain_gaps,
            tick_seconds=collector.snapshot_tick_seconds,
            clock_now=clock.now,
        )
        log.info("helius_budget", spent_today_estimate=spent)
        rates = SolBrlRate(providers.sol_brl, rates_http)
        snapshots = SnapshotScheduler(
            DexScreenerClient(providers.dexscreener, market_http),
            rates,
            repository,
            market_gaps,
            collector,
            clock_now=clock.now,
            source_name=MARKET_SOURCE_NAME,
            onchain=onchain,
        )
        tasks = [
            asyncio.create_task(detector.run(), name="detector"),
            asyncio.create_task(snapshots.run(), name="snapshots"),
            asyncio.create_task(write_heartbeats(HEALTH_FILE, clock), name="heartbeat"),
            asyncio.create_task(
                write_db_heartbeats(
                    repository, clock, service, [UsageMeter(HELIUS_PROVIDER, helius)]
                ),
                name="db_heartbeat",
            ),
            asyncio.create_task(
                SuspendWatcher(
                    repository,
                    clock,
                    [g.component for g in all_gaps],
                    interval=timedelta(seconds=HEARTBEAT_SECONDS),
                    threshold=timedelta(seconds=MAX_AGE_SECONDS),
                ).run(),
                name="suspend_watcher",
            ),
            asyncio.create_task(stop.wait(), name="stop"),
        ]
        wallet = collector.test_wallet
        if wallet.address is None:
            log.info("test_wallet_disabled", reason="collector.test_wallet.address vazio")
        else:
            importer = WatchedWalletImporter(wallet.address, wallet, helius, rates, repository)
            tasks.append(asyncio.create_task(importer.run(), name="test_wallet"))
        log.info("collector_started")
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.get_name() != "stop" and (exc := task.exception()) is not None:
                raise exc
        for gaps in all_gaps:
            await gaps.on_shutdown()
        log.info("collector_stopped")
    finally:
        await market_http.aclose()
        await rates_http.aclose()
        await helius_http.aclose()
        await engine.dispose()


def main() -> int:
    configure_logging(service="collector", level=os.environ.get("BOTSOLANA_LOG_LEVEL", "INFO"))
    try:
        asyncio.run(run())
    except ConfigError as exc:
        log.error("invalid_config", error=str(exc))
        return 2
    except SecretError as exc:
        log.error("missing_secret", error=str(exc))
        return 2
    except Exception:
        log.exception("collector_crashed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Serviço do coletor: `python -m botsolana.collector`.

Tarefas concorrentes:
- detector: grava cada token migrado (RF1.1);
- snapshots: dados de mercado com frequência decrescente (RF1.2 a RF1.4);
- batimento para o healthcheck do container.
Cada componente registra as próprias lacunas (RF1.5).

Variáveis de ambiente: as de conexão ao banco (ver botsolana.db.session) e
BOTSOLANA_CONFIG (caminho do config.yaml), BOTSOLANA_LOG_LEVEL (padrão INFO).
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from pathlib import Path

from botsolana.collector.detector import MigrationDetector
from botsolana.collector.gaps import GapTracker
from botsolana.collector.health import HEALTH_FILE, write_heartbeats
from botsolana.collector.repository import CollectorRepository
from botsolana.collector.snapshots import SnapshotScheduler
from botsolana.core.clock import SystemClock
from botsolana.core.config import ConfigError, load_config
from botsolana.core.logging import configure_logging, get_logger
from botsolana.db.session import create_engine
from botsolana.providers.dexscreener import DexScreenerClient
from botsolana.providers.exchange_rate import SolBrlRate
from botsolana.providers.http import build_client
from botsolana.providers.pumpportal import PumpPortalMigrationStream

DETECTOR_COMPONENT = "detector"
MARKET_COMPONENT = "market_data"
SOURCE_NAME = "pumpportal"
MARKET_SOURCE_NAME = "dexscreener"

log = get_logger("botsolana.collector")


async def run() -> None:
    config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
    providers = config.providers
    clock = SystemClock()
    engine = create_engine(application_name="botsolana-collector")
    market_http = build_client(providers.dexscreener.timeout_seconds)
    rates_http = build_client(providers.sol_brl.timeout_seconds)
    repository = CollectorRepository(engine)
    detector_gaps = GapTracker(repository, clock, DETECTOR_COMPONENT)
    market_gaps = GapTracker(repository, clock, MARKET_COMPONENT)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        for gaps in (detector_gaps, market_gaps):
            await gaps.reconcile_on_startup()

        stream = PumpPortalMigrationStream(providers.pumpportal, detector_gaps)
        detector = MigrationDetector(stream, repository, clock, source_name=SOURCE_NAME)
        snapshots = SnapshotScheduler(
            DexScreenerClient(providers.dexscreener, market_http),
            SolBrlRate(providers.sol_brl, rates_http),
            repository,
            market_gaps,
            config.collector,
            clock_now=clock.now,
            source_name=MARKET_SOURCE_NAME,
        )
        tasks = [
            asyncio.create_task(detector.run(), name="detector"),
            asyncio.create_task(snapshots.run(), name="snapshots"),
            asyncio.create_task(write_heartbeats(HEALTH_FILE, clock), name="heartbeat"),
            asyncio.create_task(stop.wait(), name="stop"),
        ]
        log.info("collector_started")
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.get_name() != "stop" and (exc := task.exception()) is not None:
                raise exc
        for gaps in (detector_gaps, market_gaps):
            await gaps.on_shutdown()
        log.info("collector_stopped")
    finally:
        await market_http.aclose()
        await rates_http.aclose()
        await engine.dispose()


def main() -> int:
    configure_logging(service="collector", level=os.environ.get("BOTSOLANA_LOG_LEVEL", "INFO"))
    try:
        asyncio.run(run())
    except ConfigError as exc:
        log.error("invalid_config", error=str(exc))
        return 2
    except Exception:
        log.exception("collector_crashed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

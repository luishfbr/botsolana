"""Serviço do coletor: `python -m botsolana.collector`.

Nesta etapa: detecção de migrações (RF1.1) e registro de lacunas (RF1.5).
Os snapshots (RF1.2/RF1.3) entram nas próximas etapas.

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
from botsolana.core.clock import SystemClock
from botsolana.core.config import ConfigError, load_config
from botsolana.core.logging import configure_logging, get_logger
from botsolana.db.session import create_engine
from botsolana.providers.pumpportal import PumpPortalMigrationStream

DETECTOR_COMPONENT = "detector"
SOURCE_NAME = "pumpportal"

log = get_logger("botsolana.collector")


async def run() -> None:
    config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
    clock = SystemClock()
    engine = create_engine(application_name="botsolana-collector")
    repository = CollectorRepository(engine)
    gaps = GapTracker(repository, clock, DETECTOR_COMPONENT)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        await gaps.reconcile_on_startup()
        stream = PumpPortalMigrationStream(config.providers.pumpportal, gaps)
        detector = MigrationDetector(stream, repository, clock, source_name=SOURCE_NAME)
        tasks = [
            asyncio.create_task(detector.run(), name="detector"),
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
        await gaps.on_shutdown()
        log.info("collector_stopped")
    finally:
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

"""Serviço do screener: `python -m botsolana.screener` (RF2; ADR 0012).

Tarefas concorrentes:
- screener: avalia cada snapshot novo de tokens com menos de `max_age_minutes`;
- batimento para o healthcheck do container e no banco, para o painel.

Variáveis de ambiente: as de conexão ao banco (papel botsolana_screener; ver
botsolana.db.session), BOTSOLANA_CONFIG (caminho do config.yaml) e
BOTSOLANA_LOG_LEVEL (padrão INFO). Nenhum segredo além da senha do banco: o
RugCheck não usa chave.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from pathlib import Path

from botsolana import __version__
from botsolana.core.clock import SystemClock
from botsolana.core.config import ConfigError, load_config
from botsolana.core.health import health_file, write_heartbeats
from botsolana.core.heartbeat import ServiceIdentity, write_db_heartbeats
from botsolana.core.logging import configure_logging, get_logger
from botsolana.core.secrets import SecretError
from botsolana.db.session import DatabaseConfigError, create_engine
from botsolana.providers.http import build_client
from botsolana.providers.rugcheck import RugCheckClient
from botsolana.screener.repository import ScreenerRepository
from botsolana.screener.rules import screener_version
from botsolana.screener.service import Screener

SERVICE_NAME = "screener"
HEALTH_FILE = health_file(SERVICE_NAME)

log = get_logger("botsolana.screener")


async def run() -> None:
    config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
    clock = SystemClock()
    service = ServiceIdentity(SERVICE_NAME, __version__, started_at=clock.now())
    engine = create_engine(application_name="botsolana-screener")
    rugcheck_http = build_client(config.providers.rugcheck.timeout_seconds)
    repository = ScreenerRepository(engine)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        screener = Screener(
            repository,
            RugCheckClient(config.providers.rugcheck, rugcheck_http),
            config.screener,
            clock_now=clock.now,
            ignored=config.collector.ignored_mints.keys(),
        )
        tasks = [
            asyncio.create_task(screener.run(), name="screener"),
            asyncio.create_task(write_heartbeats(HEALTH_FILE, clock), name="heartbeat"),
            asyncio.create_task(
                write_db_heartbeats(repository, clock, service, []), name="db_heartbeat"
            ),
            asyncio.create_task(stop.wait(), name="stop"),
        ]
        log.info("screener_started", version=screener_version(config.screener))
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.get_name() != "stop" and (exc := task.exception()) is not None:
                raise exc
        log.info("screener_stopped")
    finally:
        await rugcheck_http.aclose()
        await engine.dispose()


def main() -> int:
    configure_logging(service=SERVICE_NAME, level=os.environ.get("BOTSOLANA_LOG_LEVEL", "INFO"))
    try:
        asyncio.run(run())
    except (ConfigError, DatabaseConfigError) as exc:
        log.error("invalid_config", error=str(exc))
        return 2
    except SecretError as exc:
        log.error("missing_secret", error=str(exc))
        return 2
    except Exception:
        log.exception("screener_crashed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

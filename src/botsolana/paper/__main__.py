"""Serviço de paper trading: `python -m botsolana.paper` (RF3; ADR 0024).

Tarefas concorrentes:
- paper: a cada `tick_seconds`, checa as saídas das posições abertas e as entradas;
- batimento para o healthcheck do container e no banco, para o painel.

Variáveis de ambiente: as de conexão ao banco (papel botsolana_paper; ver
botsolana.db.session), BOTSOLANA_CONFIG (caminho do config.yaml) e
BOTSOLANA_LOG_LEVEL (padrão INFO). Nenhum segredo além da senha do banco: o Jupiter
e as cotações SOL/BRL não usam chave, e a Fase 2 não tem carteira.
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
from botsolana.paper.repository import PaperRepository
from botsolana.paper.service import PaperTrader
from botsolana.paper.signals import build_signal
from botsolana.providers.exchange_rate import SolBrlRate
from botsolana.providers.http import build_client
from botsolana.providers.jupiter import JupiterClient

SERVICE_NAME = "paper"
HEALTH_FILE = health_file(SERVICE_NAME)

log = get_logger("botsolana.paper")


async def run() -> None:
    config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
    providers = config.providers
    clock = SystemClock()
    service = ServiceIdentity(SERVICE_NAME, __version__, started_at=clock.now())
    engine = create_engine(application_name="botsolana-paper")
    jupiter_http = build_client(providers.jupiter.timeout_seconds)
    rates_http = build_client(providers.sol_brl.timeout_seconds)
    repository = PaperRepository(engine)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        entry_signal = build_signal(config.paper.entry_signal)
        trader = PaperTrader(
            repository,
            JupiterClient(providers.jupiter, jupiter_http),
            SolBrlRate(providers.sol_brl, rates_http),
            config,
            entry_signal,
            clock_now=clock.now,
        )
        tasks = [
            asyncio.create_task(trader.run(), name="paper"),
            asyncio.create_task(write_heartbeats(HEALTH_FILE, clock), name="heartbeat"),
            asyncio.create_task(
                write_db_heartbeats(repository, clock, service, []), name="db_heartbeat"
            ),
            asyncio.create_task(stop.wait(), name="stop"),
        ]
        log.info("paper_started", signal=entry_signal.name)
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.get_name() != "stop" and (exc := task.exception()) is not None:
                raise exc
        log.info("paper_stopped")
    finally:
        await jupiter_http.aclose()
        await rates_http.aclose()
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
        log.exception("paper_crashed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

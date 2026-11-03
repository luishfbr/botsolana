"""Laboratório de paper trading rápido (ADR 0025).

Uso:
    uv run python -m botsolana.lab            # roda (Ctrl+C para parar)
    uv run python -m botsolana.lab report     # relatório a partir do SQLite
    uv run python -m botsolana.lab report dias [arquivos]  # por dia e portfólio (ADR 0030)
    uv run python -m botsolana.lab whatif [estratégia]  # outras saídas nos mesmos trades
    uv run python -m botsolana.lab regime [estratégia]  # resultado por faixa do termômetro

Variáveis opcionais: BOTSOLANA_LAB_CONFIG (padrão config/lab.yaml) e
BOTSOLANA_LAB_DATA (padrão data/).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
from pathlib import Path

from botsolana.core.clock import SystemClock
from botsolana.core.logging import configure_logging, get_logger
from botsolana.lab.chain.pumpfun import PUMP_PROGRAM
from botsolana.lab.chain.ws import LogsFeed
from botsolana.lab.config import LabConfig, load_lab_config
from botsolana.lab.dex import dex_loop
from botsolana.lab.engine import LabEngine
from botsolana.lab.metadata import metadata_loop
from botsolana.lab.prices import fetch_sol_usd
from botsolana.lab.regime import regime_report
from botsolana.lab.reload import ConfigWatcher
from botsolana.lab.report import daily_report, live_summary, sqlite_report
from botsolana.lab.store import LabStore
from botsolana.lab.whatif import whatif_report
from botsolana.providers.http import ProviderError, build_client

log = get_logger(__name__)

TICK_SECONDS = 1
RELOAD_SECONDS = 5


def _paths() -> tuple[Path, Path]:
    config = Path(os.environ.get("BOTSOLANA_LAB_CONFIG", "config/lab.yaml"))
    data = Path(os.environ.get("BOTSOLANA_LAB_DATA", "data"))
    return config, data


async def _sol_usd_loop(engine: LabEngine) -> None:
    async with build_client(engine.config.sol_usd.timeout_seconds) as client:
        while True:
            try:
                engine.sol_usd = await fetch_sol_usd(engine.config.sol_usd, client)
            except ProviderError as exc:
                log.warning("lab_sol_usd_unavailable", error=str(exc))
            await asyncio.sleep(engine.config.sol_usd.cache_seconds)


async def _tick_loop(engine: LabEngine, feed: LogsFeed) -> None:
    while True:
        subscribe, unsubscribe = engine.tick()
        for pool in subscribe:
            await feed.subscribe(pool)
        for pool in unsubscribe:
            await feed.unsubscribe(pool)
        await asyncio.sleep(TICK_SECONDS)


async def _reload_loop(engine: LabEngine, watcher: ConfigWatcher) -> None:
    while True:
        await asyncio.sleep(RELOAD_SECONDS)
        config, error = watcher.poll()
        if error:
            print(f"⚠ lab.yaml com erro, mantendo a versão anterior:\n{error[:800]}", flush=True)
        elif config is not None:
            engine.reconfigure(config)
            names = ", ".join(n for n, s in config.strategies.items() if s.enabled)
            print(f"✔ config recarregada. Estratégias ativas: {names}", flush=True)


async def _summary_loop(engine: LabEngine, feed: LogsFeed, clock: SystemClock) -> None:
    while True:
        await asyncio.sleep(engine.config.report.summary_seconds)
        print(live_summary(engine, feed, clock.now()), flush=True)


async def run(config: LabConfig, config_path: Path, data: Path) -> None:
    clock = SystemClock()
    store = LabStore(data / "lab.sqlite")
    engine = LabEngine(config, store, now=clock.now, notify=lambda m: print(m, flush=True))
    feed = LogsFeed(config.feed, (PUMP_PROGRAM,), engine.on_logs)
    restored = sum(len(w.open) for w in engine.wallets.values())
    print(
        f"Laboratório ligado. {len(config.strategies)} estratégias, {restored} posições"
        f" restauradas. Log detalhado em {data / 'lab.log'}. Ctrl+C para parar.",
        flush=True,
    )
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(feed.run())
            group.create_task(_tick_loop(engine, feed))
            group.create_task(_sol_usd_loop(engine))
            group.create_task(_reload_loop(engine, ConfigWatcher(config_path)))
            group.create_task(_summary_loop(engine, feed, clock))
            group.create_task(
                metadata_loop(
                    lambda: engine.config.metadata,
                    engine.take_metadata_requests,
                    engine.on_metadata,
                )
            )
            group.create_task(
                dex_loop(lambda: engine.config.dexscreener, engine.take_dex_requests, engine.on_dex)
            )
    finally:
        store.close()


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else None
    if command not in (None, "report", "whatif", "regime"):
        # Qualquer outro argumento (inclusive --help) só mostra o uso: nunca liga o bot.
        print(__doc__)
        return 0 if command in ("-h", "--help", "help") else 2
    config_path, data = _paths()
    config = load_lab_config(config_path)
    if argv[1:3] == ["report", "dias"]:
        paths = [Path(a) for a in argv[3:]] or [data / "lab.sqlite"]
        print(daily_report(paths, config.wallet.initial_sol))
        return 0
    if argv[1:2] == ["report"]:
        print(sqlite_report(data / "lab.sqlite", config.wallet.initial_sol))
        return 0
    if argv[1:2] == ["whatif"]:
        strategy = argv[2] if len(argv) > 2 else None
        print(whatif_report(data / "lab.sqlite", config, strategy))
        return 0
    if command == "regime":
        print(regime_report(data / "lab.sqlite", argv[2] if len(argv) > 2 else None))
        return 0
    data.mkdir(parents=True, exist_ok=True)
    with (data / "lab.log").open("a", encoding="utf-8", buffering=1) as log_file:
        configure_logging("lab", stream=log_file)
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run(config, config_path, data))
    print("\nLaboratório parado. Posições abertas continuam no SQLite e voltam no próximo início.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

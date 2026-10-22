"""Healthcheck do container: o serviço grava um "batimento" periódico num arquivo.

O Docker considera o container saudável enquanto o arquivo for recente. Isso
prova que o loop assíncrono está respondendo; o estado das conexões externas é
acompanhado pelas lacunas (RF1.5) e pelo batimento no banco (ADR 0008).

Uso no healthcheck:  python -m botsolana.core.health <serviço>
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

from botsolana.core.clock import Clock

# /tmp é um tmpfs privado do container (read_only no Compose); não é compartilhado.
HEALTH_DIR = Path("/tmp")  # noqa: S108  # nosec B108
HEARTBEAT_SECONDS = 30
MAX_AGE_SECONDS = 90


def health_file(service: str) -> Path:
    return HEALTH_DIR / f"botsolana-{service}.health"


async def write_heartbeats(path: Path, clock: Clock, interval: float = HEARTBEAT_SECONDS) -> None:
    while True:
        await asyncio.to_thread(path.write_text, clock.now().isoformat(), encoding="utf-8")
        await asyncio.sleep(interval)


def is_healthy(path: Path, max_age: float = MAX_AGE_SECONDS, now: float | None = None) -> bool:
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except FileNotFoundError:
        return False
    return age <= max_age


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isidentifier():
        sys.exit("uso: python -m botsolana.core.health <serviço>")
    sys.exit(0 if is_healthy(health_file(sys.argv[1])) else 1)

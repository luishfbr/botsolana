"""Healthcheck do container: o painel responde em `/healthz`?

Uso no healthcheck:  python -m botsolana.dashboard.health
"""

from __future__ import annotations

import os
import sys
import urllib.request
from pathlib import Path

from botsolana.core.config import load_config

TIMEOUT_SECONDS = 3


def is_healthy(port: int) -> bool:
    url = f"http://127.0.0.1:{port}/healthz"  # sempre local; nunca uma URL externa
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:  # nosec B310
            return bool(response.status == 200)
    except OSError:
        return False


if __name__ == "__main__":
    config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
    sys.exit(0 if is_healthy(config.dashboard.port) else 1)

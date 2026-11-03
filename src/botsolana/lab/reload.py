"""Recarrega `config/lab.yaml` quando o arquivo muda (ADR 0025).

Confere a data de modificação. Um arquivo inválido é recusado e avisado, e a versão
anterior continua valendo até o arquivo ser corrigido.
"""

from __future__ import annotations

from pathlib import Path

from botsolana.core.config import ConfigError
from botsolana.core.logging import get_logger
from botsolana.lab.config import LabConfig, load_lab_config

log = get_logger(__name__)


class ConfigWatcher:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._mtime = self._stat()

    def _stat(self) -> float:
        try:
            return self._path.stat().st_mtime
        except OSError:
            return 0.0

    def poll(self) -> tuple[LabConfig | None, str | None]:
        """(nova configuração, erro). Os dois `None` = nada mudou."""
        mtime = self._stat()
        if mtime == self._mtime:
            return None, None
        self._mtime = mtime
        try:
            config = load_lab_config(self._path)
        except (ConfigError, OSError) as exc:
            log.warning("lab_config_rejected", error=str(exc)[:2000])
            return None, str(exc)
        log.info("lab_config_reloaded", strategies=sorted(config.strategies))
        return config, None

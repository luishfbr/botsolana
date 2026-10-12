"""Leitura de segredos montados como Docker secrets.

- Segredos vêm só de arquivos (padrão: `/run/secrets/<nome>`), nunca de
  variáveis de ambiente nem do código (CLAUDE.md §6).
- O valor volta como `SecretStr`, que não aparece em `repr`, logs ou tracebacks.
- O nome é validado para impedir path traversal (`../`).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import SecretStr

DEFAULT_SECRETS_DIR = Path("/run/secrets")
SECRETS_DIR_ENV = "BOTSOLANA_SECRETS_DIR"
_VALID_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class SecretError(RuntimeError):
    """Segredo ausente, vazio ou com nome inválido."""


def secrets_dir() -> Path:
    """Diretório de segredos; pode ser trocado só para desenvolvimento local e testes."""
    return Path(os.environ.get(SECRETS_DIR_ENV, str(DEFAULT_SECRETS_DIR)))


def read_secret(name: str, directory: Path | None = None) -> SecretStr:
    if not _VALID_NAME.fullmatch(name):
        raise SecretError(f"nome de segredo inválido: {name!r}")
    path = (directory or secrets_dir()) / name
    try:
        value = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError as exc:
        raise SecretError(f"segredo '{name}' não encontrado em {path.parent}") from exc
    except OSError as exc:
        raise SecretError(f"não foi possível ler o segredo '{name}': {exc.strerror}") from exc
    if not value:
        raise SecretError(f"segredo '{name}' está vazio")
    return SecretStr(value)

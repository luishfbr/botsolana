"""Logs estruturados em JSON (um evento por linha), com redação de segredos.

Uso:
    from botsolana.core.logging import configure_logging, get_logger
    configure_logging(service="collector")
    log = get_logger(__name__)
    log.info("token_detected", mint=mint, reason="new_pool")

Qualquer campo cujo nome sugira segredo (password, token, secret, key...) é
substituído por "[REDACTED]" antes de ser escrito, como última barreira.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import MutableMapping
from typing import Any, TextIO

import structlog
from pydantic import SecretStr

REDACTED = "[REDACTED]"
QUIET_LOGGERS = ("httpx", "httpcore")
# "token" sozinho NÃO entra: aqui "token" é o ativo negociado (mint, token_amount...).
# Só nomes de credenciais: auth_token, bot_token, telegram_token, api_key, password...
_SENSITIVE_KEY = re.compile(
    r"(pass(word)?|secret|api[_-]?key|private[_-]?key|seed|mnemonic|authorization|cookie"
    r"|(auth|access|refresh|bearer|bot|telegram|session)[_-]?token)",
    re.IGNORECASE,
)


def _redact(value: Any, key: str = "") -> Any:
    if isinstance(value, SecretStr) or (key and _SENSITIVE_KEY.search(key)):
        return REDACTED
    if isinstance(value, dict):
        return {k: _redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_redact(v) for v in value)
    return value


def redact_secrets(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict):
        if key != "event":
            event_dict[key] = _redact(event_dict[key], key)
    return event_dict


def configure_logging(
    service: str, level: str = "INFO", *, cache: bool = True, stream: TextIO | None = None
) -> None:
    """Configura structlog e o logging padrão para emitir JSON no stdout.

    `cache=False` só em testes, para o logger seguir o stdout capturado pelo pytest.
    `stream`: outro destino (ex.: arquivo do laboratório, que usa o terminal para o resumo).
    """
    out = stream or sys.stdout
    numeric_level = logging.getLevelNamesMapping().get(level.upper())
    if numeric_level is None:
        raise ValueError(f"nível de log inválido: {level}")

    logging.basicConfig(format="%(message)s", stream=out, level=numeric_level, force=True)
    # O httpx registra cada requisição com a URL completa em INFO; algumas URLs levam
    # chave de API na query string (Helius). Só avisos e erros dessas bibliotecas passam.
    for noisy in QUIET_LOGGERS:
        logging.getLogger(noisy).setLevel(max(numeric_level, logging.WARNING))
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            redact_secrets,
            structlog.processors.format_exc_info,
            structlog.processors.EventRenamer("msg"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(file=stream),
        cache_logger_on_first_use=cache,
    )
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(service=service)


def get_logger(name: str) -> structlog.typing.FilteringBoundLogger:
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger(name)
    return logger

"""Conexão com o PostgreSQL.

A URL é montada a partir de variáveis de ambiente não sensíveis (host, porta,
banco, usuário) e da senha lida de um Docker secret. Cada serviço usa o seu
próprio papel de banco (CLAUDE.md §6).

Variáveis:
    BOTSOLANA_DB_HOST             (padrão: db)
    BOTSOLANA_DB_PORT             (padrão: 5432)
    BOTSOLANA_DB_NAME             (padrão: botsolana)
    BOTSOLANA_DB_USER             (obrigatória)
    BOTSOLANA_DB_PASSWORD_SECRET  nome do secret com a senha (obrigatória)
    BOTSOLANA_DATABASE_URL        alternativa completa, só para testes locais
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from botsolana.core.secrets import read_secret

DATABASE_URL_ENV = "BOTSOLANA_DATABASE_URL"


class DatabaseConfigError(RuntimeError):
    """Variáveis de conexão ausentes ou inválidas."""


def database_url(env: Mapping[str, str] | None = None) -> URL:
    env = os.environ if env is None else env
    if raw := env.get(DATABASE_URL_ENV):
        return make_url(raw)

    missing = [k for k in ("BOTSOLANA_DB_USER", "BOTSOLANA_DB_PASSWORD_SECRET") if not env.get(k)]
    if missing:
        raise DatabaseConfigError(f"variáveis obrigatórias ausentes: {', '.join(missing)}")
    try:
        port = int(env.get("BOTSOLANA_DB_PORT", "5432"))
    except ValueError as exc:
        raise DatabaseConfigError("BOTSOLANA_DB_PORT deve ser um número") from exc

    password = read_secret(env["BOTSOLANA_DB_PASSWORD_SECRET"])
    return URL.create(
        "postgresql+asyncpg",
        username=env["BOTSOLANA_DB_USER"],
        password=password.get_secret_value(),
        host=env.get("BOTSOLANA_DB_HOST", "db"),
        port=port,
        database=env.get("BOTSOLANA_DB_NAME", "botsolana"),
    )


def create_engine(
    url: URL | None = None,
    *,
    application_name: str = "botsolana",
    search_path: str | None = None,
) -> AsyncEngine:
    """Engine assíncrona com timeouts, para nenhuma consulta travar um serviço.

    `search_path` sobrescreve o padrão do papel no banco (usado pelas migrações).
    """
    server_settings = {
        "application_name": application_name,
        "timezone": "UTC",
        "statement_timeout": "30000",
        "idle_in_transaction_session_timeout": "60000",
    }
    if search_path is not None:
        server_settings["search_path"] = search_path
    return create_async_engine(
        url or database_url(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=30,
        connect_args={
            "timeout": 10,
            "command_timeout": 30,
            "server_settings": server_settings,
        },
    )


def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)

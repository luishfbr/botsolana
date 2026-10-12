"""Ambiente do Alembic (assíncrono, asyncpg).

- Usa o papel `botsolana_owner` em produção (dono do schema).
- Só enxerga objetos do schema `botsolana`.
- Cada migração roda numa transação: falhou, nada é aplicado.
"""

from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy import text
from sqlalchemy.engine import Connection

from botsolana.db.models import SCHEMA, Base
from botsolana.db.session import create_engine, database_url

target_metadata = Base.metadata


def _include_name(name: str | None, type_: str, _parent: object) -> bool:
    if type_ == "schema":
        return name == SCHEMA
    return True


def _configure(connection: Connection | None = None, **kwargs: object) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table_schema=SCHEMA,
        include_schemas=True,
        include_name=_include_name,
        compare_type=True,
        compare_server_default=True,
        **kwargs,  # type: ignore[arg-type]
    )


def run_migrations_offline() -> None:
    """Gera o SQL sem conectar (`alembic upgrade head --sql`), para revisão."""
    _configure(url=database_url().render_as_string(hide_password=True), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection: Connection) -> None:
    # O schema já existe em produção (criado no init do banco). Em testes/CI, é criado aqui.
    connection.execute(
        text(
            "DO $$ BEGIN "  # noqa: S608 - SCHEMA é constante do código, não entrada externa
            f"IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = '{SCHEMA}') "
            f"THEN CREATE SCHEMA {SCHEMA}; END IF; END $$"
        )
    )
    _configure(connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    # Todos os objetos das migrações têm schema explícito. Tirar `botsolana` do
    # search_path faz o Alembic tratá-lo como schema nomeado ao comparar modelos.
    engine = create_engine(application_name="botsolana-migrations", search_path="pg_catalog")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(_run_sync)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())

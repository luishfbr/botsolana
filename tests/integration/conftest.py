"""Fixtures de integração: precisam de um PostgreSQL de teste.

Defina BOTSOLANA_TEST_DATABASE_URL (ex.: no CI) apontando para um banco
DESCARTÁVEL: os testes sobem e derrubam o schema inteiro.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from botsolana.db.session import DATABASE_URL_ENV, create_engine

ROOT = Path(__file__).resolve().parents[2]
TEST_URL_ENV = "BOTSOLANA_TEST_DATABASE_URL"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "integration" in item.nodeid:
            item.add_marker(pytest.mark.integration)
            if not os.environ.get(TEST_URL_ENV):
                item.add_marker(pytest.mark.skip(reason=f"{TEST_URL_ENV} não definida"))


@pytest.fixture(scope="session")
def database_url() -> str:
    return os.environ[TEST_URL_ENV]


@pytest.fixture(scope="session")
def alembic_config(database_url: str) -> Iterator[Config]:
    previous = os.environ.get(DATABASE_URL_ENV)
    os.environ[DATABASE_URL_ENV] = database_url
    try:
        yield Config(str(ROOT / "alembic.ini"))
    finally:
        if previous is None:
            os.environ.pop(DATABASE_URL_ENV, None)
        else:
            os.environ[DATABASE_URL_ENV] = previous


@pytest.fixture(scope="session")
def migrated(alembic_config: Config) -> Config:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    return alembic_config


@pytest.fixture
async def engine(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    from sqlalchemy.engine import make_url

    eng = create_engine(make_url(database_url), application_name="botsolana-tests")
    yield eng
    await eng.dispose()


@pytest.fixture
async def conn(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Conexão dentro de uma transação que é desfeita no fim de cada teste."""
    async with engine.connect() as connection:
        transaction = await connection.begin()
        await connection.exec_driver_sql("SET search_path TO botsolana")
        yield connection
        await transaction.rollback()

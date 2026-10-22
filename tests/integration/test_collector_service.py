"""Serviço do coletor de ponta a ponta, com o stream de migrações simulado."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

import botsolana.collector.__main__ as service
from botsolana.collector.gaps import REASON_SHUTDOWN
from botsolana.core.secrets import SECRETS_DIR_ENV
from botsolana.db.session import DATABASE_URL_ENV
from botsolana.providers.base import ConnectionListener, MigrationEvent

MINT = "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R"
ROOT = Path(__file__).resolve().parents[2]


class FakeMarket:
    max_batch = 30

    def __init__(self, *_args: Any) -> None: ...

    async def fetch(self, mints: Any) -> dict[str, Any]:
        return {}


class FakeRates:
    def __init__(self, *_args: Any) -> None: ...

    async def sol_brl(self) -> Any:
        from decimal import Decimal

        return Decimal(850)


class FakeHelius:
    def __init__(self, *_args: Any) -> None:
        self.credits_spent = 0
        self.requests_made = 0

    async def mint_info(self, mint: str) -> None:
        return None

    async def largest_accounts(self, mint: str) -> list[Any]:
        return []

    async def owners(self, accounts: Sequence[str]) -> dict[str, str]:
        return {}

    async def holder_count(self, mint: str) -> None:
        return None

    # Carteira de teste (ADR 0008): sem histórico.
    async def signatures(
        self, address: str, *, limit: int, before: str | None, until: str | None
    ) -> list[Any]:
        return []

    async def wallet_transaction(self, signature: str, wallet: str) -> None:
        return None


def _config_with_open_window(tmp_path: Path) -> Path:
    """Config do repositório com uma janela de coleta cobrindo o momento atual."""
    raw = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
    now = datetime.now(UTC)
    raw["collector"]["windows"] = [
        {
            "start": (now - timedelta(days=1)).isoformat(),
            "end": (now + timedelta(days=9)).isoformat(),
        }
    ]
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


class FakeStream:
    def __init__(self, _config: Any, listener: ConnectionListener) -> None:
        self._listener = listener

    async def events(self) -> AsyncGenerator[MigrationEvent]:
        await self._listener.on_connected()
        yield MigrationEvent(mint=MINT)
        # Fim do stream: o serviço encerra como num desligamento normal.


@pytest.fixture
async def admin(migrated: Config, database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(make_url(database_url))
    truncate = text(
        "TRUNCATE botsolana.collector_gaps, botsolana.token_snapshots, botsolana.tokens,"
        " botsolana.service_heartbeats, botsolana.provider_usage RESTART IDENTITY CASCADE"
    )
    async with engine.begin() as conn:
        await conn.execute(truncate)
    yield engine
    async with engine.begin() as conn:
        await conn.execute(truncate)
    await engine.dispose()


async def test_service_detects_token_and_records_shutdown_gap(
    admin: AsyncEngine,
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DATABASE_URL_ENV, database_url)
    monkeypatch.setenv("BOTSOLANA_CONFIG", str(_config_with_open_window(tmp_path)))
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / "helius_api_key").write_text("fake-key", encoding="utf-8")
    monkeypatch.setenv(SECRETS_DIR_ENV, str(secrets))
    monkeypatch.setattr(service, "HeliusClient", FakeHelius)
    monkeypatch.setattr(service, "PumpPortalMigrationStream", FakeStream)
    monkeypatch.setattr(service, "DexScreenerClient", FakeMarket)
    monkeypatch.setattr(service, "SolBrlRate", FakeRates)
    monkeypatch.setattr(service, "HEALTH_FILE", tmp_path / "health")

    await service.run()

    async with admin.connect() as conn:
        tokens = (await conn.execute(text("SELECT mint, source FROM botsolana.tokens"))).all()
        gaps = (
            await conn.execute(
                text(
                    "SELECT component, ended_at, reason FROM botsolana.collector_gaps"
                    " WHERE component = 'detector' ORDER BY id"
                )
            )
        ).all()
        open_gaps = (
            await conn.execute(
                text(
                    "SELECT component, reason FROM botsolana.collector_gaps"
                    " WHERE ended_at IS NULL ORDER BY component"
                )
            )
        ).all()

    assert [tuple(t) for t in tokens] == [(MINT, "pumpportal")]
    # 1ª lacuna: inicialização (fechada ao conectar); 2ª: desligamento (aberta).
    assert gaps[0][0] == "detector"
    assert gaps[0][1] is not None
    assert (gaps[-1][0], gaps[-1][1], gaps[-1][2]) == ("detector", None, REASON_SHUTDOWN)
    # Uma lacuna aberta por componente após o desligamento. A do mercado pode ser a
    # de inicialização se o primeiro ciclo não chegou a rodar antes do encerramento.
    assert [g[0] for g in open_gaps] == ["detector", "market_data", "onchain_data"]
    assert open_gaps[0][1] == REASON_SHUTDOWN
    assert (tmp_path / "health").exists()

from pathlib import Path

import pytest

from botsolana.core.secrets import SECRETS_DIR_ENV
from botsolana.db.session import DatabaseConfigError, database_url


@pytest.fixture
def secret_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Senha com caracteres que precisam de escape numa URL.
    (tmp_path / "db_collector_password").write_text("p@ss:w/rd#1\n", encoding="utf-8")
    monkeypatch.setenv(SECRETS_DIR_ENV, str(tmp_path))
    return tmp_path


def test_builds_url_from_env_and_secret(secret_dir: Path) -> None:
    url = database_url(
        {
            "BOTSOLANA_DB_USER": "botsolana_collector",
            "BOTSOLANA_DB_PASSWORD_SECRET": "db_collector_password",
        }
    )
    assert url.drivername == "postgresql+asyncpg"
    assert (url.host, url.port, url.database) == ("db", 5432, "botsolana")
    assert url.username == "botsolana_collector"
    assert url.password == "p@ss:w/rd#1"  # noqa: S105 - senha falsa de teste
    assert "p@ss" not in str(url)  # a senha não aparece ao imprimir a URL


def test_missing_variables() -> None:
    with pytest.raises(DatabaseConfigError, match="BOTSOLANA_DB_USER"):
        database_url({})


def test_invalid_port(secret_dir: Path) -> None:
    with pytest.raises(DatabaseConfigError, match="PORT"):
        database_url(
            {
                "BOTSOLANA_DB_USER": "u",
                "BOTSOLANA_DB_PASSWORD_SECRET": "db_collector_password",
                "BOTSOLANA_DB_PORT": "abc",
            }
        )


def test_explicit_url_for_local_tests() -> None:
    url = database_url({"BOTSOLANA_DATABASE_URL": "postgresql+asyncpg://u@localhost:5433/x"})
    assert url.port == 5433

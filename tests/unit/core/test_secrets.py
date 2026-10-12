from pathlib import Path

import pytest

from botsolana.core.secrets import SECRETS_DIR_ENV, SecretError, read_secret


def test_reads_and_strips_secret(tmp_path: Path) -> None:
    (tmp_path / "db_password").write_text("s3nha-forte\n", encoding="utf-8")
    secret = read_secret("db_password", tmp_path)
    assert secret.get_secret_value() == "s3nha-forte"
    assert "s3nha" not in repr(secret)


def test_uses_env_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "telegram_token").write_text("abc", encoding="utf-8")
    monkeypatch.setenv(SECRETS_DIR_ENV, str(tmp_path))
    assert read_secret("telegram_token").get_secret_value() == "abc"


@pytest.mark.parametrize("name", ["../etc/passwd", "a/b", "", "UPPER", "x" * 65])
def test_rejects_invalid_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(SecretError, match="inválido"):
        read_secret(name, tmp_path)


def test_missing_secret(tmp_path: Path) -> None:
    with pytest.raises(SecretError, match="não encontrado"):
        read_secret("db_password", tmp_path)


def test_empty_secret(tmp_path: Path) -> None:
    (tmp_path / "db_password").write_text("\n", encoding="utf-8")
    with pytest.raises(SecretError, match="vazio"):
        read_secret("db_password", tmp_path)

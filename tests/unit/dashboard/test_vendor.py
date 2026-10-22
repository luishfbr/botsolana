"""Os arquivos de terceiros só mudam junto com a tabela de hashes do README."""

import hashlib
import re
from pathlib import Path

import pytest

import botsolana.dashboard

VENDOR = Path(botsolana.dashboard.__file__).parent / "static" / "vendor"
README = (VENDOR / "README.md").read_text(encoding="utf-8")
ROWS = re.findall(r"^\| `([\w.]+\.js)` \|.*\| `([0-9a-f]{64})` \|$", README, re.MULTILINE)


def test_every_vendored_file_is_listed() -> None:
    assert sorted(name for name, _ in ROWS) == sorted(p.name for p in VENDOR.glob("*.js"))


@pytest.mark.parametrize(("name", "expected"), ROWS)
def test_vendored_file_hash(name: str, expected: str) -> None:
    assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == expected

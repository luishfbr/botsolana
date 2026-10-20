"""Define a senha do painel: grava só o hash Argon2 em secrets/dashboard_password_hash.

Uso:  uv run python scripts/set_dashboard_password.py

- A senha é digitada sem eco e nunca é gravada, impressa nem passada como argumento.
- Exige no mínimo 16 caracteres. Um gerenciador de senhas é o jeito mais fácil.
- Para trocar a senha, rode de novo e confirme a substituição. Depois reinicie o
  painel (`docker compose up -d dashboard`).
"""

from __future__ import annotations

import getpass
import os
import stat
import sys
from pathlib import Path

from argon2 import PasswordHasher

SECRETS_DIR = Path(__file__).resolve().parent.parent / "secrets"
HASH_FILE = SECRETS_DIR / "dashboard_password_hash"
MIN_LENGTH = 16


def main() -> int:
    if HASH_FILE.exists():
        answer = input("Já existe uma senha do painel. Substituir? [s/N] ").strip().lower()
        if answer != "s":
            print("Nada foi alterado.")
            return 0
    password = getpass.getpass("Nova senha do painel: ")
    if len(password) < MIN_LENGTH:
        print(f"A senha precisa de pelo menos {MIN_LENGTH} caracteres.")
        return 1
    if getpass.getpass("Repita a senha: ") != password:
        print("As senhas não conferem.")
        return 1
    password_hash = PasswordHasher().hash(password)
    SECRETS_DIR.mkdir(exist_ok=True)
    SECRETS_DIR.chmod(0o700)
    # Mesmas permissões dos outros segredos: o Docker monta o arquivo no container.
    tmp = HASH_FILE.with_suffix(".tmp")
    fd = os.open(
        tmp,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH,
    )
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(password_hash)
    tmp.replace(HASH_FILE)
    print(f"Hash gravado em {HASH_FILE}. Reinicie o painel para usar a senha nova.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

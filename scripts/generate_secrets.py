"""Gera os arquivos de segredo locais em secrets/ (funciona no Windows e no Linux).

Uso:  uv run python scripts/generate_secrets.py

- Só cria o que ainda não existe; nunca sobrescreve um segredo.
- Senhas aleatórias de 256 bits (módulo `secrets`, criptograficamente seguro).
- Nada é impresso na tela.
- Permissões (Linux/VPS): a pasta fica 0700 (só o seu usuário entra) e os
  arquivos 0644, porque o Docker monta cada arquivo direto no container e o
  processo lá dentro (ex.: usuário `postgres`) precisa conseguir lê-lo.
"""

from __future__ import annotations

import os
import secrets
import stat
import sys
from pathlib import Path

SECRETS_DIR = Path(__file__).resolve().parent.parent / "secrets"

# Segredos gerados automaticamente (senhas internas do banco).
GENERATED = (
    "db_admin_password",
    "db_owner_password",
    "db_collector_password",
    "db_dashboard_password",
    "db_screener_password",
    "db_paper_password",
)


def main() -> int:
    SECRETS_DIR.mkdir(exist_ok=True)
    SECRETS_DIR.chmod(0o700)
    created = 0
    for name in GENERATED:
        path = SECRETS_DIR / name
        if path.exists():
            print(f"  mantido   {name}")
            continue
        fd = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(secrets.token_urlsafe(32))
        print(f"  criado    {name}")
        created += 1
    print(f"\n{created} segredo(s) criado(s) em {SECRETS_DIR}. Nunca versione esta pasta.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

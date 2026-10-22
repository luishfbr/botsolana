"""Instala os hooks do Git deste repositório (uma vez por máquina).

Uso:  uv run python scripts/install_git_hooks.py

- pre-commit: ruff, mypy, gitleaks etc. (via `pre-commit install`);
- pre-push: proteção local da main e contra force push (ADR 0007).

O pre-push não usa o pre-commit porque ele pula os pushes que apagam branches,
e apagar a main remota é justamente um dos casos a bloquear.
"""

from __future__ import annotations

import stat
import subprocess  # nosec B404
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK_SOURCE = ROOT / "scripts" / "git_hooks" / "pre_push.py"
WRAPPER = """#!/bin/sh
# Gerado por scripts/install_git_hooks.py — não edite aqui.
exec python3 "$(git rev-parse --show-toplevel)/scripts/git_hooks/pre_push.py" "$@"
"""


def main() -> int:
    subprocess.run(["pre-commit", "install"], cwd=ROOT, check=True)  # nosec B603 B607
    hooks_dir = subprocess.run(  # nosec B603 B607
        ["git", "rev-parse", "--git-path", "hooks"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    target = (ROOT / hooks_dir / "pre-push").resolve()
    if target.exists() and "install_git_hooks.py" not in target.read_text(encoding="utf-8"):
        print(f"ERRO: {target} já existe e não foi criado por este script.", file=sys.stderr)
        return 1
    target.write_text(WRAPPER, encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"pre-push instalado em {target} (fonte: {HOOK_SOURCE.relative_to(ROOT)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

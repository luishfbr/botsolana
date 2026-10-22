#!/usr/bin/env python3
"""Hook `pre-push` do Git: protege a `main` localmente (ADR 0007).

Recusa:
- qualquer push com destino à `main` (atualização, criação ou remoção): a `main`
  só recebe código pelo merge de PR, feito no GitHub;
- force push (histórico reescrito) em qualquer branch. Fora da `main`, pode ser
  liberado conscientemente com BOTSOLANA_ALLOW_FORCE_PUSH=1.

Instalado por `scripts/install_git_hooks.py`. Só usa a biblioteca padrão: roda antes
de qualquer ambiente virtual existir.

Protocolo do Git: cada linha da entrada padrão é
    <ref local> <sha local> <ref remota> <sha remoto>
com sha "000..." para "não existe" (criação ou remoção).
"""

from __future__ import annotations

import os
import subprocess  # nosec B404
import sys
from collections.abc import Callable, Iterable

PROTECTED_REF = "refs/heads/main"
ALLOW_FORCE_ENV = "BOTSOLANA_ALLOW_FORCE_PUSH"
ZERO = "0" * 40

IsAncestor = Callable[[str, str], bool | None]


def check(lines: Iterable[str], is_ancestor: IsAncestor, allow_force: bool) -> list[str]:
    """Devolve os motivos de recusa (lista vazia = push liberado).

    `is_ancestor(a, b)` responde se `a` é ancestral de `b`, ou `None` se `a` não
    existe localmente (o remoto tem commits que ainda não foram baixados).
    """
    errors: list[str] = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        _local_ref, local_sha, remote_ref, remote_sha = parts

        if remote_ref == PROTECTED_REF:
            errors.append(
                "push para a main bloqueado: a main só recebe código por PR (CLAUDE.md §2)."
            )
            continue
        if local_sha == ZERO or remote_sha == ZERO:
            continue  # remoção ou criação de outra branch: sem histórico a reescrever

        ancestor = is_ancestor(remote_sha, local_sha)
        if ancestor is True or allow_force:
            continue
        name = remote_ref.removeprefix("refs/heads/")
        if ancestor is None:
            errors.append(
                f"{name}: o remoto tem commits que não existem aqui. Rode `git fetch` e "
                "integre antes do push (um force push apagaria esses commits)."
            )
        else:
            errors.append(
                f"{name}: force push bloqueado (reescreve o histórico do remoto). Se for "
                f"mesmo intencional, fora da main: {ALLOW_FORCE_ENV}=1 git push ..."
            )
    return errors


def _git_is_ancestor(ancestor: str, descendant: str) -> bool | None:
    exists = subprocess.run(  # nosec B603 B607
        ["git", "cat-file", "-e", f"{ancestor}^{{commit}}"],
        capture_output=True,
        check=False,
    )
    if exists.returncode != 0:
        return None
    result = subprocess.run(  # nosec B603 B607
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def main() -> int:
    errors = check(
        sys.stdin.read().splitlines(),
        _git_is_ancestor,
        allow_force=os.environ.get(ALLOW_FORCE_ENV) == "1",
    )
    for error in errors:
        print(f"[pre-push] {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

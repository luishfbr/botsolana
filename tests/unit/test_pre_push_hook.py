import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

HOOK = Path(__file__).resolve().parents[2] / "scripts" / "git_hooks" / "pre_push.py"
Z = "0" * 40
A, B = "a" * 40, "b" * 40


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pre_push", HOOK)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = _load()


def _check(line: str, ancestor: bool | None = True, allow_force: bool = False) -> list[str]:
    errors: list[str] = hook.check([line], lambda _a, _b: ancestor, allow_force)
    return errors


@pytest.mark.parametrize(
    "line",
    [
        f"refs/heads/main {B} refs/heads/main {A}",  # push normal
        f"refs/heads/fase-0 {B} refs/heads/main {A}",  # outra branch local para a main
        f"refs/heads/main {B} refs/heads/main {Z}",  # criação
        f"(delete) {Z} refs/heads/main {A}",  # remoção
    ],
)
def test_any_push_to_main_is_blocked(line: str) -> None:
    errors = _check(line)
    assert len(errors) == 1
    assert "main" in errors[0]


def test_main_cannot_be_unlocked_by_env() -> None:
    assert _check(f"refs/heads/main {B} refs/heads/main {A}", allow_force=True)


def test_fast_forward_on_phase_branch_is_allowed() -> None:
    assert _check(f"refs/heads/fase-1 {B} refs/heads/fase-1 {A}", ancestor=True) == []


@pytest.mark.parametrize(
    "line",
    [
        f"refs/heads/fase-1 {B} refs/heads/fase-1 {Z}",  # branch nova
        f"(delete) {Z} refs/heads/fase-1 {A}",  # apagar branch de fase após o merge
        f"refs/tags/v0.1.0 {B} refs/tags/v0.1.0 {Z}",  # tag de entrega
    ],
)
def test_create_and_delete_other_refs_are_allowed(line: str) -> None:
    assert _check(line, ancestor=None) == []


def test_force_push_is_blocked_unless_explicitly_allowed() -> None:
    line = f"refs/heads/fase-1 {B} refs/heads/fase-1 {A}"
    errors = _check(line, ancestor=False)
    assert len(errors) == 1
    assert "force push" in errors[0]
    assert _check(line, ancestor=False, allow_force=True) == []


def test_unknown_remote_commits_require_fetch() -> None:
    errors = _check(f"refs/heads/fase-1 {B} refs/heads/fase-1 {A}", ancestor=None)
    assert "git fetch" in errors[0]


def test_ignores_malformed_lines() -> None:
    assert hook.check(["", "lixo"], lambda _a, _b: True, False) == []

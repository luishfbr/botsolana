"""Critérios eliminatórios do screener (RF2.1 a RF2.6, RF2.8 e RF2.9; ADR 0010, 0013 e 0020).

Funções puras.

- Cada critério devolve `pass`, `fail` ou `unknown`, com o valor medido e o limite.
- O token só é aprovado com **todos** os critérios em `pass`: dado faltando nunca aprova.
- A versão grava a versão das regras e um hash dos limites usados, para comparar
  falsos positivos e negativos entre calibrações (RF2.7; ADR 0003).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from botsolana.core.config import ScreenerConfig

# Mude quando a lógica de algum critério mudar (os limites já entram no hash).
RULES_VERSION = "3"  # 2: liquidez = SOL no pool (ADR 0016); 3: idade do snapshot (ADR 0020)
_CONFIG_HASH_CHARS = 8
# Parâmetros operacionais: não mudam o resultado das regras.
_NOT_IN_VERSION = frozenset({"tick_seconds"})


class Outcome(StrEnum):
    # Resultado de critério, não senha.
    PASS = "pass"  # noqa: S105  # nosec B105
    FAIL = "fail"
    UNKNOWN = "unknown"


class Criterion(StrEnum):
    MINT_AUTHORITY = "mint_authority_revoked"  # RF2.1
    FREEZE_AUTHORITY = "freeze_authority_revoked"  # RF2.2
    LIQUIDITY = "min_liquidity_sol"  # RF2.3
    TOP10 = "max_top10_pct"  # RF2.4
    CREATOR = "max_creator_pct"  # RF2.5
    INSIDER_PCT = "max_insider_pct"  # RF2.6
    INSIDER_NETWORKS = "max_insider_networks"  # RF2.6
    EXTENSIONS = "allowed_token_extensions"  # RF2.8
    SNAPSHOT_AGE = "max_snapshot_age_seconds"  # RF2.9


@dataclass(frozen=True, slots=True)
class ScreenerInput:
    """Dados de um token num instante. `None` = dado indisponível."""

    mint_authority_revoked: bool | None
    freeze_authority_revoked: bool | None
    pool_sol: Decimal | None  # SOL de fato no pool, não a liquidez do provedor (ADR 0016)
    top10_pct_adjusted: Decimal | None
    creator_pct: Decimal | None
    insider_pct: Decimal | None
    insider_networks: int | None
    # Extensões Token-2022 ativas; () = nenhuma.
    token_extensions: tuple[str, ...] | None
    # Do snapshot até a decisão (ADR 0020).
    snapshot_age_seconds: int | None


@dataclass(frozen=True, slots=True)
class CriterionResult:
    criterion: Criterion
    outcome: Outcome
    value: str | None
    limit: str | None

    def as_json(self) -> dict[str, Any]:
        return {"outcome": self.outcome.value, "value": self.value, "limit": self.limit}


@dataclass(frozen=True, slots=True)
class Evaluation:
    results: tuple[CriterionResult, ...]

    @property
    def approved(self) -> bool:
        return all(r.outcome is Outcome.PASS for r in self.results)

    @property
    def blocking(self) -> tuple[CriterionResult, ...]:
        """Critérios que impediram a aprovação (`fail` ou `unknown`)."""
        return tuple(r for r in self.results if r.outcome is not Outcome.PASS)

    def as_json(self) -> dict[str, Any]:
        """Formato gravado em `screener_results.criteria`."""
        return {r.criterion.value: r.as_json() for r in self.results}


def _revoked(criterion: Criterion, revoked: bool | None) -> CriterionResult:
    if revoked is None:
        return CriterionResult(criterion, Outcome.UNKNOWN, None, "revogada")
    outcome = Outcome.PASS if revoked else Outcome.FAIL
    return CriterionResult(criterion, outcome, "revogada" if revoked else "ativa", "revogada")


def _compare(
    criterion: Criterion,
    value: Decimal | int | None,
    limit: Decimal | int,
    passes: Callable[[Decimal | int, Decimal | int], bool],
) -> CriterionResult:
    if value is None:
        return CriterionResult(criterion, Outcome.UNKNOWN, None, str(limit))
    outcome = Outcome.PASS if passes(value, limit) else Outcome.FAIL
    return CriterionResult(criterion, outcome, str(value), str(limit))


def _extensions(active: tuple[str, ...] | None, allowed: tuple[str, ...]) -> CriterionResult:
    """Lista de permitidas: uma extensão desconhecida também reprova (ADR 0013)."""
    limit = ",".join(allowed) or "nenhuma"
    if active is None:
        return CriterionResult(Criterion.EXTENSIONS, Outcome.UNKNOWN, None, limit)
    blocked = sorted(set(active) - set(allowed))
    if blocked:
        return CriterionResult(Criterion.EXTENSIONS, Outcome.FAIL, ",".join(blocked), limit)
    return CriterionResult(Criterion.EXTENSIONS, Outcome.PASS, ",".join(active) or "nenhuma", limit)


def _at_least(value: Decimal | int, limit: Decimal | int) -> bool:
    return value >= limit


def _at_most(value: Decimal | int, limit: Decimal | int) -> bool:
    return value <= limit


def evaluate(data: ScreenerInput, config: ScreenerConfig) -> Evaluation:
    return Evaluation(
        (
            _revoked(Criterion.MINT_AUTHORITY, data.mint_authority_revoked),
            _revoked(Criterion.FREEZE_AUTHORITY, data.freeze_authority_revoked),
            _compare(Criterion.LIQUIDITY, data.pool_sol, config.min_liquidity_sol, _at_least),
            _compare(Criterion.TOP10, data.top10_pct_adjusted, config.max_top10_pct, _at_most),
            _compare(Criterion.CREATOR, data.creator_pct, config.max_creator_pct, _at_most),
            _compare(Criterion.INSIDER_PCT, data.insider_pct, config.max_insider_pct, _at_most),
            _compare(
                Criterion.INSIDER_NETWORKS,
                data.insider_networks,
                config.max_insider_networks,
                _at_most,
            ),
            _extensions(data.token_extensions, config.allowed_token_extensions),
            _compare(
                Criterion.SNAPSHOT_AGE,
                data.snapshot_age_seconds,
                config.max_snapshot_age_seconds,
                _at_most,
            ),
        )
    )


def screener_version(config: ScreenerConfig) -> str:
    """Versão das regras + hash dos limites (ex.: `1+3f2a9c1b`)."""
    limits = json.dumps(
        config.model_dump(mode="json", exclude=set(_NOT_IN_VERSION)), sort_keys=True
    )
    digest = hashlib.sha256(limits.encode()).hexdigest()[:_CONFIG_HASH_CHARS]
    return f"{RULES_VERSION}+{digest}"

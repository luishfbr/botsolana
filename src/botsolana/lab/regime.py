"""Resultado por faixa do termômetro de mercado e dos links sociais (A3 e A9 do estudo).

Segue o protocolo do diário (docs/analises/estudo-laboratorio.md, seção 4):

- conta tokens, não trades: cada token entra uma vez por estratégia;
- IC 95% por bootstrap, com semente fixa para o resultado ser reproduzível;
- faixas numéricas são os tercis da própria amostra. É descritivo: uma regra tirada
  daqui só vale depois de se repetir com dados novos (rodada 7).
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

HUNDRED = Decimal(100)
ZERO = Decimal(0)
BOOTSTRAP_ROUNDS = 2000
BOOTSTRAP_SEED = 0
MIN_GROUP = 3  # grupo menor que isso não é mostrado
# Campos gravados em cada entrada (ADR 0027 e ADR 0029).
NUMERIC_FIELDS = (
    "mercado_criacoes_min",
    "mercado_migracoes_min",
    "mercado_volume_sol_min",
    "mercado_pct_chegam_mcap",
    "mercado_ref_media_pct",
    "mercado_ref_acerto_pct",
    # Narrativa e DexScreener (ADR 0029).
    "narrativa_mesmo_nome",
    "narrativa_parecidos",
    "dex_boosts",
)
CATEGORY_FIELDS = (
    "tem_twitter",
    "twitter_reutilizado",
    "twitter_tipo",
    "tem_site",
    "tem_telegram",
    "narrativa_primeiro",
    "dex_perfil_pago",
)


@dataclass(frozen=True, slots=True)
class TokenResult:
    mint: str
    pnl_pct: Decimal  # média dos trades do token na estratégia
    metrics: dict[str, str]  # da primeira entrada no token


@dataclass(frozen=True, slots=True)
class Summary:
    tokens: int
    mean: Decimal
    low: Decimal
    high: Decimal
    chance_positive: Decimal  # % das reamostragens com média > 0


def load_tokens(path: Path) -> dict[str, list[TokenResult]]:
    """Trades fechados, agrupados por estratégia e por token."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT strategy, mint, cost_sol, proceeds_sol, entry_metrics FROM positions"
            " WHERE closed_at IS NOT NULL ORDER BY id"
        ).fetchall()
    finally:
        db.close()
    trades: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    metrics: dict[tuple[str, str], dict[str, str]] = {}
    for strategy, mint, cost, proceeds, raw in rows:
        key = (strategy, mint)
        trades[key].append((Decimal(proceeds) / Decimal(cost) - 1) * HUNDRED)
        metrics.setdefault(key, json.loads(raw) if raw else {})
    per: dict[str, list[TokenResult]] = defaultdict(list)
    for (strategy, mint), values in trades.items():
        mean = sum(values, ZERO) / len(values)
        per[strategy].append(TokenResult(mint, mean, metrics[(strategy, mint)]))
    return per


def summarize(values: list[Decimal]) -> Summary:
    # Reamostragem estatística, não criptografia: precisa ser reproduzível pela semente.
    rng = random.Random(BOOTSTRAP_SEED)  # noqa: S311  # nosec B311
    n = len(values)
    mean = sum(values, ZERO) / n
    means = sorted(sum(rng.choices(values, k=n), ZERO) / n for _ in range(BOOTSTRAP_ROUNDS))
    positive = Decimal(sum(1 for m in means if m > 0)) * HUNDRED / BOOTSTRAP_ROUNDS
    return Summary(
        tokens=n,
        mean=mean,
        low=means[int(BOOTSTRAP_ROUNDS * 0.025)],
        high=means[int(BOOTSTRAP_ROUNDS * 0.975) - 1],
        chance_positive=positive,
    )


def _number(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def tercile_groups(tokens: list[TokenResult], field: str) -> list[tuple[str, list[Decimal]]]:
    """Três faixas do campo (baixo, meio, alto), pelos tercis da amostra."""
    valued = sorted(
        ((v, t.pnl_pct) for t in tokens if (v := _number(t.metrics.get(field))) is not None),
        key=lambda item: item[0],
    )
    if len(valued) < MIN_GROUP * 3:
        return []
    third = len(valued) // 3
    cuts = [(0, third), (third, 2 * third), (2 * third, len(valued))]
    groups = []
    for label, (start, end) in zip(("baixo", "meio", "alto"), cuts, strict=True):
        part = valued[start:end]
        groups.append((f"{label} {part[0][0]:.2f} a {part[-1][0]:.2f}", [p for _, p in part]))
    return groups


def category_groups(tokens: list[TokenResult], field: str) -> list[tuple[str, list[Decimal]]]:
    groups: dict[str, list[Decimal]] = defaultdict(list)
    for token in tokens:
        groups[token.metrics.get(field, "sem dado")].append(token.pnl_pct)
    return sorted(groups.items())


def _line(label: str, values: list[Decimal]) -> str:
    s = summarize(values)
    return (
        f"    {label:<26}{s.tokens:>7}{s.mean:>+9.1f}%"
        f"   [{s.low:+.1f}; {s.high:+.1f}]{s.chance_positive:>8.0f}%"
    )


def regime_report(path: Path, strategy: str | None = None) -> str:
    if not path.exists():
        return f"Nenhum dado ainda em {path}."
    per = load_tokens(path)
    lines = ["Por token. IC 95% por bootstrap. Faixas = tercis da própria amostra."]
    for name, tokens in sorted(per.items()):
        if strategy is not None and name != strategy:
            continue
        lines += ["", f"{name}", f"    {'faixa':<26}{'tokens':>7}{'média':>10}   IC 95%  P(>0)"]
        lines.append(_line("todos", [t.pnl_pct for t in tokens]))
        for field in NUMERIC_FIELDS:
            groups = tercile_groups(tokens, field)
            if groups:
                lines.append(f"  {field}")
                lines += [_line(label, values) for label, values in groups]
        for field in CATEGORY_FIELDS:
            groups = [g for g in category_groups(tokens, field) if len(g[1]) >= MIN_GROUP]
            if len(groups) > 1:
                lines.append(f"  {field}")
                lines += [_line(label, values) for label, values in groups]
    return "\n".join(lines)

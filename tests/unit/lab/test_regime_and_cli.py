import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from botsolana.lab.__main__ import main
from botsolana.lab.regime import load_tokens, regime_report, summarize, tercile_groups
from botsolana.lab.store import SCHEMA

D = Decimal


def _db(path: Path, trades: list[tuple[str, str, str, dict[str, str]]]) -> Path:
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for n, (strategy, mint, proceeds, metrics) in enumerate(trades):
        db.execute(
            "INSERT INTO positions (id, strategy, mint, symbol, opened_at, closed_at,"
            " exit_reason, tokens_bought, tokens_remaining, cost_sol, proceeds_sol,"
            " entry_price, exit_rules, entry_metrics)"
            " VALUES (?, ?, ?, 'T', '2026-10-31T12:00:00+00:00',"
            " '2026-10-31T12:01:00+00:00', 'alvo', 1, 0, '1', ?, '1', '{}', ?)",
            (n + 1, strategy, mint, proceeds, json.dumps(metrics)),
        )
    db.commit()
    db.close()
    return path


def test_results_are_grouped_by_strategy_and_token(tmp_path: Path) -> None:
    path = _db(
        tmp_path / "lab.sqlite",
        [("s", "m1", "1.2", {}), ("s", "m2", "1.1", {}), ("t", "m1", "0.5", {})],
    )
    per = load_tokens(path)
    assert sorted((t.mint, t.pnl_pct) for t in per["s"]) == [("m1", D(20)), ("m2", D(10))]
    assert [t.pnl_pct for t in per["t"]] == [D(-50)]


def test_summary_is_reproducible_and_brackets_the_mean() -> None:
    values = [D(v) for v in (-30, -10, 5, 20, 40, -5, 15)]
    first, second = summarize(values), summarize(values)
    assert first == second
    assert first.low <= first.mean <= first.high
    assert first.tokens == 7


def test_terciles_split_by_the_metric(tmp_path: Path) -> None:
    trades = [
        ("s", f"m{i}", str(D("0.5") + D(i) / 10), {"mercado_criacoes_min": str(i)})
        for i in range(9)
    ]
    tokens = load_tokens(_db(tmp_path / "lab.sqlite", trades))["s"]
    groups = tercile_groups(tokens, "mercado_criacoes_min")
    assert [label.split()[0] for label, _ in groups] == ["baixo", "meio", "alto"]
    assert [len(values) for _, values in groups] == [3, 3, 3]
    assert max(groups[0][1]) < min(groups[2][1])  # quanto mais criações, melhor (no exemplo)
    assert "mercado_criacoes_min" in regime_report(tmp_path / "lab.sqlite")


@pytest.mark.parametrize(("argv", "code"), [(["--help"], 0), (["-h"], 0), (["xpto"], 2)])
def test_unknown_arguments_print_usage_and_never_start_the_bot(
    argv: list[str], code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["lab", *argv]) == code
    assert "Uso:" in capsys.readouterr().out

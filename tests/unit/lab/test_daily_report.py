"""Relatório por dia e de portfólio (ADR 0030)."""

import sqlite3
from decimal import Decimal
from pathlib import Path

from botsolana.lab.report import daily_report
from botsolana.lab.store import SCHEMA


def _db(path: Path, trades: list[tuple[str, str, str, str]]) -> Path:
    """(estratégia, mint, aberto em UTC, SOL recebido), custo sempre 1 SOL."""
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for n, (strategy, mint, opened, proceeds) in enumerate(trades):
        db.execute(
            "INSERT INTO positions (id, strategy, mint, symbol, opened_at, closed_at,"
            " exit_reason, tokens_bought, tokens_remaining, cost_sol, proceeds_sol,"
            " entry_price, exit_rules, entry_metrics)"
            " VALUES (?, ?, ?, 'T', ?, ?, 'alvo', 1, 0, '1', ?, '1', '{}', '{}')",
            (n + 1, strategy, mint, opened, opened, proceeds),
        )
    db.commit()
    db.close()
    return path


def test_days_use_brasilia_time_and_the_portfolio_averages_the_wallets(tmp_path: Path) -> None:
    path = _db(
        tmp_path / "a.sqlite",
        [
            # 01/11 02:00 UTC ainda é 31/10 em Brasília.
            ("soon", "m1", "2026-11-01T02:00:00+00:00", "1.5"),
            ("soon", "m2", "2026-11-01T12:00:00+00:00", "0.5"),
            ("pool", "m3", "2026-11-01T12:00:00+00:00", "1.25"),
        ],
    )
    report = daily_report([path], Decimal(5))
    lines = report.splitlines()
    soon_31 = next(line for line in lines if line.startswith("soon") and "31/10" in line)
    assert "+50.0%" in soon_31  # média por token
    assert "+10.0%" in soon_31  # banca: +0,5 SOL sobre 5
    portfolio = next(line for line in lines if line.startswith("PORTFÓLIO"))
    # 31/10: (+10% + 0%) / 2 = +5%; 01/11: (-10% + 5%) / 2 = -2,5%.
    assert "+5.0%" in portfolio
    assert "-2.5%" in portfolio


def test_several_files_are_merged(tmp_path: Path) -> None:
    first = _db(tmp_path / "a.sqlite", [("soon", "m1", "2026-10-31T15:00:00+00:00", "1.1")])
    second = _db(tmp_path / "b.sqlite", [("soon", "m2", "2026-11-01T15:00:00+00:00", "0.9")])
    report = daily_report([first, second], Decimal(5))
    assert "31/10" in report
    assert "01/11" in report


def test_missing_file_is_reported(tmp_path: Path) -> None:
    assert "Nenhum dado" in daily_report([tmp_path / "nada.sqlite"], Decimal(5))


def test_round_7_config_is_valid() -> None:
    from botsolana.lab.config import load_lab_config

    from .helpers import ROOT

    config = load_lab_config(ROOT / "config" / "lab.rodada7.yaml")
    strategies = config.strategies
    control = strategies["padre_soon_fast_exit"]
    smart = strategies["soon_vencedoras"]
    # A vencedoras é o controle + o filtro: a mesma entrada e a mesma saída (pareado).
    assert smart.entry.model_copy(update={"min_smart_wallets": None}) == control.entry
    assert smart.exit == control.exit
    assert smart.entry.min_smart_wallets == 2
    assert strategies["estabelecidos"].exit.take_profit_net_pct == Decimal(5)
    assert config.tracking.deep_pool_min_sol == Decimal(100)

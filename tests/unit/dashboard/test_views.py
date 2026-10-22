import csv
import io
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from botsolana.core.enums import FillSide, TradeMode
from botsolana.dashboard import views
from botsolana.dashboard.pnl import trade_result
from botsolana.dashboard.queries import BankrollPoint, GapOverview, UsageDay
from botsolana.dashboard.status import Gap, Heartbeat
from tests.unit.dashboard.fakes import FakeReader, app_config
from tests.unit.dashboard.test_pnl import fill, trade

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)


async def test_operations_marks_missing_expected_service() -> None:
    view = await views.operations(FakeReader(), app_config(), NOW)
    assert [(s.name, s.state.value) for s in view.services] == [
        ("collector", "missing"),
        ("screener", "missing"),
        ("paper", "missing"),
    ]
    assert view.gate.blocker is not None
    assert view.window is not None  # janela de 21/10 a 27/10 do config.yaml


async def test_operations_counts_helius_cycle_and_today() -> None:
    reader = FakeReader(
        beats=[Heartbeat("collector", NOW, NOW - timedelta(hours=1), "0.0.1")],
        gap_overview=GapOverview(
            (), (Gap("detector", NOW - timedelta(hours=2), NOW - timedelta(hours=1), "x"),), None
        ),
        usage=[
            UsageDay(date(2026, 9, 30), 999, 9),
            UsageDay(date(2026, 10, 19), 777, 7),  # ciclo anterior: renova no dia 20
            UsageDay(date(2026, 10, 20), 20, 2),
            UsageDay(date(2026, 10, 23), 100, 10),
            UsageDay(date(2026, 10, 24), 50, 5),
        ],
    )
    view = await views.operations(reader, app_config(), NOW)
    assert view.services[0].state.value == "running"
    assert view.helius.cycle_start == date(2026, 10, 20)
    assert view.helius.month_credits == 170
    assert view.helius.today is not None
    assert view.helius.today.credits == 50


async def test_pnl_gate_and_drawdown() -> None:
    reader = FakeReader(
        trade_rows=[trade(fills=(fill(FillSide.BUY, "1", "0.01", "10.00"),))],
        bankroll_points=[
            BankrollPoint(NOW, "initial", Decimal("0.2"), Decimal("200")),
            BankrollPoint(NOW, "buy", Decimal("0.19"), Decimal("130")),
        ],
    )
    view = await views.pnl(reader, app_config(), TradeMode.PAPER)
    assert view.performance.trades == 1
    assert view.drawdown is not None
    assert view.drawdown.pct == 35
    assert not view.gate.trades_ok
    assert not view.gate.expectancy_ok
    assert not view.gate.drawdown_ok
    assert view.bankroll_chart["series"][0]["data"] == ["200", "130"]


async def test_wallet_without_address_does_not_query() -> None:
    view = await views.wallet(FakeReader(), app_config(address=None))
    assert view.address is None
    assert view.rows == []


def test_csv_has_all_trades_and_blocks_formula_injection() -> None:
    malicious = replace(
        trade(fills=(fill(FillSide.BUY, "1", "0.01", "10.00"),)), entry_reason="=HYPERLINK(1)"
    )
    rows = list(csv.reader(io.StringIO(views.trades_csv([trade_result(malicious)]))))
    assert rows[0] == list(views.CSV_COLUMNS)
    assert rows[1][views.CSV_COLUMNS.index("resultado_brl")] == "-10.00"
    assert rows[1][views.CSV_COLUMNS.index("motivo_entrada")] == "'=HYPERLINK(1)"

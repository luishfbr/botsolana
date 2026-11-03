import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from botsolana.lab.paths import PricePath, parse_path
from botsolana.lab.store import SCHEMA, LabStore
from botsolana.lab.whatif import exit_multiple, pnl_pct, whatif_report

from .helpers import LAB_CONFIG
from .test_engine import MINT, _engine, _open_position, _pump

T0 = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
D = Decimal


def _path() -> PricePath:
    return PricePath(1, MINT, D(1), T0, timedelta(minutes=10))


def test_path_keeps_moves_of_two_percent_and_every_extreme() -> None:
    path = _path()
    for seconds, price in [(0, "1"), (1, "1.01"), (2, "1.005"), (3, "1.03"), (4, "1.02")]:
        path.update(T0 + timedelta(seconds=seconds), D(price))
    # 1,01 é pico novo; 1,005 não andou 2%; 1,03 é pico; 1,02 não andou 2%.
    assert [m for _, m in path.points] == [D(1), D("1.01"), D("1.03")]
    assert path.max_multiple == D("1.03")
    assert path.min_multiple == D(1)


def test_path_ignores_prices_after_the_horizon() -> None:
    path = _path()
    path.update(T0, D(1))
    path.update(T0 + timedelta(minutes=11), D(5))
    assert path.max_multiple == D(1)
    assert path.done(T0 + timedelta(minutes=10))


def test_path_round_trips_through_json() -> None:
    path = _path()
    path.update(T0, D(1))
    path.update(T0 + timedelta(seconds=2), D("1.5"))
    assert parse_path(path.to_json()) == [(0, D("1.0000")), (2000, D("1.5000"))]


PATH = [(0, D(1)), (5_000, D("1.10")), (9_000, D("0.80")), (9_500, D("0.60")), (60_000, D(2))]


def _exit(stop: str, target: str, minutes: int, delay: int = 1000) -> Decimal:
    return exit_multiple(
        PATH, stop_pct=D(stop), target=D(target), max_ms=minutes * 60_000, delay_ms=delay
    )


def test_stop_executes_after_the_delay_at_the_price_then() -> None:
    # Cruza -15% aos 9 s; 1 s depois o preço vigente é 0,60 (o despejo continuou).
    assert _exit("15", "3", 5) == D("0.60")
    assert _exit("15", "3", 5, delay=0) == D("0.80")


def test_target_and_time_exits() -> None:
    assert _exit("50", "1.05", 5) == D("1.10")
    # Vence em 60 s; a venda sai 1 s depois, com o preço vigente (2x, que veio aos 60 s).
    assert _exit("50", "3", 1) == D(2)
    assert _exit("50", "3", 1, delay=0) == D(2)


def test_pnl_of_a_flat_trade_is_the_round_trip_cost() -> None:
    flat = pnl_pct(D(1), LAB_CONFIG)
    assert D(-4) < flat < D(-3)  # 1,25% da curva + 1% + 1% de penalidade + taxas fixas


def test_engine_records_the_path_after_the_horizon(tmp_path: Path) -> None:
    engine, clock, fake = _open_position(tmp_path)
    _pump(engine, clock, fake, 5)
    clock.at += timedelta(minutes=11)
    engine.tick()  # sai por tempo e fecha o caminho
    clock.at += timedelta(seconds=2)
    engine.tick()
    db = sqlite3.connect(tmp_path / "lab.sqlite")
    raw, top = db.execute("SELECT path_json, max_multiple FROM positions").fetchone()
    assert raw is not None
    assert D(top) > 1
    assert len(parse_path(raw)) >= 2


def test_old_database_gets_the_new_columns(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "lab.sqlite")
    db.executescript(SCHEMA)  # o esquema da primeira versão, sem as colunas novas
    db.close()
    LabStore(tmp_path / "lab.sqlite").close()
    columns = {r[1] for r in sqlite3.connect(tmp_path / "lab.sqlite").execute(
        "PRAGMA table_info(positions)"
    )}  # fmt: skip
    assert {"path_json", "max_multiple", "min_multiple"} <= columns


def test_whatif_report_without_paths_explains_why(tmp_path: Path) -> None:
    _engine(tmp_path)
    text = whatif_report(tmp_path / "lab.sqlite", LAB_CONFIG, None)
    assert "Nenhum trade fechado com caminho" in text


def test_whatif_on_a_database_from_before_paths(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "lab.sqlite")
    db.executescript(SCHEMA)
    db.close()
    text = whatif_report(tmp_path / "lab.sqlite", LAB_CONFIG, None)
    assert "Nenhum trade fechado com caminho" in text


def test_net_target_multiple_yields_the_net_result() -> None:
    from botsolana.lab.whatif import net_target_multiple

    multiple = net_target_multiple(D(5), LAB_CONFIG)
    assert abs(pnl_pct(multiple, LAB_CONFIG) - D(5)) < D("0.01")
    assert D("1.08") < multiple < D("1.10")  # ida e volta de ~3,3% na curva
    cheaper = net_target_multiple(D(5), LAB_CONFIG, fee=D("0.003"))
    assert cheaper < multiple  # taxa menor, alvo menor no preço

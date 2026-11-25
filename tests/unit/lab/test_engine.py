from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from botsolana.lab.chain.pumpfun import CurveComplete, Migration, PoolTrade
from botsolana.lab.config import LabConfig, WalletConfig
from botsolana.lab.engine import LabEngine
from botsolana.lab.reload import ConfigWatcher
from botsolana.lab.store import LabStore
from botsolana.lab.wallet import Wallet

from .helpers import LAB_CONFIG, REAL_CONFIG, ROOT, FakeCurve

T0 = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
MINT = "Mint111111111111111111111111111111111111111"
POOL = "Poo1111111111111111111111111111111111111111"


class Clock:
    def __init__(self) -> None:
        self.at = T0

    def now(self) -> datetime:
        return self.at


def _only(name: str) -> LabConfig:
    return LAB_CONFIG.model_copy(
        update={"strategies": {name: LAB_CONFIG.strategies[name]}}, deep=True
    )


def _engine(tmp_path: Path, config: LabConfig | None = None) -> tuple[LabEngine, Clock]:
    clock = Clock()
    engine = LabEngine(
        config or _only("padre_soon"),
        LabStore(tmp_path / "lab.sqlite"),
        now=clock.now,
        notify=lambda _m: None,
    )
    engine.sol_usd = Decimal(200)
    return engine, clock


def _pump(engine: LabEngine, clock: Clock, fake: FakeCurve, buyers: int) -> None:
    """Compradores distintos, 1 por segundo, cada um com 1 SOL."""
    for i in range(buyers):
        clock.at += timedelta(seconds=1)
        engine.on_event(fake.buy(f"b{fake.mint[:4]}{i}", Decimal(1), clock.at), clock.at)


def _open_position(tmp_path: Path) -> tuple[LabEngine, Clock, FakeCurve]:
    engine, clock = _engine(tmp_path)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    _pump(engine, clock, fake, 30)  # passa no filtro e decide comprar
    _pump(engine, clock, fake, 1)  # próximo evento depois do atraso: executa
    return engine, clock, fake


def test_signal_executes_on_the_next_event_after_the_delay(tmp_path: Path) -> None:
    engine, _, _ = _open_position(tmp_path)
    wallet = engine.wallets["padre_soon"]
    position = wallet.open[MINT]
    assert position.cost_sol > Decimal("0.25")  # tamanho + custos
    assert wallet.cash == Decimal(5) - position.cost_sol
    assert engine.stats.entries == 1


def test_only_one_entry_per_token(tmp_path: Path) -> None:
    engine, clock, fake = _open_position(tmp_path)
    _pump(engine, clock, fake, 5)
    assert engine.stats.entries == 1


def test_partial_then_breakeven_closes_the_trade(tmp_path: Path) -> None:
    engine, clock, fake = _open_position(tmp_path)
    wallet = engine.wallets["padre_soon"]
    position = wallet.open[MINT]
    # Compras grandes levam o preço a > 1,5x: parcial de 50%.
    while not position.partial_done:
        clock.at += timedelta(seconds=1)
        engine.on_event(fake.buy("whale", Decimal(5), clock.at), clock.at)
    assert position.tokens_remaining < position.tokens_bought
    # Todos vendem: o preço cai abaixo da entrada e o resto sai no stop na entrada.
    for user, balance in list(engine.ledger.tokens[MINT].balances.items()):
        if balance > 0:
            clock.at += timedelta(milliseconds=100)
            engine.on_event(fake.sell(user, balance, clock.at), clock.at)
    clock.at += timedelta(seconds=2)
    engine.tick()
    assert MINT not in wallet.open
    assert wallet.closed == 1


def test_time_exit_runs_on_tick_without_events(tmp_path: Path) -> None:
    engine, clock, _ = _open_position(tmp_path)
    clock.at += timedelta(minutes=16)
    engine.tick()  # cria a ordem de venda (sem trades há 16 min)
    clock.at += timedelta(seconds=2)
    engine.tick()  # executa depois do atraso
    wallet = engine.wallets["padre_soon"]
    assert wallet.closed == 1
    assert not wallet.open


def test_wallet_respects_max_open_positions(tmp_path: Path) -> None:
    config = _only("padre_soon").model_copy(
        update={
            "wallet": WalletConfig(
                initial_sol=Decimal(5),
                trade_size_sol=Decimal("0.25"),
                max_open_positions=2,
                stop_below_sol=Decimal("2.5"),
            )
        }
    )
    engine, clock = _engine(tmp_path, config)
    for n in range(3):
        mint = f"Mint{n}" + "1" * 39
        fake = FakeCurve(mint, clock.at)
        engine.on_event(fake.create(), clock.at)
        _pump(engine, clock, fake, 31)
    assert len(engine.wallets["padre_soon"].open) == 2


def test_migration_switches_pricing_to_the_pool(tmp_path: Path) -> None:
    engine, clock, _ = _open_position(tmp_path)
    clock.at += timedelta(seconds=1)
    engine.on_event(CurveComplete(mint=MINT, timestamp=0), clock.at)
    engine.on_event(Migration(mint=MINT, pool=POOL, timestamp=0), clock.at)
    subscribe, _ = engine.tick()
    assert subscribe == {POOL}
    position = engine.wallets["padre_soon"].open[MINT]
    assert position.pool == POOL
    # Preço no pool 3x acima: dispara a parcial com o preço do pool.
    price_entry = position.entry_price
    base = 100_000_000_000_000
    quote = int(price_entry * 3 * base * 1000)  # SOL/token * tokens brutos * 1e9 / 1e6
    pool_trade = PoolTrade(
        pool=POOL, user="x", is_buy=True, timestamp=0,
        base_reserves=base, quote_reserves=quote, fee_bps=125,
    )  # fmt: skip
    clock.at += timedelta(seconds=1)
    engine.on_event(pool_trade, clock.at)
    clock.at += timedelta(seconds=2)
    engine.on_event(pool_trade, clock.at)
    assert position.partial_done


def test_restart_restores_wallets_and_open_positions(tmp_path: Path) -> None:
    engine, _, _ = _open_position(tmp_path)
    cash = engine.wallets["padre_soon"].cash
    restored = LabStore(tmp_path / "lab.sqlite").load_wallets(LAB_CONFIG.wallet)
    wallet = restored["padre_soon"]
    assert wallet.cash == cash
    assert MINT in wallet.open
    assert MINT in wallet.traded
    # E o motor volta a acompanhar o token da posição restaurada.
    engine2, _ = _engine(tmp_path)
    assert MINT in engine2.ledger.watched


def test_wallet_stop_blocks_new_entries() -> None:
    wallet = Wallet.fresh("x", LAB_CONFIG.wallet)
    wallet.cash = Decimal("2.4")
    assert wallet.check_stop(LAB_CONFIG.wallet.stop_below_sol)
    assert "carteira parada (stop)" in wallet.blockers("m", Decimal("0.3"), LAB_CONFIG.wallet)


def test_invalid_reload_keeps_the_previous_config(tmp_path: Path) -> None:
    path = tmp_path / "lab.yaml"
    path.write_text((ROOT / "config" / "lab.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    watcher = ConfigWatcher(path)
    assert watcher.poll() == (None, None)

    path.write_text("schema_version: 1\nstrategies: 3\n", encoding="utf-8")
    import os

    os.utime(path, (1, 1))
    config, error = watcher.poll()
    assert config is None
    assert error is not None

    original = (ROOT / "config" / "lab.yaml").read_text(encoding="utf-8")
    path.write_text(original.replace('"0.25"', '"0.1"'), encoding="utf-8")
    os.utime(path, (2, 2))
    config, error = watcher.poll()
    assert error is None
    assert config is not None
    assert config.wallet.trade_size_sol == Decimal("0.1")


def test_sell_after_a_dump_to_the_floor_gets_our_own_sol_back(tmp_path: Path) -> None:
    """Todos os outros vendem até o piso: a curva só tem o nosso SOL, que volta menos taxas."""
    engine, clock, fake = _open_position(tmp_path)
    position = engine.wallets["padre_soon"].open[MINT]
    for user, balance in list(engine.ledger.tokens[MINT].balances.items()):
        if balance > 0:
            clock.at += timedelta(milliseconds=10)
            engine.on_event(fake.sell(user, balance, clock.at), clock.at)
    clock.at += timedelta(minutes=16)
    engine.tick()
    clock.at += timedelta(seconds=2)
    engine.tick()
    assert MINT not in engine.wallets["padre_soon"].open
    # Comprou depois de 31 compradores e vendeu no piso: perde muito, mas não tudo.
    assert position.proceeds_sol > Decimal("0.05")


def test_versioned_lab_yaml_is_valid() -> None:
    assert REAL_CONFIG.strategies
    assert all(s.enabled for s in REAL_CONFIG.strategies.values())

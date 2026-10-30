from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from botsolana.lab.chain.pumpfun import CurveComplete, Migration, PoolTrade, events_from_logs
from botsolana.lab.config import EntryFilters, ExitRules, LabConfig, StrategyConfig
from botsolana.lab.engine import LabEngine
from botsolana.lab.ledger import Phase
from botsolana.lab.strategies import entry_blockers

from .helpers import LAB_CONFIG, TEST_STRATEGY, FakeCurve
from .test_engine import MINT, POOL, T0, Clock, _engine, _pump
from .test_pumpfun import FIXTURES

D = Decimal
BASE = 200_000_000 * 10**6  # tokens no pool (unidades brutas), fixo nos testes
H1 = StrategyConfig(
    tab="migrated",
    entry=EntryFilters(
        min_market_cap_sol=D(30),
        min_pool_sol=D(10),
        max_top10_pct=D(30),
        max_dev_pct=D(5),
        max_minutes_since_migration=D(120),
        window_seconds=300,
        min_price_change_pct=D(25),
        min_window_volume_pct_of_mcap=D(10),
    ),
    exit=ExitRules(
        stop_loss_pct=D(40),
        take_profit_multiple=D("1.3"),
        take_profit_sell_fraction=D("0.5"),
        max_holding_minutes=D(30),
        stale_exit_minutes=D(10),
    ),
)


def _config(**strategies: StrategyConfig) -> LabConfig:
    return LAB_CONFIG.model_copy(update={"strategies": strategies})


def _pool_trade(user: str, quote_sol: int, amount_sol: int) -> PoolTrade:
    quote = quote_sol * 10**9
    amount = amount_sol * 10**9
    return PoolTrade(
        pool=POOL, user=user, is_buy=True, timestamp=0, base_reserves=BASE,
        quote_reserves=quote, fee_bps=125,
        base_amount=BASE * amount // quote, quote_amount=amount,
    )  # fmt: skip


def _migrate(tmp_path: Path, config: LabConfig) -> tuple[LabEngine, Clock]:
    """Token visto desde a criação, com uma compra pequena na curva, que migra."""
    engine, clock = _engine(tmp_path, config)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    clock.at += timedelta(seconds=1)
    engine.on_event(fake.buy("u1", D("0.5"), clock.at), clock.at)
    clock.at += timedelta(seconds=60)
    engine.on_event(CurveComplete(mint=MINT, timestamp=0), clock.at)
    engine.on_event(Migration(mint=MINT, pool=POOL, timestamp=0), clock.at)
    return engine, clock


def _rally(engine: LabEngine, clock: Clock, steps: int = 10) -> None:
    """Pool de 80 → 116 SOL (+45%) em 10 trades de 7 SOL, 10 s entre eles."""
    for i in range(steps):
        clock.at += timedelta(seconds=10)
        engine.on_event(_pool_trade(f"p{i}", 80 + 4 * i, 7), clock.at)


def test_pool_trade_fixture_has_the_traded_amounts() -> None:
    events, _ = events_from_logs(FIXTURES["pool_trade"])
    trades = [e for e in events if isinstance(e, PoolTrade)]
    assert all(t.base_amount > 0 and t.quote_amount > 0 for t in trades)


def test_migration_subscribes_the_pool_only_with_a_migrated_strategy(tmp_path: Path) -> None:
    engine, _ = _migrate(tmp_path / "a", _config(h1=H1))
    subscribe, _ = engine.tick()
    assert subscribe == {POOL}
    engine, _ = _migrate(tmp_path / "b", _config(padre_soon=TEST_STRATEGY))
    subscribe, _ = engine.tick()
    assert subscribe == set()


def test_h1_enters_in_the_pool_after_a_rally_with_volume(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _config(h1=H1, padre_soon=TEST_STRATEGY))
    _rally(engine, clock)
    wallets = engine.wallets
    position = wallets["h1"].open[MINT]
    assert position.rules.take_profit_sell_fraction == D("0.5")
    assert not wallets["padre_soon"].open  # a aba soon não compra no pool
    token = engine.ledger.tokens[MINT]
    assert token.phase is Phase.POOL
    assert token.volume_sol > D(60)  # volume do pool somado ao da curva


def test_h1_blockers_without_rally_or_volume(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _config(h1=H1))
    for i in range(10):  # preço parado, volume baixo
        clock.at += timedelta(seconds=10)
        engine.on_event(_pool_trade(f"p{i}", 80, 1), clock.at)
    token = engine.ledger.tokens[MINT]
    blockers = entry_blockers(token, H1.entry, clock.at, D(200), "migrated")
    assert any(b.startswith("variacao_pct") for b in blockers)
    assert any(b.startswith("volume_janela_pct_mcap") for b in blockers)
    assert not engine.wallets["h1"].open


def test_migrated_strategy_never_buys_on_the_curve(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path, _config(h1=H1))
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    _pump(engine, clock, fake, 30)
    token = engine.ledger.tokens[MINT]
    assert entry_blockers(token, H1.entry, clock.at, D(200), "migrated") == ["fora do pool"]
    assert not engine.wallets["h1"].open


def test_migration_restarts_the_price_history(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _config(h1=H1))
    token = engine.ledger.tokens[MINT]
    assert not token.history
    assert token.minutes_since_migration(clock.at + timedelta(minutes=3)) == D(3)


def test_pool_watch_ends_after_the_window(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _config(h1=H1))
    engine.tick()
    clock.at += timedelta(minutes=121)
    _, unsubscribe = engine.tick()
    assert unsubscribe == {POOL}


def test_strategy_delay_overrides_the_global_delay(tmp_path: Path) -> None:
    fast = TEST_STRATEGY.model_copy(update={"delay_ms": 0})
    config = _config(slow=TEST_STRATEGY, fast=fast)
    assert config.delay_ms_for("fast") == 0
    assert config.delay_ms_for("slow") == config.execution.delay_ms == 1000
    engine, clock = _engine(tmp_path, config)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    # Compras a cada 0,3 s com preço subindo: a estratégia sem atraso compra no evento
    # seguinte; a de 1 s, quatro eventos depois, mais caro.
    for i in range(40):
        clock.at += timedelta(milliseconds=300)
        engine.on_event(fake.buy(f"b{i}", D(1), clock.at), clock.at)
    fast_entry = engine.wallets["fast"].open[MINT].entry_price
    slow_entry = engine.wallets["slow"].open[MINT].entry_price
    assert fast_entry < slow_entry

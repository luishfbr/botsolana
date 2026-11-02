"""Carteiras vencedoras, pools fundos e alvo líquido (ADR 0030)."""

import json
import sqlite3
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from botsolana.lab import curve
from botsolana.lab.config import EntryFilters, ExitRules, LabConfig, StrategyConfig
from botsolana.lab.ledger import Bar, Phase, TokenState
from botsolana.lab.smartmoney import SmartMoneyConfig, WalletBook
from botsolana.lab.strategies import ExitReason, entry_blockers, exit_decision

from .helpers import LAB_CONFIG, TEST_STRATEGY, FakeCurve
from .test_engine import MINT, POOL, T0, _engine, _pump
from .test_migrated_and_delay import _config, _migrate, _pool_trade

D = Decimal
SOL = 10**9
RULES = SmartMoneyConfig()


def _round_trip(
    book: WalletBook, wallet: str, mint: str, start_s: int, hold_s: int, sol_out: int
) -> None:
    """Compra 1 SOL em `start_s` e vende tudo `hold_s` depois, recebendo `sol_out`."""
    at = T0 + timedelta(seconds=start_s)
    book.on_trade(mint=mint, wallet=wallet, is_buy=True, lamports=SOL, tokens=1000, at=at)
    later = at + timedelta(seconds=hold_s)
    book.on_trade(mint=mint, wallet=wallet, is_buy=False, lamports=sol_out, tokens=1000, at=later)


def _winner(book: WalletBook, wallet: str = "w", tokens: int = 5) -> None:
    for i in range(tokens):
        _round_trip(book, wallet, f"m{i}", start_s=i * 100, hold_s=30, sol_out=2 * SOL)


# ---------------------------------------------------------------- livro de carteiras


def test_wallet_becomes_winner_after_enough_profitable_closes() -> None:
    book = WalletBook(RULES)
    _winner(book, tokens=4)
    now = T0 + timedelta(hours=1)
    assert not book.is_winner("w", now)  # 4 < 5 fechamentos
    _round_trip(book, "w", "m9", start_s=900, hold_s=30, sol_out=2 * SOL)
    score = book.score("w", now)
    assert score is not None
    assert score.closed == 5
    assert score.hit_pct == D(100)
    assert score.pnl_sol == D(5)
    assert book.is_winner("w", now)


def test_close_needs_ninety_percent_sold() -> None:
    book = WalletBook(RULES)
    book.on_trade(mint="m", wallet="w", is_buy=True, lamports=SOL, tokens=1000, at=T0)
    book.on_trade(mint="m", wallet="w", is_buy=False, lamports=SOL, tokens=899, at=T0)
    assert book.score("w", T0) is None  # 89,9% vendido: ainda aberta
    book.on_trade(mint="m", wallet="w", is_buy=False, lamports=SOL, tokens=1, at=T0)
    score = book.score("w", T0)
    assert score is not None
    assert score.pnl_sol == D(1)


def test_low_hit_rate_or_loss_is_not_a_winner() -> None:
    book = WalletBook(RULES)
    for i in range(3):  # 3 ganhos pequenos e 2 perdas grandes: 60% de acerto, prejuízo
        _round_trip(book, "w", f"g{i}", start_s=i * 100, hold_s=30, sol_out=SOL + SOL // 10)
    for i in range(2):
        _round_trip(book, "w", f"l{i}", start_s=500 + i * 100, hold_s=30, sol_out=SOL // 10)
    now = T0 + timedelta(hours=1)
    score = book.score("w", now)
    assert score is not None
    assert score.hit_pct == D(60)
    assert score.pnl_sol < 0
    assert not book.is_winner("w", now)


def test_snipers_with_short_holds_are_excluded() -> None:
    book = WalletBook(RULES)
    for i in range(6):
        _round_trip(book, "bot", f"m{i}", start_s=i * 100, hold_s=3, sol_out=2 * SOL)
    assert not book.is_winner("bot", T0 + timedelta(hours=1))


def test_closes_outside_the_window_do_not_count() -> None:
    book = WalletBook(RULES)
    _winner(book)
    assert book.is_winner("w", T0 + timedelta(hours=23))
    assert not book.is_winner("w", T0 + timedelta(hours=25))


def test_score_is_causal() -> None:
    book = WalletBook(RULES)
    _winner(book)  # fechamentos entre T0 e T0 + 430 s
    assert not book.is_winner("w", T0 + timedelta(seconds=200))  # só 2 fechados até aqui


def test_dead_token_closes_at_the_last_price() -> None:
    book = WalletBook(RULES)
    book.on_trade(mint="m", wallet="w", is_buy=True, lamports=SOL, tokens=10**6, at=T0)
    later = T0 + timedelta(minutes=10)
    book.drop_mint("m", D("0.1"), later)  # 1 token inteiro a 0,1 SOL
    score = book.score("w", later)
    assert score is not None
    assert score.pnl_sol == D("-0.9")
    assert score.median_hold_seconds == 600


def test_sell_without_a_seen_buy_is_ignored() -> None:
    book = WalletBook(RULES)
    book.on_trade(mint="m", wallet="w", is_buy=False, lamports=SOL, tokens=10, at=T0)
    assert book.score("w", T0) is None


def test_winners_bought_counts_distinct_winners_in_the_window() -> None:
    book = WalletBook(RULES)
    _winner(book, "a")
    _winner(book, "b")
    at = T0 + timedelta(hours=1)
    for wallet in ("a", "a", "b", "novato"):
        book.on_trade(mint="alvo", wallet=wallet, is_buy=True, lamports=SOL, tokens=1, at=at)
    assert book.winners_bought("alvo", at) == 2
    assert book.winners_holding("alvo", at) == 2
    snapshot = book.snapshot("alvo", at)
    assert snapshot["vencedoras_compraram"] == "2"
    assert snapshot["carteiras_no_livro"] == "2"
    # O relógio só anda para frente: a consulta descarta as compras fora da janela.
    assert book.winners_bought("alvo", at + timedelta(seconds=61)) == 0


def test_book_keeps_at_most_max_wallets() -> None:
    book = WalletBook(RULES.model_copy(update={"max_wallets": 1000}))
    for i in range(1005):
        _round_trip(book, f"w{i}", "m", start_s=i, hold_s=30, sol_out=SOL)
    assert len(book) == 1000
    assert book.score("w0", T0 + timedelta(hours=1)) is None  # a mais antiga saiu


# ---------------------------------------------------------------- ledger e motor


def test_ledger_feeds_the_book_with_curve_trades(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    clock.at += timedelta(seconds=1)
    buy = fake.buy("w", D(1), clock.at)
    engine.on_event(buy, clock.at)
    clock.at += timedelta(seconds=30)
    engine.on_event(fake.sell("w", buy.token_amount, clock.at), clock.at)
    score = engine.ledger.smart.score("w", clock.at)
    assert score is not None
    assert score.closed == 1
    assert score.pnl_sol < 0
    assert score.median_hold_seconds == 30


def test_entry_records_smart_money_fields(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    _pump(engine, clock, fake, 31)
    assert MINT in engine.wallets["padre_soon"].open
    db = sqlite3.connect(tmp_path / "lab.sqlite")
    (raw,) = db.execute("SELECT entry_metrics FROM positions").fetchone()
    db.close()
    metrics = json.loads(raw)
    assert metrics["vencedoras_compraram"] == "0"
    assert "carteiras_no_livro" in metrics
    assert "livro_minutos" in metrics


def test_min_smart_wallets_blocks_without_winners(tmp_path: Path) -> None:
    smart = TEST_STRATEGY.model_copy(
        update={"entry": TEST_STRATEGY.entry.model_copy(update={"min_smart_wallets": 2})}
    )
    config = LAB_CONFIG.model_copy(update={"strategies": {"vencedoras": smart}})
    engine, clock = _engine(tmp_path, config)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    _pump(engine, clock, fake, 31)
    assert not engine.wallets["vencedoras"].open
    token = engine.ledger.tokens[MINT]
    blockers = entry_blockers(token, smart.entry, clock.at, D(200), smart_wallets=lambda: 1)
    assert blockers == ["vencedoras_compraram 1.00 < 2"]
    assert entry_blockers(token, smart.entry, clock.at, D(200), smart_wallets=lambda: 2) == []


def test_smart_wallets_enter_with_two_winners(tmp_path: Path) -> None:
    smart = TEST_STRATEGY.model_copy(
        update={"entry": TEST_STRATEGY.entry.model_copy(update={"min_smart_wallets": 2})}
    )
    config = LAB_CONFIG.model_copy(update={"strategies": {"vencedoras": smart}})
    engine, clock = _engine(tmp_path, config)
    _winner(engine.ledger.smart, "vA")
    _winner(engine.ledger.smart, "vB")
    clock.at = T0 + timedelta(hours=1)
    fake = FakeCurve(MINT, clock.at)
    engine.on_event(fake.create(), clock.at)
    for wallet in ("vA", "vB"):
        clock.at += timedelta(seconds=1)
        engine.on_event(fake.buy(wallet, D(1), clock.at), clock.at)
    _pump(engine, clock, fake, 30)
    assert MINT in engine.wallets["vencedoras"].open


# ---------------------------------------------------------------- barras do pool


def _pool_token(price: str, bars: list[tuple[int, str, str]]) -> TokenState:
    """Token no pool com preço à vista `price` e barras a `offset` minutos de T0."""
    token = TokenState(mint="m", seen_from_creation=True, first_seen_at=T0, phase=Phase.POOL)
    minute = int(T0.timestamp()) // 60
    for offset, high, low in bars:
        token.bars.append(Bar(minute + offset, D(high), D(low)))
    tokens = 10**15
    token.reserves = curve.Reserves(sol=int(D(price) * tokens / 10**6 * 10**9), tokens=tokens)
    return token


def test_drawdown_from_high_and_rebound_use_the_bars() -> None:
    now = T0 + timedelta(minutes=30)
    bars = [(0, "2.0", "1.9"), (20, "1.5", "1.2"), (29, "1.4", "1.25"), (30, "1.3", "1.3")]
    token = _pool_token("1.3", bars)
    drawdown = token.drawdown_from_high_pct(now, 30)  # a barra do minuto 0 fica fora
    assert drawdown is not None
    assert abs(drawdown - D("13.33")) < D("0.1")
    rebound = token.rebound_pct(now, 5)  # mínima dos minutos 26 a 30: 1,25
    assert rebound is not None
    assert abs(rebound - D(4)) < D("0.1")


def test_bars_are_recorded_only_in_the_pool(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _config(h1=TEST_STRATEGY))
    token = engine.ledger.tokens[MINT]
    assert not token.bars  # curva não gera barras
    for i in range(3):
        clock.at += timedelta(seconds=30)
        engine.on_event(_pool_trade(f"p{i}", 80 + i, 1), clock.at)
    assert len(token.bars) >= 1
    assert all(bar.low <= bar.high for bar in token.bars)


def test_pullback_filters_block_and_pass() -> None:
    filters = EntryFilters(min_drawdown_from_high_pct=D(8), min_rebound_pct=D(2))
    now = T0 + timedelta(minutes=30)
    token = _pool_token("1.3", [(15, "1.5", "1.2"), (30, "1.3", "1.27")])
    assert entry_blockers(token, filters, now, D(200), "migrated") == []
    flat = _pool_token("1.3", [(30, "1.31", "1.29")])
    blockers = entry_blockers(flat, filters, now, D(200), "migrated")
    assert any(b.startswith("queda_da_maxima_pct") for b in blockers)


# ---------------------------------------------------------------- alvo líquido


NET_RULES = ExitRules(
    stop_loss_pct=D(5),
    take_profit_multiple=D(3),
    take_profit_sell_fraction=D(1),
    max_holding_minutes=D(60),
    stale_exit_minutes=D(10),
    take_profit_net_pct=D(5),
)


def test_net_target_triggers_on_net_result_not_on_price() -> None:
    common = {"held": timedelta(minutes=1), "since_last_trade": timedelta(0)}
    below = exit_decision(
        rules=NET_RULES, multiple=D("1.07"), partial_done=False, net_pnl_pct=D("4.9"), **common
    )
    assert below is None
    hit = exit_decision(
        rules=NET_RULES, multiple=D("1.07"), partial_done=False, net_pnl_pct=D(5), **common
    )
    assert hit is not None
    assert hit.reason is ExitReason.TAKE_PROFIT


def test_engine_net_pnl_matches_the_realized_sale(tmp_path: Path) -> None:
    strategy = TEST_STRATEGY.model_copy(update={"exit": NET_RULES})
    config = LAB_CONFIG.model_copy(update={"strategies": {"liq": strategy}})
    engine, clock = _engine(tmp_path, config)
    fake = FakeCurve(MINT, T0)
    engine.on_event(fake.create(), T0)
    _pump(engine, clock, fake, 31)
    wallet = engine.wallets["liq"]
    position = wallet.open[MINT]
    # Compras pequenas, uma a uma, até o alvo líquido disparar. A venda sai no evento
    # seguinte (1 s de atraso), então o realizado passa um pouco do alvo.
    for i in range(400):
        if MINT not in wallet.open:
            break
        clock.at += timedelta(seconds=1)
        engine.on_event(fake.buy(f"x{i}", D("0.05"), clock.at), clock.at)
    assert MINT not in wallet.open
    realized = position.pnl_sol / position.cost_sol * 100
    assert D(5) <= realized < D(10)
    db = sqlite3.connect(tmp_path / "lab.sqlite")
    (reason,) = db.execute("SELECT exit_reason FROM positions").fetchone()
    db.close()
    assert reason == "alvo"  # alvo líquido: o múltiplo de 3x nunca foi tocado


# ---------------------------------------------------------------- pools fundos


def _deep_config() -> LabConfig:
    """Uma estratégia migrated que nunca entra, só para assinar o pool."""
    never = EntryFilters(min_pool_sol=D(10_000))
    config = _config(h1=StrategyConfig(tab="migrated", entry=never, exit=NET_RULES))
    tracking = config.tracking.model_copy(update={"deep_pool_min_sol": D(100)})
    return config.model_copy(update={"tracking": tracking})


def test_deep_pool_stays_watched_after_the_migrated_window(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _deep_config())
    engine.tick()
    clock.at += timedelta(minutes=10)
    engine.on_event(_pool_trade("p", 120, 1), clock.at)  # pool de 120 SOL: fundo
    assert engine.deep_pools == 1
    for _ in range(14):  # 2 h 20 min com trades a cada 10 min
        clock.at += timedelta(minutes=10)
        engine.on_event(_pool_trade("p", 120, 1), clock.at)
        _, unsubscribe = engine.tick()
        assert POOL not in unsubscribe
    assert MINT in engine.ledger.tokens


def test_shallow_pool_is_released_after_the_window(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _deep_config())
    engine.tick()
    clock.at += timedelta(minutes=10)
    engine.on_event(_pool_trade("p", 90, 1), clock.at)
    assert engine.deep_pools == 0
    clock.at += timedelta(minutes=111)
    _, unsubscribe = engine.tick()
    assert unsubscribe == {POOL}


def test_deep_pool_is_released_when_it_stops_trading(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _deep_config())
    engine.tick()
    clock.at += timedelta(minutes=10)
    engine.on_event(_pool_trade("p", 120, 1), clock.at)
    clock.at += timedelta(minutes=115)  # sem trades há 115 min (> stale_minutes)
    _, unsubscribe = engine.tick()
    assert unsubscribe == {POOL}
    assert engine.deep_pools == 0


def test_deep_pool_is_released_after_the_long_window(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _deep_config())
    engine.tick()
    for _ in range(24 * 6 + 2):  # 24 h 20 min, um trade a cada 10 min
        clock.at += timedelta(minutes=10)
        engine.on_event(_pool_trade("p", 120, 1), clock.at)
        _, unsubscribe = engine.tick()
        if unsubscribe:
            break
    assert unsubscribe == {POOL}
    assert clock.at - T0 >= timedelta(hours=24)


def test_deep_pool_limit(tmp_path: Path) -> None:
    config = _deep_config()
    tracking = config.tracking.model_copy(update={"deep_pool_max": 1})
    engine, clock = _migrate(tmp_path, config.model_copy(update={"tracking": tracking}))
    engine._deep.add("outro")  # um pool fundo já ocupa o limite
    clock.at += timedelta(minutes=10)
    engine.on_event(_pool_trade("p", 120, 1), clock.at)
    assert MINT not in engine._deep

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from botsolana.lab.config import LabConfig
from botsolana.lab.engine import LabEngine
from botsolana.lab.store import LabStore
from botsolana.lab.wallet import NameRecord, Wallet, name_key

from .helpers import LAB_CONFIG, TEST_STRATEGY, FakeCurve
from .test_engine import MINT, T0, Clock, _engine, _open_position, _pump
from .test_migrated_and_delay import _config

D = Decimal
TODAY = T0.date()  # T0 = 09:00 em Brasília

# ---------------------------------------------------------------- cópias (ADR 0028)


def test_name_key_ignores_case_and_spaces() -> None:
    assert name_key(" Shithouse ") == name_key("SHITHOUSE") == "shithouse"
    assert name_key("  ") is None


def test_name_blocker_after_a_win_allows_one_more_entry() -> None:
    wallet = Wallet(strategy="s", cash=D(5))
    rule = (2, "win")
    assert wallet.name_blocker("odds", TODAY, *rule) is None  # nome novo
    wallet.names["odds"] = NameRecord(day=TODAY, entries=1, last_mint="m1")
    assert wallet.name_blocker("ODDS", TODAY, *rule) == "entrada anterior do nome ainda aberta"
    wallet.names["odds"].last_pnl = D("-0.05")
    assert wallet.name_blocker("odds", TODAY, *rule) == "entrada anterior do nome perdeu"
    wallet.names["odds"].last_pnl = D("0.05")
    assert wallet.name_blocker("odds", TODAY, *rule) is None
    wallet.names["odds"].entries = 2
    assert wallet.name_blocker("odds", TODAY, *rule) == "nome já operado 2x hoje"
    # Outro dia de Brasília: o nome começa de novo.
    assert wallet.name_blocker("odds", TODAY + timedelta(days=1), *rule) is None
    # Sem regra configurada, nada bloqueia.
    assert wallet.name_blocker("odds", TODAY, None, "any") is None


def test_name_blocker_after_a_loss_rule() -> None:
    wallet = Wallet(strategy="s", cash=D(5))
    wallet.names["odds"] = NameRecord(day=TODAY, entries=1, last_mint="m1", last_pnl=D("0.05"))
    assert wallet.name_blocker("odds", TODAY, 2, "loss") == "entrada anterior do nome ganhou"
    wallet.names["odds"].last_pnl = D("-0.05")
    assert wallet.name_blocker("odds", TODAY, 2, "loss") is None


def _copies_config() -> LabConfig:
    copies = TEST_STRATEGY.model_copy(
        update={"max_entries_per_name": 2, "name_reentry_after": "win"}
    )
    return _config(copias=copies, livre=TEST_STRATEGY)


def _launch(engine: LabEngine, clock: Clock, n: int, symbol: str = "TST") -> str:
    mint = f"Mint{n}" + "1" * 39
    fake = FakeCurve(mint, clock.at, symbol=symbol)
    engine.on_event(fake.create(), clock.at)
    _pump(engine, clock, fake, 31)
    return mint


def test_copy_enters_only_after_the_previous_entry_of_the_name_won(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path, _copies_config())
    copias, livre = engine.wallets["copias"], engine.wallets["livre"]
    first = _launch(engine, clock, 1)
    assert first in copias.open
    second = _launch(engine, clock, 2, symbol="tst")  # cópia com a 1ª ainda aberta
    assert second not in copias.traded
    assert second in livre.open  # a estratégia sem regra entra em todas as cópias
    copias.names["tst"].last_pnl = D("-0.05")  # a 1ª fechou no prejuízo
    assert _launch(engine, clock, 3) not in copias.traded
    copias.names["tst"].last_pnl = D("0.05")  # a 1ª fechou no lucro
    assert _launch(engine, clock, 4) in copias.open
    assert copias.names["tst"].entries == 2
    copias.names["tst"].last_pnl = D("0.05")
    assert _launch(engine, clock, 5) not in copias.traded  # já são 2 no dia
    assert _launch(engine, clock, 6, symbol="OUTRO") in copias.open


def test_copies_signalled_together_buy_only_one(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path, _copies_config())
    first = FakeCurve("Mint1" + "1" * 39, clock.at)
    engine.on_event(first.create(), clock.at)
    _pump(engine, clock, first, 30)  # sinal da 1ª, compra ainda pendente
    second = _launch(engine, clock, 2)  # a cópia passa no filtro antes da 1ª executar
    _pump(engine, clock, first, 1)
    copias = engine.wallets["copias"]
    assert first.mint in copias.open
    assert second not in copias.traded


def test_restart_rebuilds_the_names_traded_today(tmp_path: Path) -> None:
    _open_position(tmp_path)
    restored = LabStore(tmp_path / "lab.sqlite").load_wallets(LAB_CONFIG.wallet)
    record = restored["padre_soon"].names["tst"]
    assert (record.day, record.entries, record.last_mint, record.last_pnl) == (
        TODAY,
        1,
        MINT,
        None,
    )


# ---------------------------------------------------------------- stop da carteira


def test_strategy_can_turn_off_the_wallet_stop(tmp_path: Path) -> None:
    control = TEST_STRATEGY.model_copy(update={"stop_below_sol": D(0)})
    config = _config(controle=control, normal=TEST_STRATEGY)
    assert config.stop_below_for("controle") == D(0)
    assert config.stop_below_for("normal") == LAB_CONFIG.wallet.stop_below_sol
    engine, _ = _engine(tmp_path, config)
    for wallet in engine.wallets.values():
        wallet.cash = D("2.4")  # abaixo dos 2,5 SOL gerais
    # Ao reiniciar, cada carteira volta com o stop da sua estratégia.
    store = LabStore(tmp_path / "lab2.sqlite")
    store.load_wallets = lambda _config: engine.wallets  # type: ignore[method-assign]
    restarted = LabEngine(config, store, now=lambda: T0, notify=lambda _m: None)
    assert restarted.wallets["normal"].stopped
    assert not restarted.wallets["controle"].stopped


def test_strategy_stop_must_be_below_the_initial_balance() -> None:
    raw = LAB_CONFIG.model_dump()
    raw["strategies"]["padre_soon"]["stop_below_sol"] = LAB_CONFIG.wallet.initial_sol
    with pytest.raises(ValidationError, match="stop_below_sol deve ser menor"):
        LabConfig.model_validate(raw)

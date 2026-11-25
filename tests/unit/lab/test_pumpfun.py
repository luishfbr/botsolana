import base64
import json
from pathlib import Path

import pytest

from botsolana.lab.chain.pumpfun import (
    TRADE,
    CurveComplete,
    CurveCreate,
    CurveTrade,
    DecodeError,
    Migration,
    PoolTrade,
    decode_event,
    events_from_logs,
)

# Logs reais da RPC pública, gravados em 30/10/2026.
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "pumpfun_logs.json"
FIXTURES = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_decodes_a_real_create_with_sol_quote() -> None:
    events, errors = events_from_logs(FIXTURES["create_sol"])
    creates = [e for e in events if isinstance(e, CurveCreate)]
    assert errors == 0
    assert len(creates) == 1
    create = creates[0]
    assert create.mint.endswith("pump")
    assert create.sol_quote
    assert create.virtual_sol_reserves == 30_000_000_000
    assert create.virtual_token_reserves == 1_073_000_000_000_000
    assert create.real_token_reserves == 793_100_000_000_000
    assert create.token_total_supply == 1_000_000_000_000_000


def test_marks_create_with_another_quote() -> None:
    events, _ = events_from_logs(FIXTURES["create_other_quote"])
    assert [e.sol_quote for e in events if isinstance(e, CurveCreate)] == [False]


def test_decodes_a_real_trade_with_consistent_reserves() -> None:
    events, errors = events_from_logs(FIXTURES["trade"])
    trades = [e for e in events if isinstance(e, CurveTrade)]
    assert errors == 0
    assert trades
    trade = trades[0]
    # Na curva do pump.fun, virtual - real de tokens é constante (279,9 mi de tokens).
    assert trade.virtual_token_reserves - trade.real_token_reserves == 279_900_000_000_000
    assert trade.sol_amount > 0
    assert trade.token_amount > 0


def test_decodes_complete_and_migration_of_the_same_mint() -> None:
    events, _ = events_from_logs(FIXTURES["complete_and_migration"])
    complete = next(e for e in events if isinstance(e, CurveComplete))
    migration = next(e for e in events if isinstance(e, Migration))
    assert complete.mint == migration.mint
    assert len(migration.pool) >= 32


def test_decodes_a_pool_trade() -> None:
    events, _ = events_from_logs(FIXTURES["pool_trade"])
    pool_trades = [e for e in events if isinstance(e, PoolTrade)]
    assert pool_trades
    assert all(t.base_reserves > 0 and t.quote_reserves > 0 for t in pool_trades)


def test_repeated_event_in_the_same_transaction_counts_once() -> None:
    line = next(line for line in FIXTURES["trade"] if line.startswith("Program data: "))
    events, _ = events_from_logs([line, line])
    assert len(events) == 1


def test_truncated_event_is_refused_without_dropping_the_others() -> None:
    good = next(line for line in FIXTURES["trade"] if line.startswith("Program data: "))
    truncated = "Program data: " + base64.b64encode(TRADE + b"\x01" * 20).decode()
    events, errors = events_from_logs([truncated, good])
    assert errors == 1
    assert len(events) == 1


def test_invalid_base64_is_a_decode_error() -> None:
    with pytest.raises(DecodeError):
        decode_event("não é base64!")


def test_unknown_event_is_ignored() -> None:
    assert decode_event(base64.b64encode(b"\x00" * 16).decode()) is None

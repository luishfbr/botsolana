"""Registro dos trades do laboratório em SQLite (ADR 0025).

- Arquivo local (`data/lab.sqlite`, fora do Git), com `sqlite3` da stdlib.
- Só grava em entrada, venda e fechamento: poucas escritas, nenhuma no caminho de cada
  evento da blockchain.
- Valores em SOL como texto (`Decimal` exato); horários em ISO 8601 UTC.
- Ao reiniciar, as carteiras são remontadas a partir das posições gravadas.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from botsolana.core.clock import ensure_utc
from botsolana.lab.config import ExitRules, WalletConfig
from botsolana.lab.paths import PricePath
from botsolana.lab.wallet import Position, Wallet

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY,
    strategy TEXT NOT NULL,
    mint TEXT NOT NULL,
    symbol TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    exit_reason TEXT,
    tokens_bought INTEGER NOT NULL,
    tokens_remaining INTEGER NOT NULL,
    cost_sol TEXT NOT NULL,
    proceeds_sol TEXT NOT NULL,
    entry_price TEXT NOT NULL,
    partial_done INTEGER NOT NULL DEFAULT 0,
    pool TEXT,
    exit_rules TEXT NOT NULL,
    entry_metrics TEXT NOT NULL,
    UNIQUE (strategy, mint)
);
CREATE TABLE IF NOT EXISTS fills (
    id INTEGER PRIMARY KEY,
    position_id INTEGER NOT NULL REFERENCES positions (id),
    side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    at TEXT NOT NULL,
    sol TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    price TEXT NOT NULL,
    pool_fee_sol TEXT NOT NULL,
    costs_sol TEXT NOT NULL,
    reason TEXT NOT NULL
);
-- Colunas acrescentadas depois da primeira versão ficam em `_ADDED_COLUMNS`.
CREATE INDEX IF NOT EXISTS positions_open ON positions (closed_at) WHERE closed_at IS NULL;
"""


# Colunas novas em bancos já existentes (o SQLite não tem ADD COLUMN IF NOT EXISTS).
_ADDED_COLUMNS = {
    "path_json": "TEXT",  # [[ms desde a entrada, múltiplo], ...] (lab/paths.py)
    "max_multiple": "TEXT",
    "min_multiple": "TEXT",
}


@dataclass(frozen=True, slots=True)
class Fill:
    side: str
    at: datetime
    sol: Decimal  # gasto na compra / líquido recebido na venda (antes dos custos)
    tokens: int
    price: Decimal  # SOL por token, efetivo
    pool_fee_sol: Decimal
    costs_sol: Decimal
    reason: str


class LabStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)  # `with self._db:` = uma transação
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(SCHEMA)
        existing = {row[1] for row in self._db.execute("PRAGMA table_info(positions)")}
        with self._db:
            for name, kind in _ADDED_COLUMNS.items():
                if name not in existing:
                    # Nomes e tipos vêm de `_ADDED_COLUMNS`, fixos no código.
                    sql = f"ALTER TABLE positions ADD COLUMN {name} {kind}"
                    self._db.execute(sql)

    def close(self) -> None:
        self._db.close()

    def open_position(self, position: Position, fill: Fill, metrics: dict[str, str]) -> int:
        with self._db:
            cur = self._db.execute(
                "INSERT INTO positions (strategy, mint, symbol, opened_at, tokens_bought,"
                " tokens_remaining, cost_sol, proceeds_sol, entry_price, exit_rules,"
                " entry_metrics) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    position.strategy,
                    position.mint,
                    position.symbol,
                    position.opened_at.isoformat(),
                    position.tokens_bought,
                    position.tokens_remaining,
                    str(position.cost_sol),
                    str(position.proceeds_sol),
                    str(position.entry_price),
                    position.rules.model_dump_json(),
                    json.dumps(metrics, ensure_ascii=False),
                ),
            )
            position_id = cur.lastrowid
            if position_id is None:
                raise RuntimeError("sqlite não devolveu o id da posição")
            self._insert_fill(position_id, fill)
        return position_id

    def record_sell(self, position: Position, fill: Fill, *, closed: bool) -> None:
        with self._db:
            self._insert_fill(position.id, fill)
            self._db.execute(
                "UPDATE positions SET tokens_remaining = ?, proceeds_sol = ?, partial_done = ?,"
                " pool = ?, closed_at = ?, exit_reason = ? WHERE id = ?",
                (
                    position.tokens_remaining,
                    str(position.proceeds_sol),
                    int(position.partial_done),
                    position.pool,
                    fill.at.isoformat() if closed else None,
                    fill.reason if closed else None,
                    position.id,
                ),
            )

    def merge_metrics(self, mint: str, extra: dict[str, str]) -> None:
        """Acrescenta campos ao `entry_metrics` das posições deste token."""
        with self._db:
            rows = self._db.execute(
                "SELECT id, entry_metrics FROM positions WHERE mint = ?", (mint,)
            ).fetchall()
            for position_id, raw in rows:
                metrics = json.loads(raw) | extra
                self._db.execute(
                    "UPDATE positions SET entry_metrics = ? WHERE id = ?",
                    (json.dumps(metrics, ensure_ascii=False), position_id),
                )

    def set_pool(self, position: Position) -> None:
        with self._db:
            self._db.execute(
                "UPDATE positions SET pool = ? WHERE id = ?", (position.pool, position.id)
            )

    def record_path(self, path: PricePath) -> None:
        with self._db:
            self._db.execute(
                "UPDATE positions SET path_json = ?, max_multiple = ?, min_multiple = ?"
                " WHERE id = ?",
                (
                    path.to_json(),
                    str(path.max_multiple) if path.max_multiple is not None else None,
                    str(path.min_multiple) if path.min_multiple is not None else None,
                    path.position_id,
                ),
            )

    def _insert_fill(self, position_id: int, fill: Fill) -> None:
        self._db.execute(
            "INSERT INTO fills (position_id, side, at, sol, tokens, price, pool_fee_sol,"
            " costs_sol, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                position_id,
                fill.side,
                fill.at.isoformat(),
                str(fill.sol),
                fill.tokens,
                str(fill.price),
                str(fill.pool_fee_sol),
                str(fill.costs_sol),
                fill.reason,
            ),
        )

    def load_wallets(self, config: WalletConfig) -> dict[str, Wallet]:
        """Remonta as carteiras: saldo, posições abertas e tokens já operados."""
        wallets: dict[str, Wallet] = {}
        rows = self._db.execute(
            "SELECT id, strategy, mint, symbol, opened_at, closed_at, tokens_bought,"
            " tokens_remaining, cost_sol, proceeds_sol, entry_price, partial_done, pool,"
            " exit_rules FROM positions ORDER BY id"
        ).fetchall()
        for row in rows:
            (pid, strategy, mint, symbol, opened_at, closed_at, bought, remaining,
             cost, proceeds, entry_price, partial, pool, rules) = row  # fmt: skip
            wallet = wallets.setdefault(strategy, Wallet.fresh(strategy, config))
            position = Position(
                strategy=strategy,
                mint=mint,
                symbol=symbol,
                opened_at=ensure_utc(datetime.fromisoformat(opened_at)),
                tokens_bought=bought,
                tokens_remaining=remaining,
                cost_sol=Decimal(cost),
                entry_price=Decimal(entry_price),
                rules=ExitRules.model_validate_json(rules),
                id=pid,
                partial_done=bool(partial),
                pool=pool,
            )
            wallet.opened(position)
            wallet.sold(position, Decimal(proceeds))
            if closed_at is not None:
                wallet.closed_position(position)
        for wallet in wallets.values():
            wallet.check_stop(config)
        return wallets

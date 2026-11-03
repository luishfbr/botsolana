"""Carteiras fictícias e posições do laboratório (ADR 0025).

Uma carteira por estratégia, em SOL e com `Decimal`:

- `cash` é o SOL livre. A compra tira o SOL gasto mais os custos; a venda devolve o
  líquido menos os custos;
- o patrimônio para o stop é o `cash` mais o custo das posições abertas, como no
  serviço `paper` (ADR 0024);
- uma entrada por token e por estratégia (sem reentrada);
- cópias (ADR 0028): o resultado da última entrada de cada símbolo no dia de Brasília
  fica em `names`. É remontado do SQLite ao reiniciar, porque vem das posições;
- limites do dia (ADR 0027): o patrimônio marcado a mercado é comparado com o do
  início do dia (meia-noite de Brasília). O dia não é gravado no SQLite: depois de
  reiniciar, conta a partir do reinício.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from botsolana.core.clock import BRASILIA
from botsolana.lab.config import ExitRules, WalletConfig

ZERO = Decimal(0)
HUNDRED = Decimal(100)


@dataclass(slots=True)
class Position:
    strategy: str
    mint: str
    symbol: str
    opened_at: datetime
    tokens_bought: int  # unidades brutas
    tokens_remaining: int
    cost_sol: Decimal  # SOL da compra + custos
    entry_price: Decimal  # SOL por token, efetivo (com a taxa da curva)
    rules: ExitRules
    id: int = 0
    proceeds_sol: Decimal = ZERO  # vendas, líquido de taxas e custos
    partial_done: bool = False
    pool: str | None = None
    closing: bool = False  # venda total pendente

    @property
    def pnl_sol(self) -> Decimal:
        return self.proceeds_sol - self.cost_sol


def name_key(symbol: str) -> str | None:
    """Nome usado para achar cópias: o símbolo sem espaços e sem caixa."""
    key = symbol.strip().casefold()
    return key or None


@dataclass(slots=True)
class NameRecord:
    """Entradas de um símbolo num dia, e o resultado da última (None = aberta)."""

    day: date
    entries: int
    last_mint: str
    last_pnl: Decimal | None = None


@dataclass(slots=True)
class Wallet:
    strategy: str
    cash: Decimal
    open: dict[str, Position] = field(default_factory=dict)  # por mint
    traded: set[str] = field(default_factory=set)
    closed: int = 0
    wins: int = 0
    realized_pnl: Decimal = ZERO
    stopped: bool = False
    day: date | None = None
    day_start_equity: Decimal = ZERO
    day_stop: str | None = None  # "stop_do_dia" ou "alvo_do_dia" até o dia virar
    names: dict[str, NameRecord] = field(default_factory=dict)  # por `name_key`

    @classmethod
    def fresh(cls, strategy: str, config: WalletConfig) -> Wallet:
        return cls(strategy=strategy, cash=config.initial_sol)

    @property
    def open_cost(self) -> Decimal:
        return sum((p.cost_sol - p.proceeds_sol for p in self.open.values()), ZERO)

    @property
    def equity(self) -> Decimal:
        return self.cash + self.open_cost

    def blockers(self, mint: str, needed_sol: Decimal, config: WalletConfig) -> list[str]:
        reasons: list[str] = []
        if self.stopped:
            reasons.append("carteira parada (stop)")
        if self.day_stop:
            reasons.append(f"limite do dia ({self.day_stop})")
        if mint in self.traded:
            reasons.append("token já operado")
        if len(self.open) >= config.max_open_positions:
            reasons.append("máximo de posições abertas")
        if self.cash < needed_sol:
            reasons.append("saldo insuficiente")
        return reasons

    def name_blocker(
        self,
        symbol: str,
        today: date,
        max_entries: int | None,
        reentry_after: Literal["win", "loss", "any"],
    ) -> str | None:
        """Motivo para não entrar numa cópia de um nome já operado hoje (ADR 0028)."""
        key = name_key(symbol)
        if max_entries is None or key is None:
            return None
        record = self.names.get(key)
        if record is None or record.day != today:
            return None
        if record.entries >= max_entries:
            return f"nome já operado {record.entries}x hoje"
        if record.last_pnl is None:
            return "entrada anterior do nome ainda aberta"
        if reentry_after == "win" and record.last_pnl <= 0:
            return "entrada anterior do nome perdeu"
        if reentry_after == "loss" and record.last_pnl > 0:
            return "entrada anterior do nome ganhou"
        return None

    def check_stop(self, stop_below_sol: Decimal) -> bool:
        """Liga o stop se o patrimônio caiu abaixo do limite. Devolve se acabou de ligar."""
        if not self.stopped and self.equity < stop_below_sol:
            self.stopped = True
            return True
        return False

    def roll_day(self, today: date, marked_equity: Decimal) -> bool:
        """Começa um dia novo se a data mudou. Devolve se mudou."""
        if self.day == today:
            return False
        self.day = today
        self.day_start_equity = marked_equity
        self.day_stop = None
        return True

    def day_pnl_pct(self, marked_equity: Decimal) -> Decimal:
        if not self.day_start_equity:
            return ZERO
        return (marked_equity / self.day_start_equity - 1) * HUNDRED

    def check_day_limits(
        self, marked_equity: Decimal, stop_pct: Decimal | None, target_pct: Decimal | None
    ) -> str | None:
        """Liga o limite do dia se ele foi atingido. Devolve o motivo se acabou de ligar."""
        if self.day_stop is not None or self.day is None:
            return None
        result = self.day_pnl_pct(marked_equity)
        if stop_pct is not None and result <= -stop_pct:
            self.day_stop = "stop_do_dia"
        elif target_pct is not None and result >= target_pct:
            self.day_stop = "alvo_do_dia"
        return self.day_stop

    def opened(self, position: Position) -> None:
        self.cash -= position.cost_sol
        self.open[position.mint] = position
        self.traded.add(position.mint)
        key = name_key(position.symbol)
        if key is not None:
            day = position.opened_at.astimezone(BRASILIA).date()
            record = self.names.get(key)
            entries = record.entries + 1 if record is not None and record.day == day else 1
            self.names[key] = NameRecord(day=day, entries=entries, last_mint=position.mint)

    def sold(self, position: Position, net_sol: Decimal) -> None:
        self.cash += net_sol
        position.proceeds_sol += net_sol

    def closed_position(self, position: Position) -> None:
        self.open.pop(position.mint, None)
        self.closed += 1
        self.realized_pnl += position.pnl_sol
        if position.pnl_sol > 0:
            self.wins += 1
        record = self.names.get(name_key(position.symbol) or "")
        if record is not None and record.last_mint == position.mint:
            record.last_pnl = position.pnl_sol

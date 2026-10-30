"""Carteiras fictícias e posições do laboratório (ADR 0025).

Uma carteira por estratégia, em SOL e com `Decimal`:

- `cash` é o SOL livre. A compra tira o SOL gasto mais os custos; a venda devolve o
  líquido menos os custos;
- o patrimônio para o stop é o `cash` mais o custo das posições abertas, como no
  serviço `paper` (ADR 0024);
- uma entrada por token e por estratégia (sem reentrada);
- limites do dia (ADR 0027): o patrimônio marcado a mercado é comparado com o do
  início do dia (meia-noite de Brasília). O dia não é gravado no SQLite: depois de
  reiniciar, conta a partir do reinício.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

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

    def check_stop(self, config: WalletConfig) -> bool:
        """Liga o stop se o patrimônio caiu abaixo do limite. Devolve se acabou de ligar."""
        if not self.stopped and self.equity < config.stop_below_sol:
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

    def sold(self, position: Position, net_sol: Decimal) -> None:
        self.cash += net_sol
        position.proceeds_sol += net_sol

    def closed_position(self, position: Position) -> None:
        self.open.pop(position.mint, None)
        self.closed += 1
        self.realized_pnl += position.pnl_sol
        if position.pnl_sol > 0:
            self.wins += 1

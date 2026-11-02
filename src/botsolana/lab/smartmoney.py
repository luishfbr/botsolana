"""Livro de carteiras: quem costuma lucrar nos tokens novos do pump.fun (ADR 0030).

Cada trade visto nos tokens acompanhados atualiza a posição da carteira naquele token.
Quando a carteira vende ≥ `close_sold_fraction` do que comprou, o token "fecha" para
ela, com o resultado realizado (SOL recebido - SOL gasto) e a retenção (desde a 1ª
compra). Quando o token sai da memória com a posição ainda aberta, ela fecha marcada
pelo último preço: sem isso, quem nunca vende tokens mortos pareceria vencedor.

Carteira vencedora: nas últimas `window_hours`, ≥ `min_closed_tokens` fechamentos,
acerto ≥ `min_hit_pct`, resultado somado > 0 e retenção mediana ≥
`min_median_hold_seconds`. Tudo é causal: a consulta só enxerga o que já aconteceu.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from pydantic import BaseModel, ConfigDict, Field

from botsolana.core.money import StrictDecimal

HUNDRED = Decimal(100)
LAMPORTS_PER_SOL = Decimal(10**9)
TOKEN_UNIT = Decimal(10**6)


class SmartMoneyConfig(BaseModel):
    """Regra da carteira vencedora. Fixada antes da rodada 7 (ADR 0030)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    window_hours: int = Field(default=24, ge=1, le=72)
    min_closed_tokens: int = Field(default=5, ge=1)
    min_hit_pct: StrictDecimal = Decimal(60)
    min_median_hold_seconds: int = Field(default=20, ge=0)
    close_sold_fraction: StrictDecimal = Decimal("0.9")
    buys_window_seconds: int = Field(default=60, ge=1, le=3600)
    max_wallets: int = Field(default=200_000, ge=1000)
    history_per_wallet: int = Field(default=100, ge=5, le=1000)


@dataclass(slots=True)
class _Open:
    first_buy_at: datetime
    sol_in: int = 0  # lamports
    sol_out: int = 0
    tokens_in: int = 0  # unidades brutas
    tokens_out: int = 0


@dataclass(frozen=True, slots=True)
class Closed:
    at: datetime
    pnl_lamports: int
    hold_seconds: float


@dataclass(frozen=True, slots=True)
class WalletScore:
    closed: int
    hit_pct: Decimal
    pnl_sol: Decimal
    median_hold_seconds: float


class WalletBook:
    def __init__(self, config: SmartMoneyConfig, started_at: datetime | None = None) -> None:
        self.config = config
        self.started_at = started_at
        self._open: dict[str, dict[str, _Open]] = {}  # mint -> carteira -> posição
        self._closed: OrderedDict[str, deque[Closed]] = OrderedDict()  # LRU por carteira
        self._buys: dict[str, deque[tuple[datetime, str]]] = {}  # mint -> compras recentes

    def __len__(self) -> int:
        return len(self._closed)

    # ---------------------------------------------------------------- entrada

    def on_trade(
        self, *, mint: str, wallet: str, is_buy: bool, lamports: int, tokens: int, at: datetime
    ) -> None:
        if self.started_at is None:
            self.started_at = at
        holders = self._open.setdefault(mint, {})
        position = holders.get(wallet)
        if is_buy:
            if position is None:
                position = holders[wallet] = _Open(first_buy_at=at)
            position.sol_in += lamports
            position.tokens_in += tokens
            buys = self._buys.setdefault(mint, deque())
            buys.append((at, wallet))
            self._trim_buys(buys, at)
            return
        if position is None:  # vendeu o que não vimos comprar (transferência): ignora
            return
        position.sol_out += lamports
        position.tokens_out += tokens
        if Decimal(position.tokens_out) >= Decimal(position.tokens_in) * (
            self.config.close_sold_fraction
        ):
            del holders[wallet]
            self._close(wallet, position, at, position.sol_out)

    def drop_mint(self, mint: str, price_sol: Decimal | None, at: datetime) -> None:
        """O token saiu da memória: fecha quem ainda segura, pelo último preço."""
        holders = self._open.pop(mint, {})
        self._buys.pop(mint, None)
        for wallet, position in holders.items():
            left = max(position.tokens_in - position.tokens_out, 0)
            mark = Decimal(left) / TOKEN_UNIT * (price_sol or Decimal(0)) * LAMPORTS_PER_SOL
            self._close(wallet, position, at, position.sol_out + int(mark))

    def _close(self, wallet: str, position: _Open, at: datetime, received: int) -> None:
        history = self._closed.get(wallet)
        if history is None:
            history = self._closed[wallet] = deque(maxlen=self.config.history_per_wallet)
            if len(self._closed) > self.config.max_wallets:
                self._closed.popitem(last=False)
        else:
            self._closed.move_to_end(wallet)
        hold = (at - position.first_buy_at).total_seconds()
        history.append(Closed(at=at, pnl_lamports=received - position.sol_in, hold_seconds=hold))

    def _trim_buys(self, buys: deque[tuple[datetime, str]], now: datetime) -> None:
        start = now - timedelta(seconds=self.config.buys_window_seconds)
        while buys and buys[0][0] < start:
            buys.popleft()

    # ---------------------------------------------------------------- consulta

    def score(self, wallet: str, now: datetime) -> WalletScore | None:
        history = self._closed.get(wallet)
        if not history:
            return None
        start = now - timedelta(hours=self.config.window_hours)
        recent = [c for c in history if start <= c.at <= now]
        if not recent:
            return None
        wins = sum(1 for c in recent if c.pnl_lamports > 0)
        return WalletScore(
            closed=len(recent),
            hit_pct=Decimal(wins) * HUNDRED / len(recent),
            pnl_sol=Decimal(sum(c.pnl_lamports for c in recent)) / LAMPORTS_PER_SOL,
            median_hold_seconds=median(c.hold_seconds for c in recent),
        )

    def is_winner(self, wallet: str, now: datetime) -> bool:
        score = self.score(wallet, now)
        rules = self.config
        return (
            score is not None
            and score.closed >= rules.min_closed_tokens
            and score.hit_pct >= rules.min_hit_pct
            and score.pnl_sol > 0
            and score.median_hold_seconds >= rules.min_median_hold_seconds
        )

    def winners_bought(self, mint: str, now: datetime) -> int:
        """Carteiras vencedoras distintas que compraram o token na janela."""
        buys = self._buys.get(mint)
        if not buys:
            return 0
        self._trim_buys(buys, now)
        wallets = {wallet for at, wallet in buys if at <= now}
        return sum(1 for wallet in wallets if self.is_winner(wallet, now))

    def winners_holding(self, mint: str, now: datetime) -> int:
        holders = self._open.get(mint, {})
        return sum(1 for wallet in holders if self.is_winner(wallet, now))

    def snapshot(self, mint: str, now: datetime) -> dict[str, str]:
        """Campos gravados em cada entrada (ADR 0030)."""
        minutes = (now - self.started_at).total_seconds() / 60 if self.started_at else 0.0
        return {
            "vencedoras_compraram": str(self.winners_bought(mint, now)),
            "vencedoras_seguram": str(self.winners_holding(mint, now)),
            "carteiras_no_livro": str(len(self)),
            "livro_minutos": f"{minutes:.0f}",
        }

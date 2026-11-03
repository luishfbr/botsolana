"""Estado em memória de cada token, montado a partir dos eventos on-chain (ADR 0025).

As métricas do padre (volume, market cap, idade, holders, top 10, dev, fees, progresso)
são calculadas aqui a partir dos trades:

- holders e saldos contam só compras e vendas na curva. Transferências diretas não
  aparecem nos eventos;
- um token que já existia quando o laboratório ligou fica marcado com
  `seen_from_creation=False`. Os números dele estão incompletos e as estratégias não
  entram nele;
- tokens com quote diferente de SOL são ignorados;
- na migração o histórico de preço recomeça, para que a variação e o volume da janela
  na aba migrated contem só o pool (como o `priceChange.m5` da DexScreener).
"""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from botsolana.core.money import lamports_to_sol
from botsolana.lab import curve
from botsolana.lab.chain.pumpfun import (
    CurveComplete,
    CurveCreate,
    CurveTrade,
    Event,
    Migration,
    PoolTrade,
)
from botsolana.lab.config import TrackingConfig
from botsolana.lab.narrative import NarrativeTracker
from botsolana.lab.smartmoney import WalletBook

HUNDRED = Decimal(100)
TOP_HOLDERS = 10
# Termômetro: tokens criados entre 30 e 5 min atrás entram no "% que chegam a $9k".
REACHED_MIN_AGE = timedelta(minutes=5)
REACHED_MAX_AGE = timedelta(minutes=30)
# Barras de 1 minuto do pool (ADR 0030): máxima e mínima das últimas `MAX_BARS` minutos.
MAX_BARS = 60


class Phase(StrEnum):
    CURVE = "curve"  # negociando na curva
    MIGRATING = "migrating"  # curva completa, pool ainda sem preço
    POOL = "pool"  # negociando no PumpSwap


@dataclass(frozen=True, slots=True)
class PricePoint:
    at: datetime
    price: Decimal  # SOL por token
    is_buy: bool
    lamports: int = 0  # volume do trade


@dataclass(slots=True)
class Bar:
    minute: int  # minutos desde a época (UTC)
    high: Decimal
    low: Decimal


@dataclass(slots=True)
class TokenState:
    mint: str
    seen_from_creation: bool
    first_seen_at: datetime
    created_at: datetime | None = None
    symbol: str = ""
    name: str = ""
    uri: str = ""
    creator: str | None = None
    total_supply: int = curve.DEFAULT_TOTAL_SUPPLY
    initial_real_tokens: int = curve.DEFAULT_INITIAL_REAL_TOKENS
    phase: Phase = Phase.CURVE
    reserves: curve.Reserves | None = None
    fee_bps: int = 0
    pool: str | None = None
    migrated_at: datetime | None = None
    last_trade_at: datetime | None = None
    last_chain_timestamp: int = 0
    volume_lamports: int = 0
    fees_lamports: int = 0
    trades: int = 0
    balances: dict[str, int] = field(default_factory=dict)
    history: deque[PricePoint] = field(default_factory=deque)
    peak_price: Decimal | None = None  # maior preço visto desde que o token é acompanhado
    bars: deque[Bar] = field(default_factory=lambda: deque(maxlen=MAX_BARS))  # só no pool

    # ---------------------------------------------------------------- métricas

    @property
    def price(self) -> Decimal | None:
        return curve.price_sol(self.reserves) if self.reserves else None

    @property
    def market_cap_sol(self) -> Decimal | None:
        if self.reserves is None:
            return None
        return curve.market_cap_sol(self.reserves, self.total_supply)

    @property
    def volume_sol(self) -> Decimal:
        return lamports_to_sol(self.volume_lamports)

    @property
    def fees_sol(self) -> Decimal:
        return lamports_to_sol(self.fees_lamports)

    @property
    def progress_pct(self) -> Decimal | None:
        if self.phase is not Phase.CURVE:
            return HUNDRED
        if self.reserves is None or self.reserves.real_tokens is None:
            return None
        return curve.progress_pct(self.reserves.real_tokens, self.initial_real_tokens)

    @property
    def drawdown_pct(self) -> Decimal | None:
        """Queda do preço atual em relação ao pico (0 = no pico)."""
        price = self.price
        if price is None or not self.peak_price:
            return None
        return max((self.peak_price - price) * HUNDRED / self.peak_price, Decimal(0))

    @property
    def pool_sol(self) -> Decimal | None:
        """SOL de fato no pool (só depois da migração)."""
        if self.phase is not Phase.POOL or self.reserves is None:
            return None
        return lamports_to_sol(self.reserves.sol)

    def minutes_since_migration(self, now: datetime) -> Decimal | None:
        if self.migrated_at is None:
            return None
        return Decimal(int((now - self.migrated_at).total_seconds())) / 60

    def _bars_since(self, now: datetime, minutes: int) -> list[Bar]:
        first = int(now.timestamp()) // 60 - minutes + 1
        return [bar for bar in self.bars if bar.minute >= first]

    def drawdown_from_high_pct(self, now: datetime, minutes: int) -> Decimal | None:
        """Queda do preço atual desde a máxima dos últimos `minutes` (barras do pool)."""
        bars, price = self._bars_since(now, minutes), self.price
        if not bars or price is None:
            return None
        high = max(bar.high for bar in bars)
        return max((high - price) * HUNDRED / high, Decimal(0)) if high > 0 else None

    def rebound_pct(self, now: datetime, minutes: int) -> Decimal | None:
        """Alta do preço atual sobre a mínima dos últimos `minutes` (barras do pool)."""
        bars, price = self._bars_since(now, minutes), self.price
        if not bars or price is None:
            return None
        low = min(bar.low for bar in bars)
        return (price / low - 1) * HUNDRED if low > 0 else None

    def window_volume_sol(self, now: datetime, seconds: int) -> Decimal:
        start = now - timedelta(seconds=seconds)
        return lamports_to_sol(sum(p.lamports for p in self.history if p.at >= start))

    @property
    def holders(self) -> int:
        return sum(1 for amount in self.balances.values() if amount > 0)

    def top10_pct(self) -> Decimal:
        top = heapq.nlargest(TOP_HOLDERS, self.balances.values())
        return Decimal(sum(a for a in top if a > 0)) * HUNDRED / Decimal(self.total_supply)

    def dev_pct(self) -> Decimal | None:
        if self.creator is None:
            return None
        held = max(self.balances.get(self.creator, 0), 0)
        return Decimal(held) * HUNDRED / Decimal(self.total_supply)

    def age(self, now: datetime) -> timedelta | None:
        return now - self.created_at if self.created_at else None

    def window(self, now: datetime, seconds: int) -> tuple[Decimal | None, int, int]:
        """(variação % do preço, compras, vendas) nos últimos `seconds`."""
        start = now - timedelta(seconds=seconds)
        base: Decimal | None = None
        buys = sells = 0
        for point in self.history:
            if point.at < start:
                base = point.price  # último preço antes da janela
                continue
            if base is None:
                base = point.price
            if point.is_buy:
                buys += 1
            else:
                sells += 1
        current = self.price
        if base is None or current is None or base <= 0:
            return None, buys, sells
        return (current / base - 1) * HUNDRED, buys, sells

    @property
    def tradable(self) -> bool:
        return self.phase is not Phase.MIGRATING and self.reserves is not None


@dataclass(frozen=True, slots=True)
class MarketStats:
    creations_per_min: Decimal
    migrations_per_min: Decimal
    volume_sol_per_min: Decimal
    reached_pct: Decimal | None  # % dos tokens de 5 a 30 min que chegaram ao mcap mínimo


class Ledger:
    def __init__(self, config: TrackingConfig) -> None:
        self._config = config
        self.tokens: dict[str, TokenState] = {}
        self._pools: dict[str, str] = {}  # pool -> mint
        self._ignored: set[str] = set()  # quote diferente de SOL
        # Tokens com posição: acompanhados mesmo sem ter sido vistos desde a criação
        # (ex.: posição restaurada depois de reiniciar). Os outros tokens antigos são
        # ignorados, para não encher a memória com o mercado inteiro.
        self.watched: set[str] = set()
        # Termômetro de mercado (todo o pump.fun, não só os tokens acompanhados).
        self._creations: deque[datetime] = deque()
        self._migrations: deque[datetime] = deque()
        self._volume: deque[tuple[datetime, int]] = deque()
        self._new_tokens: dict[str, tuple[datetime, Decimal]] = {}  # mint -> criação, pico
        self.narrative = NarrativeTracker(timedelta(minutes=config.narrative_window_minutes))
        # Carteiras vencedoras (ADR 0030): só os tokens vistos desde a criação.
        self.smart = WalletBook(config.smart_money)

    def reconfigure(self, config: TrackingConfig) -> None:
        self._config = config
        self.narrative.window = timedelta(minutes=config.narrative_window_minutes)
        self.smart.config = config.smart_money

    def apply(self, event: Event, now: datetime) -> TokenState | None:
        """Aplica um evento; devolve o token afetado (ou `None` se ignorado)."""
        if isinstance(event, CurveCreate):
            if event.sol_quote:
                self._creations.append(now)
                self._new_tokens[event.mint] = (now, Decimal(0))
                self.narrative.add(now, event.mint, event.symbol[:20], event.name[:40])
            return self._create(event, now)
        if isinstance(event, CurveTrade):
            if event.sol_quote:
                self._volume.append((now, event.sol_amount))
            return self._trade(event, now)
        if isinstance(event, CurveComplete):
            token = self.tokens.get(event.mint)
            if token is not None:
                token.phase = Phase.MIGRATING
            return token
        if isinstance(event, Migration):
            self._migrations.append(now)
            token = self.tokens.get(event.mint)
            if token is not None:
                token.pool = event.pool
                token.migrated_at = now
                token.history.clear()
                token.peak_price = None
                self._pools[event.pool] = event.mint
            return token
        return self._pool_trade(event, now)

    def _create(self, event: CurveCreate, now: datetime) -> TokenState | None:
        if not event.sol_quote:
            self._ignored.add(event.mint)
            return None
        token = self.tokens.get(event.mint)
        if token is None:
            token = TokenState(mint=event.mint, seen_from_creation=True, first_seen_at=now)
            self.tokens[event.mint] = token
        token.created_at = datetime.fromtimestamp(event.timestamp, UTC)
        token.symbol = event.symbol[:20]
        token.name = event.name[:40]
        token.uri = event.uri[:1024]
        token.creator = event.creator
        token.total_supply = event.token_total_supply or curve.DEFAULT_TOTAL_SUPPLY
        token.initial_real_tokens = event.real_token_reserves or curve.DEFAULT_INITIAL_REAL_TOKENS
        if token.reserves is None:
            token.reserves = curve.Reserves(
                sol=event.virtual_sol_reserves,
                tokens=event.virtual_token_reserves,
                real_sol=0,
                real_tokens=event.real_token_reserves,
            )
        return token

    def _trade(self, event: CurveTrade, now: datetime) -> TokenState | None:
        if not event.sol_quote or event.mint in self._ignored:
            return None
        if event.virtual_sol_reserves <= 0 or event.virtual_token_reserves <= 0:
            return None
        token = self.tokens.get(event.mint)
        if token is None:
            if event.mint not in self.watched:
                return None
            token = TokenState(mint=event.mint, seen_from_creation=False, first_seen_at=now)
            self.tokens[event.mint] = token
        if token.creator is None:
            token.creator = event.creator
        # Eventos fora de ordem não voltam o preço; os volumes contam do mesmo jeito.
        if event.timestamp >= token.last_chain_timestamp:
            token.last_chain_timestamp = event.timestamp
            token.reserves = curve.Reserves(
                sol=event.virtual_sol_reserves,
                tokens=event.virtual_token_reserves,
                real_sol=event.real_sol_reserves,
                real_tokens=event.real_token_reserves,
            )
            token.fee_bps = event.fee_bps + event.creator_fee_bps
        token.volume_lamports += event.sol_amount
        token.fees_lamports += event.fee + event.creator_fee
        token.trades += 1
        delta = event.token_amount if event.is_buy else -event.token_amount
        token.balances[event.user] = token.balances.get(event.user, 0) + delta
        token.last_trade_at = now
        self._record(token, now, is_buy=event.is_buy, lamports=event.sol_amount)
        if token.seen_from_creation:
            self.smart.on_trade(
                mint=token.mint,
                wallet=event.user,
                is_buy=event.is_buy,
                lamports=event.sol_amount,
                tokens=event.token_amount,
                at=now,
            )
        return token

    def add_pool(self, pool: str, mint: str) -> None:
        """Pool conhecido de antes (posição restaurada)."""
        self._pools[pool] = mint
        token = self.tokens.get(mint)
        if token is not None:
            token.pool = pool

    def _pool_trade(self, event: PoolTrade, now: datetime) -> TokenState | None:
        mint = self._pools.get(event.pool)
        if mint is None:
            return None
        token = self.tokens.get(mint)
        if token is None:
            token = TokenState(
                mint=mint, seen_from_creation=False, first_seen_at=now, pool=event.pool
            )
            self.tokens[mint] = token
        token.phase = Phase.POOL
        token.reserves = curve.Reserves(sol=event.quote_reserves, tokens=event.base_reserves)
        token.fee_bps = event.fee_bps
        token.volume_lamports += event.quote_amount
        token.trades += 1
        delta = event.base_amount if event.is_buy else -event.base_amount
        token.balances[event.user] = token.balances.get(event.user, 0) + delta
        token.last_trade_at = now
        self._record(token, now, is_buy=event.is_buy, lamports=event.quote_amount)
        if token.seen_from_creation:
            self.smart.on_trade(
                mint=mint,
                wallet=event.user,
                is_buy=event.is_buy,
                lamports=event.quote_amount,
                tokens=event.base_amount,
                at=now,
            )
        return token

    def _record(self, token: TokenState, now: datetime, *, is_buy: bool, lamports: int = 0) -> None:
        price = token.price
        if price is None:
            return
        if token.peak_price is None or price > token.peak_price:
            token.peak_price = price
        new = self._new_tokens.get(token.mint)
        if new is not None and token.market_cap_sol is not None and token.market_cap_sol > new[1]:
            self._new_tokens[token.mint] = (new[0], token.market_cap_sol)
        token.history.append(PricePoint(now, price, is_buy, lamports))
        if token.phase is Phase.POOL:
            minute = int(now.timestamp()) // 60
            last = token.bars[-1] if token.bars else None
            if last is not None and last.minute == minute:
                last.high, last.low = max(last.high, price), min(last.low, price)
            else:
                token.bars.append(Bar(minute, price, price))
        horizon = now - timedelta(minutes=self._config.history_minutes)
        # Mantém um ponto antes do horizonte como base da variação.
        while len(token.history) > 1 and token.history[1].at < horizon:
            token.history.popleft()

    def market(self, now: datetime, sol_usd: Decimal | None, reached_usd: Decimal) -> MarketStats:
        """Termômetro do pump.fun inteiro na janela `market_window_minutes`."""
        minutes = self._config.market_window_minutes
        start = now - timedelta(minutes=minutes)
        for times in (self._creations, self._migrations):
            while times and times[0] < start:
                times.popleft()
        while self._volume and self._volume[0][0] < start:
            self._volume.popleft()
        for mint in [m for m, (at, _) in self._new_tokens.items() if now - at > REACHED_MAX_AGE]:
            del self._new_tokens[mint]
        reached: Decimal | None = None
        if sol_usd:
            cohort = [peak for at, peak in self._new_tokens.values() if now - at >= REACHED_MIN_AGE]
            if cohort:
                hits = sum(1 for peak in cohort if peak * sol_usd >= reached_usd)
                reached = Decimal(hits) * HUNDRED / len(cohort)
        per_minute = Decimal(minutes)
        return MarketStats(
            creations_per_min=Decimal(len(self._creations)) / per_minute,
            migrations_per_min=Decimal(len(self._migrations)) / per_minute,
            volume_sol_per_min=lamports_to_sol(sum(v for _, v in self._volume)) / per_minute,
            reached_pct=reached,
        )

    def expire(self, now: datetime, keep: set[str]) -> int:
        """Remove tokens velhos ou parados que não têm posição. Devolve quantos saíram."""
        max_age = timedelta(minutes=self._config.max_token_age_minutes)
        stale = timedelta(minutes=self._config.stale_minutes)
        gone = [
            mint
            for mint, token in self.tokens.items()
            if mint not in keep
            and (
                now - token.first_seen_at > max_age
                or now - (token.last_trade_at or token.first_seen_at) > stale
            )
        ]
        for mint in gone:
            token = self.tokens.pop(mint)
            self.smart.drop_mint(mint, token.price, now)
            if token.pool:
                self._pools.pop(token.pool, None)
        if len(self._ignored) > 100_000:
            self._ignored.clear()
        return len(gone)

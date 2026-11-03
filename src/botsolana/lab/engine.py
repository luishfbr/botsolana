"""Motor do laboratório: eventos on-chain → ledger → estratégias → carteiras (ADR 0025).

A cada evento de um token:
1. atualiza o estado do token no ledger;
2. executa as ordens desse token cujo atraso já passou, com as reservas deste evento
   (latência simulada, sem olhar o futuro);
3. confere as saídas das posições nesse token;
4. confere a entrada das estratégias: as da aba soon em trades na curva, as da aba
   migrated em trades no pool.

Aba migrated: quando um token visto desde a criação migra, o pool dele é assinado e
acompanhado por `tracking.migrated_watch_minutes`, mesmo sem posição. O pool que chega
a `tracking.deep_pool_min_sol` nessa janela vira "pool fundo" e continua acompanhado até
`tracking.deep_pool_watch_hours` depois da migração (ADR 0030).

O `tick` (1 s) cobre o que não depende de evento: ordens vencidas sem trade novo,
saída por tempo ou por falta de trades, limpeza da memória e assinatura dos pools.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal

from botsolana.core.clock import BRASILIA
from botsolana.core.logging import get_logger
from botsolana.core.money import lamports_to_sol, sol_to_lamports
from botsolana.lab import curve
from botsolana.lab.chain.pumpfun import CurveTrade, Event, Migration, PoolTrade, events_from_logs
from botsolana.lab.config import ExitRules, LabConfig, StrategyConfig
from botsolana.lab.ledger import Ledger, Phase, TokenState
from botsolana.lab.paths import PricePath
from botsolana.lab.store import Fill, LabStore
from botsolana.lab.strategies import (
    Tab,
    entry_blockers,
    entry_snapshot,
    exit_decision,
)
from botsolana.lab.wallet import Position, Wallet, name_key
from botsolana.paper.costs import buy_costs, sell_costs, total_sol

log = get_logger(__name__)

ONE = Decimal(1)
ZERO = Decimal(0)
HUNDRED = Decimal(100)
TOKEN_UNIT = Decimal(10**curve.TOKEN_DECIMALS)
# Venda pendente num token que migrou e cujo pool não mostrou trade: depois disso,
# executa com as últimas reservas da curva (marcado no motivo).
MIGRATION_FALLBACK = timedelta(minutes=2)
# Termômetro: resultado dos últimos N trades fechados da estratégia de referência.
RECENT_TRADES = 20

Notify = Callable[[str], None]


@dataclass(slots=True)
class Order:
    strategy: str
    mint: str
    side: str  # "buy" | "sell"
    due_at: datetime
    created_at: datetime
    reason: str
    fraction: Decimal = ONE
    rules: ExitRules | None = None  # compra: regras de saída no momento da decisão
    phase: Phase = Phase.CURVE  # compra: onde ela precisa executar (curva ou pool)
    metrics: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Stats:
    events: int = 0
    decode_errors: int = 0
    lag_seconds: int | None = None  # relógio local - timestamp do último bloco visto
    entries: int = 0
    exits: int = 0


class LabEngine:
    def __init__(
        self,
        config: LabConfig,
        store: LabStore,
        *,
        now: Callable[[], datetime],
        notify: Notify = print,
    ) -> None:
        self.config = config
        self._store = store
        self._now = now
        self._notify = notify
        self.ledger = Ledger(config.tracking)
        self.wallets: dict[str, Wallet] = store.load_wallets(config.wallet)
        self.sol_usd: Decimal | None = None
        self.stats = Stats()
        self._orders: dict[tuple[str, str], Order] = {}  # (estratégia, mint)
        self._subscribe: set[str] = set()  # pools a assinar no próximo tick
        self._unsubscribe: set[str] = set()
        self._paths: dict[int, PricePath] = {}  # por id da posição
        self._migrated: dict[str, datetime] = {}  # mint -> migração (aba migrated)
        self._deep: set[str] = set()  # pools fundos, acompanhados por mais tempo (ADR 0030)
        self._recent: dict[str, deque[Decimal]] = {}  # estratégia -> P&L % dos últimos
        # Metadata (links sociais): pedidos para o `metadata_loop` e respostas já vindas.
        self._metadata_wanted: dict[str, str] = {}  # mint -> uri
        self._social: dict[str, dict[str, str]] = {}  # mint -> campos
        self._dex_wanted: set[str] = set()  # pedidos para o `dex_loop` (ADR 0029)
        self._ensure_wallets()
        for name, wallet in self.wallets.items():
            wallet.check_stop(config.stop_below_for(name))
        for position in self._positions():
            self.ledger.watched.add(position.mint)
            if position.pool:
                self.ledger.add_pool(position.pool, position.mint)
                self._subscribe.add(position.pool)

    # ---------------------------------------------------------------- config

    def reconfigure(self, config: LabConfig) -> None:
        """Nova versão do lab.yaml: vale para as próximas entradas."""
        self.config = config
        self.ledger.reconfigure(config.tracking)
        self._ensure_wallets()

    def _ensure_wallets(self) -> None:
        for name in self.config.strategies:
            self.wallets.setdefault(name, Wallet.fresh(name, self.config.wallet))

    def _positions(self) -> list[Position]:
        return [p for w in self.wallets.values() for p in w.open.values()]

    def _positions_on(self, mint: str) -> list[Position]:
        return [w.open[mint] for w in self.wallets.values() if mint in w.open]

    # ---------------------------------------------------------------- eventos

    def on_logs(self, signature: str, logs: list[str]) -> None:
        events, errors = events_from_logs(logs)
        self.stats.decode_errors += errors
        if not events:
            return
        now = self._now()
        for event in events:
            self.on_event(event, now)

    def on_event(self, event: Event, now: datetime) -> None:
        self.stats.events += 1
        token = self.ledger.apply(event, now)
        if token is None:
            return
        if isinstance(event, CurveTrade):
            self.stats.lag_seconds = int(now.timestamp()) - event.timestamp
        self._on_token(token, event, now)

    def _on_token(self, token: TokenState, event: Event, now: datetime) -> None:
        if isinstance(event, Migration):
            if token.seen_from_creation and self._has_tab("migrated"):
                self._migrated[token.mint] = now
                self._subscribe.add(event.pool)
                self._unsubscribe.discard(event.pool)
            for position in self._positions_on(token.mint):
                position.pool = event.pool
                self._store.set_pool(position)
                self._subscribe.add(event.pool)
        self._execute_due(token, now)
        for path in self._paths.values():
            if path.mint == token.mint:
                path.update(now, token.price)
        for position in self._positions_on(token.mint):
            self._check_exit(position, token, now)
        if isinstance(event, CurveTrade):
            self._check_entries(token, now, "soon")
        elif isinstance(event, PoolTrade) and token.mint in self._migrated:
            self._mark_deep(token, now)
            self._check_entries(token, now, "migrated")

    # ---------------------------------------------------------------- entradas

    def _has_tab(self, tab: Tab) -> bool:
        return any(s.enabled and s.tab == tab for s in self.config.strategies.values())

    def _check_entries(self, token: TokenState, now: datetime, tab: Tab) -> None:
        phase = Phase.CURVE if tab == "soon" else Phase.POOL
        if not token.seen_from_creation or token.phase is not phase:
            return
        wallet_config = self.config.wallet
        needed = wallet_config.trade_size_sol + total_sol(
            buy_costs(wallet_config.trade_size_sol, self.config.execution.costs)
        )
        today = now.astimezone(BRASILIA).date()
        for name, strategy in self.config.strategies.items():
            if not strategy.enabled or strategy.tab != tab or "pumpfun" not in strategy.launchpads:
                continue
            if (name, token.mint) in self._orders:
                continue
            wallet = self.wallets[name]
            if wallet.blockers(token.mint, needed, wallet_config):
                continue
            if strategy.max_entries_per_name is not None and (
                self._buying_name(name, token.symbol)
                or wallet.name_blocker(
                    token.symbol, today, strategy.max_entries_per_name, strategy.name_reentry_after
                )
            ):
                continue
            if entry_blockers(
                token,
                strategy.entry,
                now,
                self.sol_usd,
                tab,
                smart_wallets=lambda: self.ledger.smart.winners_bought(token.mint, now),
            ):
                continue
            self._place_buy(name, strategy, token, now, phase)

    def _buying_name(self, strategy: str, symbol: str) -> bool:
        """Há compra pendente de outro token com o mesmo nome (cópias saem juntas)."""
        key = name_key(symbol)
        if key is None:
            return False
        for (name, mint), order in self._orders.items():
            pending = self.ledger.tokens.get(mint)
            if name != strategy or order.side != "buy" or pending is None:
                continue
            if name_key(pending.symbol) == key:
                return True
        return False

    def _place_buy(
        self, name: str, strategy: StrategyConfig, token: TokenState, now: datetime, phase: Phase
    ) -> None:
        metrics = (
            entry_snapshot(token, now, self.sol_usd)
            | self.market_snapshot(now)
            | self.ledger.narrative.snapshot(token.mint, token.symbol, token.name, now)
            | self.ledger.smart.snapshot(token.mint, now)
        )
        self._orders[(name, token.mint)] = Order(
            strategy=name,
            mint=token.mint,
            side="buy",
            due_at=now + timedelta(milliseconds=self.config.delay_ms_for(name)),
            created_at=now,
            reason="sinal",
            rules=strategy.exit,
            metrics=metrics,
            phase=phase,
        )
        self.ledger.watched.add(token.mint)
        if self.config.metadata is not None and token.mint not in self._social:
            self._metadata_wanted[token.mint] = token.uri
        if self.config.dexscreener is not None and "dex" not in self._social.get(token.mint, {}):
            self._dex_wanted.add(token.mint)
        log.info("lab_entry_signal", strategy=name, mint=token.mint, **metrics)

    # ---------------------------------------------------------------- saídas

    def _check_exit(self, position: Position, token: TokenState, now: datetime) -> None:
        key = (position.strategy, position.mint)
        if key in self._orders or position.closing:
            return
        price = token.price
        if price is None or position.entry_price <= 0:
            return
        # Durante a migração não há trades: a falta de trades não é sinal de saída.
        last = token.last_trade_at or position.opened_at
        since_last = timedelta(0) if token.phase is Phase.MIGRATING else now - last
        net = self.net_pnl_pct(position) if position.rules.take_profit_net_pct else None
        decision = exit_decision(
            rules=position.rules,
            multiple=price / position.entry_price,
            held=now - position.opened_at,
            since_last_trade=since_last,
            partial_done=position.partial_done,
            net_pnl_pct=net,
        )
        if decision is None:
            return
        if decision.fraction >= ONE:
            position.closing = True
        self._orders[key] = Order(
            strategy=position.strategy,
            mint=position.mint,
            side="sell",
            due_at=now + timedelta(milliseconds=self.config.delay_ms_for(position.strategy)),
            created_at=now,
            reason=decision.reason.value,
            fraction=decision.fraction,
        )

    # ---------------------------------------------------------------- execução

    def _execute_due(self, token: TokenState, now: datetime) -> None:
        for key in [k for k in self._orders if k[1] == token.mint]:
            order = self._orders[key]
            if order.due_at > now:
                continue
            if order.side == "buy" and (token.phase is not order.phase or not token.tradable):
                del self._orders[key]  # a curva fechou (ou o pool sumiu) antes da execução
                continue
            fallback = (
                order.side == "sell"
                and not token.tradable
                and now - order.created_at >= MIGRATION_FALLBACK
            )
            if not token.tradable and not fallback:
                continue
            del self._orders[key]
            if order.side == "buy":
                self._buy(order, token, now)
            else:
                self._sell(order, token, now, suffix="_sem_pool" if fallback else "")

    def _buy(self, order: Order, token: TokenState, now: datetime) -> None:
        wallet = self.wallets[order.strategy]
        size = self.config.wallet.trade_size_sol
        costs = total_sol(buy_costs(size, self.config.execution.costs))
        if token.reserves is None or order.rules is None or wallet.cash < size + costs:
            return
        swap = curve.buy(token.reserves, sol_to_lamports(size), token.fee_bps)
        if swap.tokens <= 0:
            return
        entry_price = size / (Decimal(swap.tokens) / TOKEN_UNIT)
        position = Position(
            strategy=order.strategy,
            mint=token.mint,
            symbol=token.symbol,
            opened_at=now,
            tokens_bought=swap.tokens,
            tokens_remaining=swap.tokens,
            cost_sol=size + costs,
            entry_price=entry_price,
            rules=order.rules,
        )
        fill = Fill(
            side="buy",
            at=now,
            sol=size,
            tokens=swap.tokens,
            price=entry_price,
            pool_fee_sol=lamports_to_sol(swap.fee),
            costs_sol=costs,
            reason=order.reason,
        )
        wallet.opened(position)
        metrics = order.metrics | self._social.get(token.mint, {})
        position.id = self._store.open_position(position, fill, metrics)
        path = PricePath(
            position_id=position.id,
            mint=token.mint,
            entry_price=entry_price,
            opened_at=now,
            horizon=timedelta(minutes=self.config.tracking.path_minutes),
        )
        path.update(now, token.price)
        self._paths[position.id] = path
        self.stats.entries += 1
        log.info(
            "lab_buy",
            strategy=order.strategy,
            mint=token.mint,
            sol=str(size),
            tokens=swap.tokens,
            price=str(entry_price),
            latency_ms=int((now - order.created_at).total_seconds() * 1000),
        )
        self._notify(
            f"{_hhmm(now)} [{order.strategy}] COMPRA {token.symbol or token.mint[:6]}"
            f" {size} SOL  mcap {_usd(order.metrics.get('mcap_usd'))}"
            f"  vol {_usd(order.metrics.get('volume_usd'))}"
            f"  holders {order.metrics.get('holders', '?')}"
        )

    def _sell(self, order: Order, token: TokenState, now: datetime, *, suffix: str = "") -> None:
        wallet = self.wallets.get(order.strategy)
        position = wallet.open.get(order.mint) if wallet else None
        if wallet is None or position is None or token.reserves is None:
            return
        closes = order.fraction >= ONE
        tokens = (
            position.tokens_remaining
            if closes
            else int(Decimal(position.tokens_remaining) * order.fraction)
        )
        if tokens <= 0:
            return
        reserves = token.reserves
        if suffix:  # curva já fechada: só as reservas virtuais valem como preço
            reserves = curve.Reserves(sol=reserves.sol, tokens=reserves.tokens)
        elif reserves.real_sol is not None:
            # A compra simulada não entra nas reservas reais do evento, mas na vida real
            # o nosso SOL estaria na curva: sem isto, uma venda depois de um despejo
            # até o piso receberia ~0 em vez de ~o que entrou (ADR 0025).
            own = sol_to_lamports(position.cost_sol - position.proceeds_sol)
            reserves = replace(reserves, real_sol=reserves.real_sol + max(own, 0))
        swap = curve.sell(reserves, tokens, token.fee_bps)
        net = lamports_to_sol(swap.sol)
        costs = total_sol(sell_costs(net, self.config.execution.costs, closes_account=closes))
        price = net / (Decimal(tokens) / TOKEN_UNIT)
        wallet.sold(position, net - costs)
        position.tokens_remaining -= tokens
        if not closes:
            position.partial_done = True
        reason = order.reason + suffix
        fill = Fill(
            side="sell",
            at=now,
            sol=net,
            tokens=tokens,
            price=price,
            pool_fee_sol=lamports_to_sol(swap.fee),
            costs_sol=costs,
            reason=reason,
        )
        self._store.record_sell(position, fill, closed=closes)
        multiple = price / position.entry_price
        log.info(
            "lab_sell",
            strategy=order.strategy,
            mint=order.mint,
            reason=reason,
            sol=str(net),
            tokens=tokens,
            multiple=f"{multiple:.3f}",
            closed=closes,
        )
        label = token.symbol or order.mint[:6]
        if closes:
            wallet.closed_position(position)
            self.stats.exits += 1
            pnl_pct = position.pnl_sol / position.cost_sol * HUNDRED
            recent = self._recent.setdefault(order.strategy, deque(maxlen=RECENT_TRADES))
            recent.append(pnl_pct)
            self._notify(
                f"{_hhmm(now)} [{order.strategy}] VENDA  {label} ({reason})"
                f"  P&L {position.pnl_sol:+.4f} SOL ({pnl_pct:+.1f}%)"
            )
            self._release(order.mint)
            self._check_day_limits(order.strategy, wallet, now)
            if wallet.check_stop(self.config.stop_below_for(order.strategy)):
                log.warning(
                    "lab_wallet_stopped", strategy=order.strategy, equity=str(wallet.equity)
                )
                self._notify(f"{_hhmm(now)} [{order.strategy}] STOP DA CARTEIRA: não entra mais")
        else:
            self._notify(
                f"{_hhmm(now)} [{order.strategy}] PARCIAL {label} ({reason}) {multiple:.2f}x"
            )

    # ---------------------------------------------------------------- metadata

    def take_metadata_requests(self) -> dict[str, str]:
        wanted, self._metadata_wanted = self._metadata_wanted, {}
        return wanted

    def on_metadata(self, mint: str, fields: dict[str, str]) -> None:
        """Resposta da busca: vale para as posições já abertas e as próximas."""
        self._enrich(mint, fields)
        log.info("lab_metadata", mint=mint, **fields)

    def take_dex_requests(self) -> set[str]:
        wanted, self._dex_wanted = self._dex_wanted, set()
        return wanted

    def on_dex(self, mint: str, fields: dict[str, str]) -> None:
        self._enrich(mint, fields)
        log.info("lab_dex", mint=mint, **fields)

    def _enrich(self, mint: str, fields: dict[str, str]) -> None:
        """Campos que chegam depois do sinal (metadata, DexScreener) vão para o token."""
        if len(self._social) > 10_000:
            self._social.clear()
        self._social.setdefault(mint, {}).update(fields)
        self._store.merge_metrics(mint, fields)

    # ---------------------------------------------------------------- termômetro

    def market_snapshot(self, now: datetime) -> dict[str, str]:
        """Termômetro do mercado no momento, gravado em cada entrada (ADR 0027)."""
        tracking = self.config.tracking
        stats = self.ledger.market(now, self.sol_usd, tracking.market_reached_usd)
        values: dict[str, Decimal | int | None] = {
            "mercado_criacoes_min": stats.creations_per_min,
            "mercado_migracoes_min": stats.migrations_per_min,
            "mercado_volume_sol_min": stats.volume_sol_per_min,
            "mercado_pct_chegam_mcap": stats.reached_pct,
        }
        recent = self._recent.get(tracking.market_reference_strategy or "")
        if recent:
            values["mercado_ref_n"] = len(recent)
            values["mercado_ref_media_pct"] = sum(recent, ZERO) / len(recent)
            values["mercado_ref_acerto_pct"] = (
                Decimal(sum(1 for p in recent if p > 0)) * HUNDRED / len(recent)
            )
        return {
            k: (f"{v:.4f}" if isinstance(v, Decimal) else str(v))
            for k, v in values.items()
            if v is not None
        }

    # ---------------------------------------------------------------- limites do dia

    def marked_equity(self, wallet: Wallet) -> Decimal:
        return wallet.cash + sum((self.mark_value(p) for p in wallet.open.values()), ZERO)

    def _check_day_limits(self, name: str, wallet: Wallet, now: datetime) -> None:
        strategy = self.config.strategies.get(name)
        if strategy is None:
            return
        stop, target = strategy.daily_stop_loss_pct, strategy.daily_take_profit_pct
        if stop is None and target is None:
            return
        marked = self.marked_equity(wallet)
        reason = wallet.check_day_limits(marked, stop, target)
        if reason is None:
            return
        result = wallet.day_pnl_pct(marked)
        log.warning("lab_day_limit", strategy=name, reason=reason, day_pct=f"{result:.2f}")
        label = "STOP DO DIA" if reason == "stop_do_dia" else "ALVO DO DIA"
        self._notify(f"{_hhmm(now)} [{name}] {label} ({result:+.1f}%): sem entradas até 00:00")

    def _roll_days(self, now: datetime) -> None:
        today = now.astimezone(BRASILIA).date()
        for name, wallet in self.wallets.items():
            if wallet.roll_day(today, self.marked_equity(wallet)):
                log.info("lab_day_started", strategy=name, equity=str(wallet.day_start_equity))
            self._check_day_limits(name, wallet, now)

    def _release(self, mint: str) -> None:
        """Sem posições nem ordens no token: deixa de acompanhar o pool."""
        if (
            mint in self._migrated
            or self._positions_on(mint)
            or any(k[1] == mint for k in self._orders)
            or any(p.mint == mint for p in self._paths.values())
        ):
            return
        self.ledger.watched.discard(mint)
        token = self.ledger.tokens.get(mint)
        if token is not None and token.pool:
            self._unsubscribe.add(token.pool)
            self._subscribe.discard(token.pool)

    # ---------------------------------------------------------------- tick

    def tick(self) -> tuple[set[str], set[str]]:
        """Trabalho periódico. Devolve os pools a assinar e a deixar de assinar."""
        now = self._now()
        self._roll_days(now)
        for mint in {k[1] for k in self._orders}:
            token = self.ledger.tokens.get(mint)
            if token is None:
                for key in [k for k in self._orders if k[1] == mint]:
                    del self._orders[key]
                continue
            self._execute_due(token, now)
        for position in self._positions():
            token = self.ledger.tokens.get(position.mint)
            if token is not None:
                self._check_exit(position, token, now)
        watch = timedelta(minutes=self.config.tracking.migrated_watch_minutes)
        for mint in [m for m, at in self._migrated.items() if now - at > watch]:
            if self._keep_deep(mint, now):
                continue
            del self._migrated[mint]
            self._deep.discard(mint)
            self._release(mint)
        for position_id in [i for i, p in self._paths.items() if p.done(now)]:
            path = self._paths.pop(position_id)
            self._store.record_path(path)
            self._release(path.mint)
        keep = (
            {p.mint for p in self._positions()}
            | {k[1] for k in self._orders}
            | {p.mint for p in self._paths.values()}
            | set(self._migrated)
        )
        self.ledger.expire(now, keep)
        subscribe, unsubscribe = self._subscribe, self._unsubscribe
        self._subscribe, self._unsubscribe = set(), set()
        return subscribe, unsubscribe

    # ---------------------------------------------------------------- pools fundos

    @property
    def deep_pools(self) -> int:
        return len(self._deep)

    def _mark_deep(self, token: TokenState, now: datetime) -> None:
        """Na janela da aba migrated, o pool que chega ao mínimo vira pool fundo."""
        tracking = self.config.tracking
        if tracking.deep_pool_min_sol is None or token.mint in self._deep:
            return
        pool_sol = token.pool_sol
        if pool_sol is None or pool_sol < tracking.deep_pool_min_sol:
            return
        migrated_at = self._migrated.get(token.mint)
        window = timedelta(minutes=tracking.migrated_watch_minutes)
        if migrated_at is None or now - migrated_at > window:
            return
        if len(self._deep) >= tracking.deep_pool_max:
            return
        self._deep.add(token.mint)
        log.info("lab_deep_pool", mint=token.mint, pool_sol=f"{pool_sol:.2f}")

    def _keep_deep(self, mint: str, now: datetime) -> bool:
        """Pool fundo: segue acompanhado até o fim da janela longa, se ainda negocia."""
        if mint not in self._deep:
            return False
        tracking = self.config.tracking
        token = self.ledger.tokens.get(mint)
        migrated_at = self._migrated[mint]
        if token is None or now - migrated_at > timedelta(hours=tracking.deep_pool_watch_hours):
            return False
        last = token.last_trade_at or migrated_at
        return now - last <= timedelta(minutes=tracking.stale_minutes)

    # ---------------------------------------------------------------- resumo

    def net_pnl_pct(self, position: Position) -> Decimal:
        """Resultado % se a posição fosse vendida inteira agora, com taxas e custos."""
        value = self.mark_value(position)
        costs = total_sol(sell_costs(value, self.config.execution.costs, closes_account=True))
        return (position.proceeds_sol + value - costs) / position.cost_sol * HUNDRED - HUNDRED

    def mark_value(self, position: Position) -> Decimal:
        """Quanto a posição renderia vendida agora (sem custos)."""
        token = self.ledger.tokens.get(position.mint)
        if token is None or token.reserves is None or position.tokens_remaining <= 0:
            return position.cost_sol - position.proceeds_sol
        swap = curve.sell(token.reserves, position.tokens_remaining, token.fee_bps)
        return lamports_to_sol(swap.sol)


def _usd(value: str | None) -> str:
    if value is None:
        return "?"
    amount = Decimal(value)
    return f"${amount / 1000:.1f}k" if amount >= 1000 else f"${amount:.0f}"


def _hhmm(moment: datetime) -> str:
    return moment.astimezone(BRASILIA).strftime("%H:%M:%S")

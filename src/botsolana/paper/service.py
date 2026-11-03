"""Laço do paper trading (RF3; ADR 0021 a ADR 0024).

A cada ciclo:
1. lê a cotação SOL/BRL do momento e garante o evento inicial da banca;
2. cota a venda de cada posição aberta e aplica as regras de saída;
3. procura primeiras aprovações recentes do screener e aplica o sinal e as regras de
   entrada; com o stop da banca registrado, não entra mais.

Cada decisão vai para o log com o motivo. Falha de rede ou do Jupiter não para o
laço: a posição é checada de novo no ciclo seguinte. "Sem rota" conta para a venda
impossível (RF3.4; ADR 0023).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError

from botsolana.core.config import AppConfig
from botsolana.core.enums import ExitReason, FillSide
from botsolana.core.logging import get_logger
from botsolana.core.money import LAMPORTS_PER_SOL, brl_to_sol, sol_to_lamports
from botsolana.core.solana import WSOL_MINT
from botsolana.paper.costs import buy_costs, sell_costs, total_sol
from botsolana.paper.repository import Approval, Fill, OpenPosition, PaperRepository
from botsolana.paper.rules import (
    BankrollState,
    ExitDecision,
    MarketCheck,
    Position,
    bankroll_stop_hit,
    entry_blockers,
    exit_decision,
    trade_size_sol,
    trading_day_start,
)
from botsolana.paper.signals import EntrySignal
from botsolana.providers.base import ExchangeRateSource, QuoteSource, SwapQuote
from botsolana.providers.http import ProviderError, ProviderResponseError
from botsolana.screener.rules import screener_version

log = get_logger(__name__)

Sleep = Callable[[float], Awaitable[None]]


def raw_amount(tokens: Decimal, decimals: int) -> int:
    """Quantidade em unidades brutas (trunca: nunca vende mais do que tem)."""
    return int(tokens.scaleb(decimals))


def ui_amount(raw: int, decimals: int) -> Decimal:
    return Decimal(raw).scaleb(-decimals)


def _sol(lamports: int) -> Decimal:
    return Decimal(lamports) / LAMPORTS_PER_SOL


def _route(quote: SwapQuote) -> dict[str, object]:
    return {"router": quote.router, "fee_bps": quote.fee_bps, "legs": list(quote.route)}


class PaperTrader:
    def __init__(
        self,
        repository: PaperRepository,
        quotes: QuoteSource,
        rates: ExchangeRateSource,
        config: AppConfig,
        signal: EntrySignal,
        *,
        clock_now: Callable[[], datetime],
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._repo = repository
        self._quotes = quotes
        self._rates = rates
        self._config = config
        self._signal = signal
        self._now = clock_now
        self._sleep = sleep
        self._version = screener_version(config.screener)
        self._no_route: dict[int, int] = {}  # cotações seguidas sem rota, por posição
        self._decided: set[int] = set()  # aprovações já decididas (entrou ou bloqueou)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except (SQLAlchemyError, OSError) as exc:
                # Tenta de novo no próximo ciclo; o batimento mostra se o serviço está vivo.
                log.warning("paper_tick_failed", error=type(exc).__name__)
            await self._sleep(self._config.paper.tick_seconds)

    async def tick(self) -> None:
        try:
            rate = await self._rates.sol_brl()
        except ProviderError as exc:
            log.warning("paper_rate_unavailable", error=str(exc))
            return
        if await self._repo.balance() is None:
            capital = brl_to_sol(self._config.bankroll.trading_capital_brl, rate)
            await self._repo.record_initial(self._now(), capital, rate)
            log.info("paper_bankroll_started", sol=str(capital), rate=str(rate))
        for position in await self._repo.open_positions():
            await self._check_exit(position, rate)
        await self._check_entries(rate)

    # ---------------------------------------------------------------- saídas

    async def _check_exit(self, position: OpenPosition, rate: Decimal) -> None:
        raw = raw_amount(position.remaining_tokens, position.decimals)
        if raw <= 0:
            log.error("paper_position_without_tokens", trade_id=position.trade_id)
            return
        quote: SwapQuote | None
        try:
            quote = await self._quotes.quote(position.mint, WSOL_MINT, raw)
            self._no_route.pop(position.trade_id, None)
        except ProviderResponseError as exc:
            quote = None
            self._no_route[position.trade_id] = self._no_route.get(position.trade_id, 0) + 1
            log.warning("paper_no_route", trade_id=position.trade_id, error=str(exc))
        except ProviderError as exc:
            log.warning("paper_quote_unavailable", trade_id=position.trade_id, error=str(exc))
            return

        now = self._now()
        exit_config = self._config.exit
        window = timedelta(minutes=exit_config.emergency_liquidity_window_minutes)
        market = await self._repo.market(position.mint, now, window)
        sell_price = None if quote is None else _sol(quote.out_amount) / position.remaining_tokens
        decision = exit_decision(
            Position(position.entry_price_sol, position.opened_at, position.partial_taken),
            MarketCheck(
                sell_price_sol=sell_price,
                no_route_streak=self._no_route.get(position.trade_id, 0),
                pool_sol_now=market.pool_sol_now,
                pool_sol_recent_max=market.pool_sol_recent_max,
                authority_active=market.authority_active,
            ),
            now,
            exit_config,
        )
        if decision is not None:
            await self._sell(position, decision, quote, rate)

    async def _sell(
        self,
        position: OpenPosition,
        decision: ExitDecision,
        quote: SwapQuote | None,
        rate: Decimal,
    ) -> None:
        now = self._now()
        if decision.reason is ExitReason.SELL_FAILED or quote is None:
            # RF3.4: perda total; a conta não fecha, então o aluguel não volta.
            fill = Fill(
                FillSide.SELL,
                now,
                ExitReason.SELL_FAILED,
                position.remaining_tokens,
                Decimal(0),
                Decimal(0),
                None,
                None,
            )
            await self._repo.add_sell(
                position.trade_id,
                fill=fill,
                costs=(),
                rate=rate,
                closes_with=ExitReason.SELL_FAILED,
            )
            self._no_route.pop(position.trade_id, None)
            log.info(
                "paper_exit",
                trade_id=position.trade_id,
                mint=position.mint,
                reason=ExitReason.SELL_FAILED.value,
                sol_out="0",
            )
            return

        closes = decision.fraction >= 1
        tokens = position.remaining_tokens
        if not closes:
            raw = raw_amount(tokens * decision.fraction, position.decimals)
            tokens = ui_amount(raw, position.decimals)
            try:
                quote = await self._quotes.quote(position.mint, WSOL_MINT, raw)
            except ProviderError as exc:
                log.warning(
                    "paper_partial_quote_failed", trade_id=position.trade_id, error=str(exc)
                )
                return
        sol_out = _sol(quote.out_amount)
        fill = Fill(
            FillSide.SELL,
            now,
            decision.reason,
            tokens,
            sol_out,
            sol_out / tokens,
            quote.price_impact_pct,
            _route(quote),
        )
        costs = sell_costs(sol_out, self._config.costs, closes_account=closes)
        await self._repo.add_sell(
            position.trade_id,
            fill=fill,
            costs=costs,
            rate=rate,
            closes_with=decision.reason if closes else None,
        )
        if closes:
            self._no_route.pop(position.trade_id, None)
        log.info(
            "paper_exit",
            trade_id=position.trade_id,
            mint=position.mint,
            reason=decision.reason.value,
            fraction=str(decision.fraction),
            sol_out=str(sol_out),
            entry_price=str(position.entry_price_sol),
            exit_price=str(fill.price_sol),
        )

    # ---------------------------------------------------------------- entradas

    async def _state(self, rate: Decimal) -> BankrollState:
        balance = await self._repo.balance() or Decimal(0)
        positions = await self._repo.open_positions()
        day = await self._repo.day_stats(trading_day_start(self._now(), self._config.bankroll))
        return BankrollState(
            free_sol=balance,
            open_cost_sol=sum((p.open_cost_sol for p in positions), Decimal(0)),
            open_positions=len(positions),
            trades_today=day.trades_opened,
            realized_today_brl=day.realized_brl,
            stopped=await self._repo.stopped(),
        )

    async def _check_entries(self, rate: Decimal) -> None:
        state = await self._state(rate)
        bankroll = self._config.bankroll
        if not state.stopped and bankroll_stop_hit(state, bankroll, rate):
            capital = state.free_sol + state.open_cost_sol
            await self._repo.record_stop(
                self._now(),
                rate,
                f"capital de {capital} SOL abaixo de R$ {bankroll.stop_below_brl}",
            )
            log.warning("paper_bankroll_stop", capital_sol=str(capital), rate=str(rate))
            return
        if state.stopped:
            return
        max_age = timedelta(seconds=self._config.paper.max_approval_age_seconds)
        for approval in await self._repo.new_approvals(self._now(), max_age, self._version):
            if approval.screener_result_id not in self._decided:
                await self._consider(approval, rate)

    async def _consider(self, approval: Approval, rate: Decimal) -> None:
        if not await self._signal.accepts(approval):
            self._decided.add(approval.screener_result_id)
            log.info("paper_signal_rejected", mint=approval.mint, signal=self._signal.name)
            return
        sol_in = trade_size_sol(self._config.bankroll, rate)
        costs = buy_costs(sol_in, self._config.costs)
        state = await self._state(rate)
        needed = sol_in + total_sol(costs)

        def blockers_for(impact: Decimal | None) -> tuple[str, ...]:
            return entry_blockers(
                state,
                bankroll=self._config.bankroll,
                entry=self._config.entry,
                sol_brl_rate=rate,
                needed_sol=needed,
                has_open_position=False,  # a consulta só traz tokens nunca operados
                price_impact_pct=impact,
            )

        # Limites da banca antes de gastar uma cotação.
        blockers = blockers_for(Decimal(0))
        quote: SwapQuote | None = None
        if not blockers:
            try:
                quote = await self._quotes.quote(WSOL_MINT, approval.mint, sol_to_lamports(sol_in))
            except ProviderResponseError as exc:
                log.warning("paper_entry_no_route", mint=approval.mint, error=str(exc))
            except ProviderError as exc:
                log.warning("paper_entry_quote_unavailable", mint=approval.mint, error=str(exc))
                return  # tenta de novo no próximo ciclo, se a aprovação ainda for recente
            impact = None if quote is None else quote.price_impact_pct
            blockers = blockers_for(impact)
        self._decided.add(approval.screener_result_id)
        if blockers or quote is None:
            log.info("paper_entry_blocked", mint=approval.mint, reasons=list(blockers))
            return

        tokens = ui_amount(quote.out_amount, approval.decimals)
        fill = Fill(
            FillSide.BUY,
            self._now(),
            None,
            tokens,
            sol_in,
            sol_in / tokens,
            quote.price_impact_pct,
            _route(quote),
        )
        trade_id = await self._repo.open_trade(
            mint=approval.mint,
            screener_result_id=approval.screener_result_id,
            entry_reason=f"{self._signal.name}: primeira aprovação do screener",
            fill=fill,
            costs=costs,
            rate=rate,
        )
        log.info(
            "paper_entry",
            trade_id=trade_id,
            mint=approval.mint,
            sol_in=str(sol_in),
            price=str(fill.price_sol),
            price_impact_pct=str(quote.price_impact_pct),
            costs_sol=str(total_sol(costs)),
        )

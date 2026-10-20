from datetime import UTC, datetime, timedelta
from decimal import Decimal

from botsolana.core.enums import CostKind, ExitReason, FillSide, TradeMode, TradeStatus
from botsolana.dashboard.pnl import CostRow, FillRow, TradeRow, closed_results_brl, trade_result

T0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def fill(
    side: FillSide, tokens: str, sol: str, brl: str, reason: ExitReason | None = None
) -> FillRow:
    return FillRow(
        side=side,
        ts=T0,
        reason=reason,
        token_amount=Decimal(tokens),
        sol_amount=Decimal(sol),
        brl_amount=Decimal(brl),
        effective_price_sol=Decimal(sol) / Decimal(tokens),
        quoted_price_sol=None,
        price_impact_pct=None,
        tx_hash=None,
    )


def cost(kind: CostKind, sol: str, brl: str, estimate: bool = True) -> CostRow:
    return CostRow(kind, estimate, Decimal(sol), Decimal(brl))


def trade(
    trade_id: int = 1,
    closed_at: datetime | None = T0 + timedelta(hours=1),
    fills: tuple[FillRow, ...] = (),
    costs: tuple[CostRow, ...] = (),
) -> TradeRow:
    return TradeRow(
        id=trade_id,
        mode=TradeMode.PAPER,
        mint=MINT,
        symbol="TEST",
        status=TradeStatus.CLOSED if closed_at else TradeStatus.OPEN,
        opened_at=T0,
        closed_at=closed_at,
        exit_reason=ExitReason.TIME_EXIT if closed_at else None,
        entry_reason="passou no screener",
        fills=fills,
        costs=costs,
    )


def test_partial_take_profit_then_breakeven() -> None:
    result = trade_result(
        trade(
            fills=(
                fill(FillSide.BUY, "1000", "0.0125", "10.00"),
                fill(FillSide.SELL, "500", "0.0125", "10.20", ExitReason.TAKE_PROFIT_PARTIAL),
                fill(FillSide.SELL, "500", "0.00625", "5.05", ExitReason.BREAKEVEN_STOP),
            ),
            costs=(
                cost(CostKind.NETWORK, "0.000015", "0.01"),
                cost(CostKind.RENT, "0.00203928", "1.63"),
                cost(CostKind.RENT_REFUND, "-0.00203928", "-1.65"),
            ),
        )
    )
    assert result.buy.avg_price_sol == Decimal("0.0000125")
    assert result.tokens_held == 0
    assert result.costs_sol == Decimal("0.000015")
    assert result.result_sol == Decimal("0.006235")
    # Cada linha na sua cotação: o BRL não é o SOL reconvertido.
    assert result.result_brl == Decimal("5.26")
    assert result.costs_by_kind[CostKind.RENT_REFUND] == Decimal("-0.00203928")
    assert result.has_estimates


def test_sell_failed_is_a_total_loss() -> None:
    result = trade_result(trade(fills=(fill(FillSide.BUY, "1000", "0.0125", "10.00"),)))
    assert result.sell.avg_price_sol is None
    assert result.result_brl == Decimal("-10.00")


def test_closed_results_follow_closing_order_and_skip_open() -> None:
    late = trade(1, T0 + timedelta(hours=5), (fill(FillSide.BUY, "1", "1", "1"),))
    early = trade(2, T0 + timedelta(hours=1), (fill(FillSide.BUY, "1", "1", "2"),))
    still_open = trade(3, None, (fill(FillSide.BUY, "1", "1", "3"),))
    results = [trade_result(t) for t in (late, early, still_open)]
    assert closed_results_brl(results) == [Decimal(-2), Decimal(-1)]

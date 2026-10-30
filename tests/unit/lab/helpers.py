"""Gera eventos coerentes da curva do pump.fun para os testes do laboratório."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from botsolana.lab import curve
from botsolana.lab.chain.pumpfun import CurveCreate, CurveTrade
from botsolana.lab.config import (
    EntryFilters,
    ExitRules,
    LabConfig,
    StrategyConfig,
    load_lab_config,
)

ROOT = Path(__file__).resolve().parents[3]
REAL_CONFIG: LabConfig = load_lab_config(ROOT / "config" / "lab.yaml")
# Estratégia fixa dos testes: o filtro "soon" do autor com saída parcial + stop na entrada.
# Independe das estratégias do lab.yaml, que mudam a cada rodada.
TEST_STRATEGY = StrategyConfig(
    entry=EntryFilters(
        min_volume_usd=Decimal(5000),
        min_market_cap_usd=Decimal(9000),
        max_age_minutes=Decimal(18),
        min_holders=5,
        min_fees_sol=Decimal("0.05"),
    ),
    exit=ExitRules(
        stop_loss_pct=Decimal(25),
        take_profit_multiple=Decimal("1.5"),
        take_profit_sell_fraction=Decimal("0.5"),
        max_holding_minutes=Decimal(15),
        stale_exit_minutes=Decimal(3),
    ),
)
LAB_CONFIG: LabConfig = REAL_CONFIG.model_copy(update={"strategies": {"padre_soon": TEST_STRATEGY}})
CREATOR = "Creator1111111111111111111111111111111111111"
FEE_BPS = 95
CREATOR_FEE_BPS = 30


@dataclass
class FakeCurve:
    """Uma curva que gera `CurveCreate` e `CurveTrade` consistentes entre si."""

    mint: str
    created: datetime
    vsol: int = 30_000_000_000
    vtok: int = 1_073_000_000_000_000
    rsol: int = 0
    rtok: int = curve.DEFAULT_INITIAL_REAL_TOKENS
    symbol: str = "TST"
    balances: dict[str, int] = field(default_factory=dict)

    def create(self) -> CurveCreate:
        return CurveCreate(
            mint=self.mint,
            name="Teste",
            symbol=self.symbol,
            creator=CREATOR,
            timestamp=int(self.created.timestamp()),
            virtual_token_reserves=self.vtok,
            virtual_sol_reserves=self.vsol,
            real_token_reserves=self.rtok,
            token_total_supply=curve.DEFAULT_TOTAL_SUPPLY,
            sol_quote=True,
        )

    def buy(self, user: str, sol: Decimal, at: datetime) -> CurveTrade:
        lamports = int(sol * curve.LAMPORTS_PER_SOL)
        swap = curve.buy(self._reserves(), lamports, FEE_BPS + CREATOR_FEE_BPS)
        net = lamports - swap.fee
        self.vsol += net
        self.rsol += net
        self.vtok -= swap.tokens
        self.rtok -= swap.tokens
        return self._event(user, net, swap.tokens, swap.fee, True, at)

    def sell(self, user: str, tokens: int, at: datetime) -> CurveTrade:
        swap = curve.sell(self._reserves(), tokens, FEE_BPS + CREATOR_FEE_BPS)
        gross = swap.sol + swap.fee
        self.vsol -= gross
        self.rsol -= gross
        self.vtok += tokens
        self.rtok += tokens
        return self._event(user, swap.sol, tokens, swap.fee, False, at)

    def _reserves(self) -> curve.Reserves:
        return curve.Reserves(self.vsol, self.vtok, self.rsol, self.rtok)

    def _event(
        self, user: str, sol: int, tokens: int, fee: int, is_buy: bool, at: datetime
    ) -> CurveTrade:
        protocol = fee * FEE_BPS // (FEE_BPS + CREATOR_FEE_BPS)
        return CurveTrade(
            mint=self.mint,
            sol_amount=sol,
            token_amount=tokens,
            is_buy=is_buy,
            user=user,
            timestamp=int(at.timestamp()),
            virtual_sol_reserves=self.vsol,
            virtual_token_reserves=self.vtok,
            real_sol_reserves=self.rsol,
            real_token_reserves=self.rtok,
            fee=protocol,
            fee_bps=FEE_BPS,
            creator=CREATOR,
            creator_fee=fee - protocol,
            creator_fee_bps=CREATOR_FEE_BPS,
            sol_quote=True,
        )

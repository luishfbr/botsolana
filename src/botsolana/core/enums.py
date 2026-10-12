"""Enumerações do domínio, compartilhadas entre serviços e banco.

No banco elas viram `TEXT` + `CHECK` (não enum nativo do Postgres), para que
um valor novo seja uma migração simples e reversível.
"""

from __future__ import annotations

from enum import StrEnum


class TradeMode(StrEnum):
    PAPER = "paper"
    REAL = "real"


class TradeStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class FillSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class ExitReason(StrEnum):
    """Motivo de cada venda (Regras de saída do documento de requisitos)."""

    STOP_LOSS = "stop_loss"  # -40% do preço efetivo de entrada
    TAKE_PROFIT_PARTIAL = "take_profit_partial"  # 2x: vende 50%
    BREAKEVEN_STOP = "breakeven_stop"  # restante volta ao preço de entrada
    TIME_EXIT = "time_exit"  # 6h sem atingir o alvo
    EMERGENCY_LIQUIDITY = "emergency_liquidity"  # queda brusca de liquidez
    EMERGENCY_AUTHORITY = "emergency_authority"  # mint/freeze authority reativada
    KILL_SWITCH = "kill_switch"  # comando manual
    SELL_FAILED = "sell_failed"  # venda impossível: perda total (RF3.4)


class CostKind(StrEnum):
    NETWORK = "network"  # taxa base da rede
    PRIORITY = "priority"  # taxa de prioridade
    AGGREGATOR = "aggregator"  # taxa do agregador
    POOL = "pool"  # taxa do pool/DEX
    RENT = "rent"  # aluguel da conta do token
    RENT_REFUND = "rent_refund"  # devolução do aluguel ao fechar a conta (valor negativo)
    SLIPPAGE_PENALTY = "slippage_penalty"  # penalidade configurável de slippage/MEV (simulação)


class BankrollEventKind(StrEnum):
    INITIAL = "initial"  # aporte único da banca
    BUY = "buy"  # SOL saiu para comprar token
    SELL = "sell"  # SOL voltou da venda
    COST = "cost"  # taxas e aluguel (ou devolução)
    PAUSE = "pause"  # limite diário atingido (sem movimento de saldo)
    RESUME = "resume"
    STOP = "stop"  # stop da banca
    ADJUSTMENT = "adjustment"  # reconciliação manual, sempre com nota

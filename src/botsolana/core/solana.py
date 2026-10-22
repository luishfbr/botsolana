"""Tipos e validações de dados da Solana."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator

# SOL embrulhado: o lado SOL dos pares de DEX e das trocas no agregador.
WSOL_MINT = "So11111111111111111111111111111111111111112"

_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_ADDRESS = re.compile(rf"^[{_BASE58}]{{32,44}}$")
_SIGNATURE = re.compile(rf"^[{_BASE58}]{{64,88}}$")


def validate_address(value: str) -> str:
    """Chave pública em base58 (mint, carteira, pool)."""
    if not _ADDRESS.fullmatch(value):
        raise ValueError("endereço Solana inválido")
    return value


def validate_signature(value: str) -> str:
    """Assinatura de transação em base58."""
    if not _SIGNATURE.fullmatch(value):
        raise ValueError("assinatura Solana inválida")
    return value


SolanaAddress = Annotated[str, AfterValidator(validate_address)]
TxSignature = Annotated[str, AfterValidator(validate_signature)]

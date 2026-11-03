"""Eventos do pump.fun (curva) e do PumpSwap (pool migrado) lidos dos logs (ADR 0025).

Os programas Anchor emitem cada evento como `Program data: <base64>`: 8 bytes de
discriminador (`sha256("event:<Nome>")[:8]`) seguidos dos campos em Borsh. Layout
conferido com o IDL público (github.com/pump-fun/pump-public-docs) e com eventos
reais em 30/10/2026.

- Só os campos usados são lidos; os campos novos que o pump.fun acrescenta no fim
  dos eventos são ignorados. Evento curto demais é recusado (`DecodeError`).
- Funções puras: nada aqui fala com a rede.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import struct
from dataclasses import dataclass

from botsolana.core.solana import WSOL_MINT, b58encode

PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMP_AMM_PROGRAM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
DATA_PREFIX = "Program data: "
# Chave padrão (tudo zero): o pump.fun grava assim a quote quando ela é SOL.
_DEFAULT_PUBKEY = "11111111111111111111111111111111"
SOL_QUOTES = frozenset({_DEFAULT_PUBKEY, WSOL_MINT})


def _discriminator(name: str) -> bytes:
    return hashlib.sha256(f"event:{name}".encode()).digest()[:8]


TRADE = _discriminator("TradeEvent")
CREATE = _discriminator("CreateEvent")
COMPLETE = _discriminator("CompleteEvent")
MIGRATION = _discriminator("CompletePumpAmmMigrationEvent")
AMM_BUY = _discriminator("BuyEvent")
AMM_SELL = _discriminator("SellEvent")


class DecodeError(ValueError):
    """Evento com tamanho ou conteúdo inesperado."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._offset = 8  # pula o discriminador

    def _take(self, size: int) -> bytes:
        end = self._offset + size
        if end > len(self._data):
            raise DecodeError("evento truncado")
        chunk = self._data[self._offset : end]
        self._offset = end
        return chunk

    def pubkey(self) -> str:
        return b58encode(self._take(32))

    def u64(self) -> int:
        value: int = struct.unpack("<Q", self._take(8))[0]
        return value

    def u32(self) -> int:
        value: int = struct.unpack("<I", self._take(4))[0]
        return value

    def i64(self) -> int:
        value: int = struct.unpack("<q", self._take(8))[0]
        return value

    def boolean(self) -> bool:
        return self._take(1) != b"\0"

    def string(self, max_len: int = 256) -> str:
        size = self.u32()
        if size > max_len:
            raise DecodeError("string longa demais")
        return self._take(size).decode("utf-8", errors="replace")

    def skip(self, size: int) -> None:
        self._take(size)

    @property
    def remaining(self) -> int:
        return len(self._data) - self._offset


@dataclass(frozen=True, slots=True)
class CurveTrade:
    """Compra ou venda na curva. Reservas já depois do trade."""

    mint: str
    sol_amount: int  # lamports
    token_amount: int  # unidades brutas (6 casas)
    is_buy: bool
    user: str
    timestamp: int
    virtual_sol_reserves: int
    virtual_token_reserves: int
    real_sol_reserves: int
    real_token_reserves: int
    fee: int  # lamports pagos ao protocolo
    fee_bps: int
    creator: str
    creator_fee: int
    creator_fee_bps: int
    sol_quote: bool  # False: quote em outro token (o laboratório ignora)


@dataclass(frozen=True, slots=True)
class CurveCreate:
    mint: str
    name: str
    symbol: str
    creator: str
    timestamp: int
    virtual_token_reserves: int
    virtual_sol_reserves: int
    real_token_reserves: int
    token_total_supply: int
    sol_quote: bool
    uri: str = ""  # metadata (JSON, em geral no IPFS); dado não confiável


@dataclass(frozen=True, slots=True)
class CurveComplete:
    """A curva encheu: o token sai da curva e vai migrar."""

    mint: str
    timestamp: int


@dataclass(frozen=True, slots=True)
class Migration:
    """Migração concluída para o PumpSwap: o pool que passa a ter o preço."""

    mint: str
    pool: str
    timestamp: int


@dataclass(frozen=True, slots=True)
class PoolTrade:
    """Trade no pool do PumpSwap. Reservas aproximadas depois do trade."""

    pool: str
    user: str
    is_buy: bool
    timestamp: int
    base_reserves: int  # token
    quote_reserves: int  # lamports de SOL
    fee_bps: int  # lp + protocolo + criador
    base_amount: int = 0  # tokens comprados ou vendidos
    quote_amount: int = 0  # lamports pagos ou recebidos (volume)


Event = CurveTrade | CurveCreate | CurveComplete | Migration | PoolTrade


def _trade(r: _Reader) -> CurveTrade:
    mint = r.pubkey()
    sol_amount, token_amount = r.u64(), r.u64()
    is_buy = r.boolean()
    user = r.pubkey()
    timestamp = r.i64()
    vsol, vtok, rsol, rtok = r.u64(), r.u64(), r.u64(), r.u64()
    r.pubkey()  # fee_recipient
    fee_bps, fee = r.u64(), r.u64()
    creator = r.pubkey()
    creator_fee_bps, creator_fee = r.u64(), r.u64()
    sol_quote = vsol > 0
    # Campos acrescentados em 2025-26; eventos antigos param antes deles.
    if r.remaining:
        r.skip(1 + 8 * 4)  # track_volume, total_unclaimed, total_claimed, sol_volume, last_update
        r.string()  # ix_name
        r.skip(1 + 8 * 4)  # mayhem_mode, cashback (bps, valor), buyback (bps, valor)
        r.skip(r.u32() * 34)  # shareholders: pubkey + u16  # pubkey + u16
        sol_quote = r.pubkey() in SOL_QUOTES
    return CurveTrade(
        mint=mint,
        sol_amount=sol_amount,
        token_amount=token_amount,
        is_buy=is_buy,
        user=user,
        timestamp=timestamp,
        virtual_sol_reserves=vsol,
        virtual_token_reserves=vtok,
        real_sol_reserves=rsol,
        real_token_reserves=rtok,
        fee=fee,
        fee_bps=fee_bps,
        creator=creator,
        creator_fee=creator_fee,
        creator_fee_bps=creator_fee_bps,
        sol_quote=sol_quote,
    )


def _create(r: _Reader) -> CurveCreate:
    name, symbol = r.string(), r.string()
    uri = r.string(1024)
    mint = r.pubkey()
    r.pubkey()  # bonding_curve
    r.pubkey()  # user
    creator = r.pubkey()
    timestamp = r.i64()
    vtok, vsol, rtok, supply = r.u64(), r.u64(), r.u64(), r.u64()
    sol_quote = True
    if r.remaining:
        r.pubkey()  # token_program
        r.skip(2)  # is_mayhem_mode, is_cashback_enabled
        sol_quote = r.pubkey() in SOL_QUOTES
    return CurveCreate(
        mint=mint,
        name=name,
        symbol=symbol,
        creator=creator,
        timestamp=timestamp,
        virtual_token_reserves=vtok,
        virtual_sol_reserves=vsol,
        real_token_reserves=rtok,
        token_total_supply=supply,
        sol_quote=sol_quote,
        uri=uri,
    )


def _complete(r: _Reader) -> CurveComplete:
    r.pubkey()  # user
    mint = r.pubkey()
    r.pubkey()  # bonding_curve
    return CurveComplete(mint=mint, timestamp=r.i64())


def _migration(r: _Reader) -> Migration:
    r.pubkey()  # user
    mint = r.pubkey()
    r.skip(8 * 3)  # mint_amount, sol_amount, pool_migration_fee
    r.pubkey()  # bonding_curve
    timestamp = r.i64()
    return Migration(mint=mint, pool=r.pubkey(), timestamp=timestamp)


def _pool_trade(r: _Reader, *, is_buy: bool) -> PoolTrade:
    timestamp = r.i64()
    base_amount = r.u64()  # buy: base_amount_out; sell: base_amount_in
    r.skip(8 * 3)  # limite do usuário e saldos do usuário
    base_reserves, quote_reserves = r.u64(), r.u64()  # antes do trade
    quote_amount = r.u64()  # buy: quote_amount_in; sell: quote_amount_out
    lp_bps, lp_fee = r.u64(), r.u64()
    protocol_bps = r.u64()
    r.skip(8 * 3)  # protocol_fee e totais com/sem taxa
    pool, user = r.pubkey(), r.pubkey()
    r.skip(32 * 4)  # contas do usuário e do protocolo
    r.pubkey()  # coin_creator
    creator_bps = r.u64()
    if is_buy:
        base_after, quote_after = (
            base_reserves - base_amount,
            quote_reserves + quote_amount + lp_fee,
        )
    else:
        base_after, quote_after = base_reserves + base_amount, quote_reserves - quote_amount
    if base_after <= 0 or quote_after <= 0:
        raise DecodeError("reservas do pool não positivas")
    return PoolTrade(
        pool=pool,
        user=user,
        is_buy=is_buy,
        timestamp=timestamp,
        base_reserves=base_after,
        quote_reserves=quote_after,
        fee_bps=lp_bps + protocol_bps + creator_bps,
        base_amount=base_amount,
        quote_amount=quote_amount,
    )


def decode_event(payload: str) -> Event | None:
    """Decodifica o base64 de uma linha `Program data:`; `None` se não interessa."""
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise DecodeError("base64 inválido") from exc
    kind = data[:8]
    r = _Reader(data)
    if kind == TRADE:
        return _trade(r)
    if kind == CREATE:
        return _create(r)
    if kind == COMPLETE:
        return _complete(r)
    if kind == MIGRATION:
        return _migration(r)
    if kind == AMM_BUY:
        return _pool_trade(r, is_buy=True)
    if kind == AMM_SELL:
        return _pool_trade(r, is_buy=False)
    return None


def events_from_logs(logs: list[str]) -> tuple[list[Event], int]:
    """Eventos de uma transação, sem repetição (o mesmo evento aparece duas vezes no log).

    Devolve também quantos eventos não puderam ser decodificados: um evento ruim não
    descarta os outros da mesma transação.
    """
    seen: set[str] = set()
    events: list[Event] = []
    errors = 0
    for line in logs:
        if not line.startswith(DATA_PREFIX):
            continue
        payload = line[len(DATA_PREFIX) :]
        if payload in seen:
            continue
        seen.add(payload)
        try:
            event = decode_event(payload)
        except DecodeError:
            errors += 1
            continue
        if event is not None:
            events.append(event)
    return events, errors

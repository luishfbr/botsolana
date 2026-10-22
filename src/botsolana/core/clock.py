"""Tempo: tudo em UTC com timezone explícito; Brasília só na exibição.

O relógio é injetável (`Clock`) para que regras como "pausa até 00:00" e
"saída após 6 horas" sejam testadas sem esperar o tempo passar.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

BRASILIA = ZoneInfo("America/Sao_Paulo")


class NaiveDatetimeError(ValueError):
    """Datetime sem timezone: proibido no sistema."""


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    """Relógio real, sempre em UTC."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """Relógio controlável para testes."""

    def __init__(self, start: datetime) -> None:
        self._now = ensure_utc(start)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta

    def set(self, moment: datetime) -> None:
        self._now = ensure_utc(moment)


def ensure_utc(moment: datetime) -> datetime:
    """Converte para UTC; recusa datetime sem timezone em vez de adivinhar."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise NaiveDatetimeError(f"datetime sem timezone: {moment!r}")
    return moment.astimezone(UTC)


def to_local(moment: datetime, tz: ZoneInfo = BRASILIA) -> datetime:
    """Converte para o fuso de exibição (padrão: Brasília)."""
    return ensure_utc(moment).astimezone(tz)


def next_local_midnight(moment: datetime, tz: ZoneInfo = BRASILIA) -> datetime:
    """Próximo 00:00 no fuso informado, devolvido em UTC (fim da pausa diária)."""
    local = to_local(moment, tz)
    next_day = (local + timedelta(days=1)).date()
    return datetime(next_day.year, next_day.month, next_day.day, tzinfo=tz).astimezone(UTC)

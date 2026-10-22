"""Janelas de coleta (RF1.6; ADR 0006): regras puras, sem I/O.

- Dentro da janela: dados on-chain (Helius) e, até `stop_detection_before_end_hours`
  antes do fim, a detecção de tokens novos.
- Fora dela: só snapshots de mercado dos tokens já detectados.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from botsolana.core.clock import ensure_utc
from botsolana.core.config import CollectionWindow, WindowRulesConfig

REASON_PLANNED_PAUSE = "planned_pause"


def active_window(windows: Sequence[CollectionWindow], now: datetime) -> CollectionWindow | None:
    now = ensure_utc(now)
    for window in windows:
        if window.start <= now < window.end:
            return window
    return None


def detection_end(
    windows: Sequence[CollectionWindow], rules: WindowRulesConfig, now: datetime
) -> datetime | None:
    """Até quando a detecção fica aberta a partir de `now`; `None` se está fechada."""
    window = active_window(windows, now)
    if window is None:
        return None
    end = window.end - timedelta(hours=rules.stop_detection_before_end_hours)
    return end if ensure_utc(now) < end else None


def next_detection_start(
    windows: Sequence[CollectionWindow], rules: WindowRulesConfig, now: datetime
) -> datetime | None:
    """Início da próxima janela de detecção depois de `now`; `None` se não houver."""
    now = ensure_utc(now)
    cutoff = timedelta(hours=rules.stop_detection_before_end_hours)
    for window in windows:
        if window.start > now and window.start < window.end - cutoff:
            return window.start
    return None


def entries_allowed(
    windows: Sequence[CollectionWindow], rules: WindowRulesConfig, now: datetime
) -> bool:
    """O paper trading pode abrir posição agora? Não nas últimas horas da janela."""
    window = active_window(windows, now)
    if window is None:
        return False
    return ensure_utc(now) < window.end - timedelta(hours=rules.stop_entries_before_end_hours)


def _add_month(year: int, month: int) -> tuple[int, int]:
    return year + month // 12, month % 12 + 1


def billing_cycle(moment: datetime, cycle_day: int) -> tuple[datetime, datetime]:
    """Início e fim (UTC) do ciclo de cobrança da Helius que contém `moment` (ADR 0018).

    Os créditos renovam no dia `cycle_day` de cada mês, não no dia 1. Com
    `cycle_day` = 1, o ciclo é o mês do calendário.
    """
    moment = ensure_utc(moment)
    year, month = moment.year, moment.month
    if moment.day < cycle_day:
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    start = datetime(year, month, cycle_day, tzinfo=UTC)
    end = datetime(*_add_month(year, month), cycle_day, tzinfo=UTC)
    return start, end


def window_days_in_cycle(
    windows: Sequence[CollectionWindow], moment: datetime, cycle_day: int
) -> int:
    """Dias de janela no ciclo de cobrança de `moment` (fração de dia conta como dia inteiro)."""
    cycle_start, cycle_end = billing_cycle(moment, cycle_day)
    total = timedelta(0)
    for window in windows:
        overlap = min(window.end, cycle_end) - max(window.start, cycle_start)
        if overlap > timedelta(0):
            total += overlap
    return math.ceil(total / timedelta(days=1))

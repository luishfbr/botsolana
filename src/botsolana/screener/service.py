"""Laço do screener (RF2; ADR 0010 e ADR 0012).

A cada ciclo:
1. busca os tokens com menos de `max_age_minutes` cujo snapshot mais recente
   ainda não foi avaliado;
2. junta, para cada um, autoridades (coletor/Helius), liquidez, top 10 e idade
   do snapshot (ADR 0020) e criador e insiders (RugCheck);
3. aplica as regras e grava a avaliação, aprovada ou não (RF2.7), com os dados
   brutos de pontuação em `criteria.ranking`.

Falha do RugCheck não para o ciclo: os critérios dele ficam `unknown` e o token é
reprovado naquela avaliação. Cada decisão vai para o log com o motivo.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from botsolana.core.config import ScreenerConfig
from botsolana.core.logging import get_logger
from botsolana.providers.base import RiskReportSource, TokenRiskReport
from botsolana.providers.http import ProviderError, ProviderResponseError
from botsolana.screener.repository import Assessment, Candidate, ScreenerRepository
from botsolana.screener.rules import Evaluation, ScreenerInput, evaluate, screener_version

log = get_logger(__name__)

RATIO_QUANTUM = Decimal("0.0001")

Sleep = Callable[[float], Awaitable[None]]


def _revoked(candidate: Candidate, authority: str | None) -> bool | None:
    """`None` enquanto o coletor ainda não checou as autoridades."""
    if candidate.authorities_checked_at is None:
        return None
    return authority is None


def screener_input(
    candidate: Candidate, report: TokenRiskReport | None, evaluated_at: datetime
) -> ScreenerInput:
    age = int((evaluated_at - candidate.snapshot_ts).total_seconds())
    return ScreenerInput(
        mint_authority_revoked=_revoked(candidate, candidate.mint_authority),
        freeze_authority_revoked=_revoked(candidate, candidate.freeze_authority),
        pool_sol=candidate.pool_sol,
        top10_pct_adjusted=candidate.top10_pct_adjusted,
        creator_pct=report.creator_pct if report else None,
        insider_pct=report.insider_pct if report else None,
        insider_networks=report.insider_networks if report else None,
        token_extensions=report.extensions if report else None,
        snapshot_age_seconds=max(age, 0),
    )


def _per_liquidity(volume: Decimal | None, liquidity: Decimal | None) -> str | None:
    if volume is None or not liquidity:
        return None
    return str((volume / liquidity).quantize(RATIO_QUANTUM))


def ranking_data(
    candidate: Candidate, report: TokenRiskReport | None, now: datetime
) -> dict[str, Any]:
    """Dados brutos dos critérios de pontuação; os pesos vêm depois (ADR 0012)."""
    age = int((candidate.snapshot_ts - candidate.detected_at).total_seconds() // 60)
    return {
        "age_minutes": max(age, 0),
        "holders": candidate.holders,
        "volume_5m_per_liquidity": _per_liquidity(candidate.volume_5m_sol, candidate.pool_sol),
        "volume_1h_per_liquidity": _per_liquidity(candidate.volume_1h_sol, candidate.pool_sol),
        "rugcheck_score": None
        if report is None or report.score_normalised is None
        else str(report.score_normalised),
        "rugcheck_risks": [] if report is None else [r.model_dump() for r in report.risks],
        "rugcheck_rugged": None if report is None else report.rugged,
        "evaluated_at": now.isoformat(),
    }


class Screener:
    def __init__(
        self,
        repository: ScreenerRepository,
        reports: RiskReportSource,
        config: ScreenerConfig,
        *,
        clock_now: Callable[[], datetime],
        ignored: Collection[str] = (),
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._sleep = sleep
        self._repo = repository
        self._reports = reports
        self._config = config
        self._now = clock_now
        self._ignored = ignored
        self._version = screener_version(config)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except (SQLAlchemyError, OSError) as exc:
                # Tenta de novo no próximo ciclo; o batimento mostra se o serviço está vivo.
                log.warning("screener_tick_failed", error=type(exc).__name__)
            await self._sleep(self._config.tick_seconds)

    async def tick(self) -> int:
        """Avalia os snapshots pendentes e devolve quantas avaliações gravou."""
        now = self._now()
        max_age = timedelta(minutes=self._config.max_age_minutes)
        candidates = await self._repo.candidates(now, max_age, self._ignored)
        if not candidates:
            return 0
        approved_before = await self._repo.approved_before([c.mint for c in candidates])
        for candidate in candidates:
            report = await self._report(candidate.mint)
            # Horário de cada avaliação, depois do RugCheck: um ciclo com o cache vazio
            # pode levar minutos (limite de taxa).
            evaluated_at = self._now()
            evaluation = evaluate(screener_input(candidate, report, evaluated_at), self._config)
            criteria = evaluation.as_json()
            criteria["ranking"] = ranking_data(candidate, report, evaluated_at)
            # Grava uma a uma: uma parada no meio do ciclo não perde o que já foi avaliado.
            await self._repo.save(
                [
                    Assessment(
                        mint=candidate.mint,
                        snapshot_id=candidate.snapshot_id,
                        ts=evaluated_at,
                        screener_version=self._version,
                        criteria=criteria,
                        approved=evaluation.approved,
                    )
                ]
            )
            self._log(candidate, evaluation, first=candidate.mint not in approved_before)
            if evaluation.approved:
                approved_before.add(candidate.mint)
        return len(candidates)

    async def _report(self, mint: str) -> TokenRiskReport | None:
        try:
            return await self._reports.report(mint)
        except ProviderResponseError as exc:
            log.warning("rugcheck_report_refused", mint=mint, error=str(exc))
        except ProviderError as exc:
            log.warning("rugcheck_unavailable", mint=mint, error=str(exc))
        return None

    def _log(self, candidate: Candidate, evaluation: Evaluation, *, first: bool) -> None:
        if evaluation.approved:
            log.info(
                "screener_first_approval" if first else "screener_approved",
                mint=candidate.mint,
                snapshot_id=candidate.snapshot_id,
                version=self._version,
            )
            return
        log.info(
            "screener_rejected",
            mint=candidate.mint,
            snapshot_id=candidate.snapshot_id,
            version=self._version,
            reasons={r.criterion.value: r.outcome.value for r in evaluation.blocking},
        )

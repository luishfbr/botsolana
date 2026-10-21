"""Relatório de risco por token via API pública do RugCheck (ADR 0010).

Endpoint: GET {base}/tokens/{mint}/report  (sem chave)

Só os campos usados pelo screener são lidos: criador e saldo dele, redes de
insiders, maiores holders marcados como insider, score e riscos. O top 10 do
RugCheck inclui o pool, por isso a concentração continua vindo do coletor.

- Autoridades: vêm de `token.mintAuthority`/`token.freezeAuthority`. Os campos de
  mesmo nome no topo do relatório trazem, em alguns tokens, os dados da conta
  (objeto), não o endereço.
- Token-2022: o programa e as extensões ativas (ex.: `permanentDelegate`) são
  guardados, porque várias delas permitem tomar ou travar os tokens dos holders.
- `score_normalised`: quanto MAIOR, mais risco.

- O relatório de cada token fica em cache pelo tempo configurado.
- Mint inválido (HTTP 400) ou relatório fora do formato esperado viram
  `ProviderResponseError`: falha só deste token (ADR 0009).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from botsolana.core.config import RugCheckConfig
from botsolana.core.logging import get_logger
from botsolana.core.solana import SolanaAddress
from botsolana.providers.base import TokenRisk, TokenRiskReport
from botsolana.providers.http import ProviderResponseError, RateLimiter, get_json

log = get_logger(__name__)

PROVIDER = "rugcheck"
# Limite do cache de relatórios (o screener acompanha ~dezenas de tokens por vez).
REPORT_CACHE_MAX = 5_000


class _Token(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    supply: int | None = Field(default=None, ge=0)
    mint_authority: SolanaAddress | None = Field(default=None, alias="mintAuthority")
    freeze_authority: SolanaAddress | None = Field(default=None, alias="freezeAuthority")


class _Holder(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pct: Decimal = Field(default=Decimal(0), ge=0)
    insider: bool = False


class _Risk(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str
    level: str = ""
    value: str = ""


class _Launchpad(BaseModel):
    model_config = ConfigDict(extra="ignore")
    platform: str | None = None


class _Report(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    mint: SolanaAddress
    token_program: SolanaAddress | None = Field(default=None, alias="tokenProgram")
    token: _Token | None = None
    # Extensão -> configuração; só importa quais estão ativas (valor não vazio).
    token_extensions: dict[str, object] | None = None
    creator: SolanaAddress | None = None
    creator_balance: int = Field(default=0, alias="creatorBalance", ge=0)
    graph_insiders_detected: int = Field(default=0, alias="graphInsidersDetected", ge=0)
    top_holders: list[_Holder] | None = Field(default=None, alias="topHolders")
    score_normalised: Decimal | None = Field(default=None, ge=0)
    risks: list[_Risk] | None = None
    rugged: bool = False
    launchpad: _Launchpad | None = None
    total_holders: int | None = Field(default=None, alias="totalHolders", ge=0)


def _cut(text: str, limit: int) -> str:
    return text[:limit]


def parse_report(mint: str, raw: object) -> TokenRiskReport:
    """Converte a resposta do RugCheck; `ProviderResponseError` se vier fora do formato."""
    if isinstance(raw, dict) and "error" in raw:
        raise ProviderResponseError(f"{PROVIDER}: {str(raw['error'])[:200]}")
    try:
        report = _Report.model_validate(raw)
    except ValidationError as exc:
        log.warning(
            "rugcheck_invalid_report",
            mint=mint,
            errors=exc.errors(include_url=False, include_input=False),
        )
        raise ProviderResponseError(f"{PROVIDER}: relatório inválido") from None
    if report.mint != mint:
        raise ProviderResponseError(f"{PROVIDER}: relatório de outro mint")
    holders = report.top_holders or []
    token = report.token or _Token()
    extensions = report.token_extensions or {}
    return TokenRiskReport(
        mint=report.mint,
        supply=token.supply,
        creator=report.creator,
        creator_balance=report.creator_balance,
        insider_networks=report.graph_insiders_detected,
        insider_pct=sum((h.pct for h in holders if h.insider), Decimal(0)),
        score_normalised=report.score_normalised,
        risks=tuple(
            TokenRisk(name=_cut(r.name, 100), level=_cut(r.level, 20), value=_cut(r.value, 100))
            for r in report.risks or []
        ),
        rugged=report.rugged,
        launchpad=_cut(report.launchpad.platform, 50)
        if report.launchpad and report.launchpad.platform
        else None,
        mint_authority=token.mint_authority,
        freeze_authority=token.freeze_authority,
        total_holders=report.total_holders,
        token_program=report.token_program,
        extensions=tuple(sorted(_cut(name, 50) for name, value in extensions.items() if value)),
    )


@dataclass(frozen=True, slots=True)
class _Cached:
    report: TokenRiskReport
    fetched_at: float


class RugCheckClient:
    """Implementa `RiskReportSource`."""

    def __init__(
        self,
        config: RugCheckConfig,
        client: httpx.AsyncClient,
        limiter: RateLimiter | None = None,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._client = client
        self._limiter = limiter or RateLimiter(config.max_requests_per_minute)
        self._monotonic = monotonic
        self._cache: dict[str, _Cached] = {}
        self.requests_made = 0

    async def report(self, mint: str) -> TokenRiskReport:
        now = self._monotonic()
        cached = self._cache.get(mint)
        if cached is not None and now - cached.fetched_at < self._config.cache_seconds:
            return cached.report
        url = f"{self._config.base_url}/tokens/{mint}/report"
        self.requests_made += 1
        raw = await get_json(self._client, url, provider=PROVIDER, limiter=self._limiter)
        report = parse_report(mint, raw)
        if len(self._cache) >= REPORT_CACHE_MAX:
            self._cache.clear()
        self._cache[mint] = _Cached(report, now)
        return report

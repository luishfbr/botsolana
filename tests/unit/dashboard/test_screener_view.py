"""Aba Screener: resumo, motivos, amostra de revisão e rotas."""

import csv
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from botsolana.core.clock import FrozenClock
from botsolana.dashboard import views
from botsolana.dashboard.app import DashboardDeps, create_app
from botsolana.dashboard.auth import LoginLimiter, PasswordVerifier, SessionStore
from botsolana.dashboard.queries import ScreenerEvaluation, ScreenerTokenRow
from botsolana.screener.rules import screener_version
from tests.unit.dashboard.fakes import FakeReader, app_config
from tests.unit.dashboard.test_app import FAST, PASSWORD, _login
from tests.unit.dashboard.test_auth import CONFIG

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
CURRENT = screener_version(app_config().screener)
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _mint(n: int) -> str:
    return "Mint" + _B58[n % 58] + _B58[n // 58] + "1" * 34


def _criteria(**outcomes: str) -> dict[str, Any]:
    names = (
        "mint_authority_revoked",
        "freeze_authority_revoked",
        "min_liquidity_sol",
        "max_top10_pct",
        "max_creator_pct",
        "max_insider_pct",
        "max_insider_networks",
        "allowed_token_extensions",
        "max_snapshot_age_seconds",
    )
    data: dict[str, Any] = {
        n: {"outcome": outcomes.get(n, "pass"), "value": "1", "limit": "2"} for n in names
    }
    data["ranking"] = {"age_minutes": 12, "holders": 80, "rugcheck_risks": []}
    return data


def _row(
    n: int, *, approvals: int, last_ok: bool, version: str = CURRENT, **outcomes: str
) -> ScreenerTokenRow:
    return ScreenerTokenRow(
        mint=_mint(n),
        symbol=f"T{n}",
        name=None,
        detected_at=NOW - timedelta(minutes=n),
        evaluations=10,
        approvals=approvals,
        first_approved_at=NOW - timedelta(minutes=n) if approvals else None,
        last_ts=NOW,
        last_approved=last_ok,
        last_version=version,
        last_criteria=_criteria(**outcomes),
    )


ROWS = [
    _row(1, approvals=3, last_ok=True),
    _row(2, approvals=2, last_ok=False, min_liquidity_sol="fail"),
    _row(3, approvals=0, last_ok=False, max_top10_pct="fail", min_liquidity_sol="fail"),
    _row(4, approvals=0, last_ok=False, max_creator_pct="unknown"),
    _row(5, approvals=9, last_ok=True, version="1+old"),  # só versão anterior
]


async def test_summary_and_rejection_reasons() -> None:
    view = await views.screener(
        FakeReader(screener_rows=ROWS), app_config(), views.ScreenerFilter.ALL
    )

    assert (view.tokens, view.evaluations, view.approved_tokens) == (4, 40, 2)
    assert view.other_version_tokens == 1
    assert view.approval_pct == 50
    assert view.version == CURRENT
    assert view.reasons == [("Liquidez", 2), ("Top 10", 1), ("Criador", 1)]
    assert view.gate_pct == 2  # 4 de 200


@pytest.mark.parametrize(
    ("view_filter", "mints"),
    [
        (views.ScreenerFilter.ALL, [1, 2, 3, 4]),
        (views.ScreenerFilter.APPROVED, [1, 2]),
        (views.ScreenerFilter.REJECTED, [3, 4]),
    ],
)
async def test_filters(view_filter: views.ScreenerFilter, mints: list[int]) -> None:
    view = await views.screener(FakeReader(screener_rows=ROWS), app_config(), view_filter)
    assert [r.token.mint for r in view.rows] == [_mint(n) for n in mints]


def test_old_evaluation_without_a_criterion_shows_dash() -> None:
    criteria = _criteria()
    del criteria["max_snapshot_age_seconds"]  # avaliação da versão 2 (ADR 0020)
    cells = views.criterion_cells(criteria)
    assert cells[-1].label == "Idade do snapshot"
    assert cells[-1].outcome is None


def test_review_sample_is_reproducible_and_balanced() -> None:
    rows = [_row(n, approvals=n % 2, last_ok=False) for n in range(1, 101)]

    first = views.review_sample(rows, 20, seed=7)
    again = views.review_sample(list(reversed(rows)), 20, seed=7)
    other = views.review_sample(rows, 20, seed=8)

    assert [t.mint for _, t in first] == [t.mint for _, t in again]  # não depende da ordem
    assert [t.mint for _, t in first] != [t.mint for _, t in other]
    groups = [g for g, _ in first]
    assert groups.count("aprovado") == groups.count("reprovado") == 20
    assert all(t.approvals > 0 for g, t in first if g == "aprovado")
    assert all(t.approvals == 0 for g, t in first if g == "reprovado")


def test_review_sample_with_few_tokens_takes_what_exists() -> None:
    assert len(views.review_sample(ROWS[:4], 20, seed=1)) == 4


async def test_sample_csv_only_has_the_current_version() -> None:
    text = await views.screener_sample_csv(FakeReader(screener_rows=ROWS), app_config(), 1)
    lines = list(csv.DictReader(io.StringIO(text)))
    assert len(lines) == 4
    assert {line["versao"] for line in lines} == {CURRENT}


def test_review_csv_has_empty_verdict_columns_and_is_csv_safe() -> None:
    row = _row(9, approvals=0, last_ok=False, min_liquidity_sol="fail")
    row = ScreenerTokenRow(
        mint=row.mint,
        symbol="=CMD()",
        name=None,
        detected_at=row.detected_at,
        evaluations=row.evaluations,
        approvals=row.approvals,
        first_approved_at=None,
        last_ts=row.last_ts,
        last_approved=False,
        last_version=row.last_version,
        last_criteria=row.last_criteria,
    )

    lines = list(csv.DictReader(io.StringIO(views.review_csv([("reprovado", row)]))))

    assert list(lines[0]) == list(views.REVIEW_COLUMNS)
    assert lines[0]["simbolo"] == "'=CMD()"  # não vira fórmula na planilha
    assert lines[0]["motivos_ultima_reprovacao"] == "Liquidez"
    assert lines[0]["dexscreener"] == f"https://dexscreener.com/solana/{row.mint}"
    assert (lines[0]["veredito"], lines[0]["comentario"]) == ("", "")


# ---------------------------------------------------------------- rotas


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    clock = FrozenClock(NOW)
    history = {
        _mint(1): [
            ScreenerEvaluation(NOW, 10, "1+abc", True, _criteria()),
            ScreenerEvaluation(
                NOW - timedelta(minutes=1), 9, "1+abc", False, _criteria(max_top10_pct="fail")
            ),
        ]
    }
    deps = DashboardDeps(
        config=app_config(),
        clock=clock,
        sessions=SessionStore(CONFIG, clock),
        limiter=LoginLimiter(CONFIG, clock),
        verifier=PasswordVerifier(SecretStr(FAST.hash(PASSWORD)), FAST),
        reader=FakeReader(screener_rows=ROWS, screener_evaluations=history),
    )
    transport = httpx.ASGITransport(app=create_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as c:
        await _login(c)
        yield c


async def test_screener_page_renders(client: httpx.AsyncClient) -> None:
    response = await client.get("/screener?filter=approved")
    assert response.status_code == 200
    assert "T1" in response.text
    assert "T3" not in response.text
    assert "Gate da Fase 1" in response.text


async def test_invalid_filter_is_rejected(client: httpx.AsyncClient) -> None:
    assert (await client.get("/screener?filter=xyz")).status_code == 422


async def test_token_page_shows_history_and_links(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/screener/token/{_mint(1)}")
    assert response.status_code == 200
    assert f"https://rugcheck.xyz/tokens/{_mint(1)}" in response.text
    assert "Top 10 (1)" in response.text  # avaliação anterior reprovada no top 10


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/screener/token/7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr", 404),  # não avaliado
        ("/screener/token/nao-e-um-mint", 422),
        ("/screener/token/0OIl0OIl0OIl0OIl0OIl0OIl0OIl0OIl", 422),  # fora do base58
    ],
)
async def test_unknown_or_invalid_token(client: httpx.AsyncClient, path: str, status: int) -> None:
    assert (await client.get(path)).status_code == status


async def test_sample_csv_download(client: httpx.AsyncClient) -> None:
    response = await client.get("/screener/sample.csv?seed=3")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "semente3" in response.headers["content-disposition"]
    assert response.text.splitlines()[0].startswith("grupo,mint,")
    assert (await client.get("/screener/sample.csv?seed=-1")).status_code == 422

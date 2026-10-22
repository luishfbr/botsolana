import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from botsolana.core.config import load_config
from botsolana.providers.http import ProviderResponseError, RateLimiter, build_client
from botsolana.providers.rugcheck import RugCheckClient, parse_report

CONFIG = load_config(Path(__file__).resolve().parents[3] / "config" / "config.yaml")
RUGCHECK = CONFIG.providers.rugcheck
# Relatório real do RugCheck (21/10/2026), só com dados públicos.
FIXTURE = Path(__file__).parent / "fixtures" / "rugcheck_report.json"
MINT = "Bi6xeA8XsAtD7Pg4saP5U5Ezw8eBDZRnHyL4dmpjpump"
# Token-2022 com extensões perigosas, vindo de um pool pump-amm (reduzido aos campos lidos).
FIXTURE_2022 = Path(__file__).parent / "fixtures" / "rugcheck_report_token2022.json"
MINT_2022 = "PrekqLJvJ3qVdXmBGDiexvwUTF4rLFDa6HWS4HJbw9S"
# Endereços públicos dos programas de token (não são segredos).
PROGRAM_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
CREATOR = "DZuwhWYJVVwDMbxxQrbqfZUFY86DFGVHmuoHvTex3Gt2"


def _raw() -> dict[str, Any]:
    # Como `get_json` entrega: números com casa decimal viram Decimal.
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"), parse_float=Decimal)
    return data


def test_parses_real_report() -> None:
    report = parse_report(MINT, _raw())

    assert report.creator == CREATOR
    assert report.creator_pct is not None
    assert round(report.creator_pct, 4) == Decimal("0.0533")
    assert (report.insider_networks, report.insider_pct) == (0, Decimal(0))
    assert report.score_normalised == Decimal(41)
    assert [r.name for r in report.risks] == [
        "Single holder ownership",
        "High holder concentration",
    ]
    assert report.risks[0].level == "danger"
    assert (report.launchpad, report.rugged, report.total_holders) == ("pump_fun", False, 129)
    assert (report.mint_authority, report.freeze_authority) == (None, None)


def test_token_2022_report_reads_authorities_from_token_section() -> None:
    raw = json.loads(FIXTURE_2022.read_text(encoding="utf-8"), parse_float=Decimal)
    # No topo, estes campos trazem a conta (objeto), não o endereço.
    assert isinstance(raw["mintAuthority"], dict)

    report = parse_report(MINT_2022, raw)

    assert report.mint_authority == raw["token"]["mintAuthority"]
    assert report.freeze_authority == raw["token"]["freezeAuthority"]
    assert report.token_program == PROGRAM_2022
    assert {"permanentDelegate", "transferFeeConfig", "defaultAccountState"} <= set(
        report.extensions
    )
    assert report.launchpad is None
    assert "Permanent Control Enabled" in [r.name for r in report.risks]


def test_pump_fun_token_2022_has_only_metadata_extensions() -> None:
    # O pump.fun também cria tokens Token-2022, mas só com extensões de metadados.
    report = parse_report(MINT, _raw())
    assert report.token_program == PROGRAM_2022
    assert report.extensions == ("metadataPointer", "tokenMetadata")


def test_insider_pct_sums_only_insider_holders() -> None:
    raw = _raw()
    raw["topHolders"][1]["insider"] = True
    raw["topHolders"][2]["insider"] = True
    raw["graphInsidersDetected"] = 2
    expected = raw["topHolders"][1]["pct"] + raw["topHolders"][2]["pct"]

    report = parse_report(MINT, raw)

    assert report.insider_pct == expected
    assert report.insider_networks == 2


def test_missing_optional_fields_stay_unknown() -> None:
    report = parse_report(MINT, {"mint": MINT})

    assert (report.creator, report.supply, report.creator_pct) == (None, None, None)
    assert report.score_normalised is None
    assert (report.risks, report.insider_pct) == ((), Decimal(0))


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"error": "invalid token mint"}, "invalid token mint"),
        ({"mint": "not-a-mint"}, "relatório inválido"),
        ({"mint": MINT, "creatorBalance": -1}, "relatório inválido"),
        ([], "relatório inválido"),
        ({"mint": CREATOR}, "outro mint"),
    ],
)
def test_bad_reports_fail_only_this_token(raw: object, message: str) -> None:
    with pytest.raises(ProviderResponseError, match=message):
        parse_report(MINT, raw)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _client(handler: Any, clock: Clock | None = None) -> tuple[RugCheckClient, httpx.AsyncClient]:
    http = build_client(5, transport=httpx.MockTransport(handler))
    client = RugCheckClient(RUGCHECK, http, RateLimiter(600), monotonic=clock or Clock())
    return client, http


async def test_fetches_report_url_and_caches_it() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(200, content=FIXTURE.read_bytes())

    clock = Clock()
    client, http = _client(handler, clock)
    async with http:
        first = await client.report(MINT)
        clock.now += RUGCHECK.cache_seconds - 1
        assert await client.report(MINT) is first  # ainda no cache
        clock.now += 1
        await client.report(MINT)  # cache vencido: busca de novo

    assert urls == [f"{RUGCHECK.base_url}/tokens/{MINT}/report"] * 2
    assert client.requests_made == 2


async def test_invalid_mint_is_a_request_error() -> None:
    def handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid token mint"})

    client, http = _client(handler)
    async with http:
        with pytest.raises(ProviderResponseError, match="HTTP 400"):
            await client.report(MINT)

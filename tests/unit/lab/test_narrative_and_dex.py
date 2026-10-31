import json
import sqlite3
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from botsolana.lab.config import DexConfig
from botsolana.lab.dex import fetch_orders, parse_orders
from botsolana.lab.metadata import normalize_twitter, twitter_kind
from botsolana.lab.narrative import NarrativeTracker
from botsolana.providers.http import ProviderError, RateLimiter

from .helpers import TEST_STRATEGY, FakeCurve
from .test_engine import T0, _engine, _pump
from .test_migrated_and_delay import _config

DEX = DexConfig(base_url="https://dex.example")
WINDOW = timedelta(minutes=30)

# ---------------------------------------------------------------- A: tipo do link


@pytest.mark.parametrize(
    ("link", "kind"),
    [
        ("https://x.com/elonmusk/status/1984", "tweet"),
        ("https://twitter.com/i/web/status/1984?s=20", "tweet"),
        ("https://x.com/i/communities/1977", "comunidade"),
        ("https://www.x.com/AbcToken/", "perfil"),
        ("https://x.com/search?q=abc", "outro"),
        ("https://tiktok.com/@abc", "outro"),
        ("", "nenhum"),
    ],
)
def test_twitter_kind(link: str, kind: str) -> None:
    assert twitter_kind(normalize_twitter(link) if link else "") == kind


# ---------------------------------------------------------------- B: onda de narrativa


def test_narrative_counts_same_and_similar_names_before_the_entry() -> None:
    tracker = NarrativeTracker(WINDOW)
    tracker.add(T0, "m1", "ELON", "Elon Musk")
    tracker.add(T0 + timedelta(minutes=1), "m2", "elon ", "Elon")
    tracker.add(T0 + timedelta(minutes=2), "m3", "ELONGUY", "The Guy")  # contém ELON
    tracker.add(T0 + timedelta(minutes=3), "m4", "MUSKY", "Musk Dog")  # palavra "musk"
    tracker.add(T0 + timedelta(minutes=4), "m5", "CAT", "Cat Coin")  # sem relação
    now = T0 + timedelta(minutes=5)
    first = tracker.snapshot("m1", "ELON", "Elon Musk", now)
    assert first == {
        "narrativa_mesmo_nome": "1",
        "narrativa_parecidos": "2",
        "narrativa_primeiro": "1",
    }
    second = tracker.snapshot("m2", "elon ", "Elon", now)
    assert second["narrativa_primeiro"] == "0"
    assert tracker.snapshot("m5", "CAT", "Cat Coin", now)["narrativa_parecidos"] == "0"


def test_narrative_ignores_short_symbols_and_stopwords() -> None:
    tracker = NarrativeTracker(WINDOW)
    tracker.add(T0, "m1", "AI", "Pump Token")
    tracker.add(T0, "m2", "AIX", "Official Coin")
    snap = tracker.snapshot("m2", "AIX", "Official Coin", T0)
    assert snap["narrativa_parecidos"] == "0"  # "AI" é curto e as palavras são genéricas


def test_narrative_forgets_tokens_outside_the_window() -> None:
    tracker = NarrativeTracker(WINDOW)
    tracker.add(T0, "m1", "ELON", "")
    late = T0 + WINDOW + timedelta(seconds=1)
    assert tracker.snapshot("m2", "ELON", "", late) == {
        "narrativa_mesmo_nome": "0",
        "narrativa_parecidos": "0",
        "narrativa_primeiro": "1",
    }


def _metrics(tmp_path: Path, mint: str) -> dict[str, str]:
    raw = (
        sqlite3.connect(tmp_path / "lab.sqlite")
        .execute("SELECT entry_metrics FROM positions WHERE mint = ?", (mint,))
        .fetchone()[0]
    )
    metrics: dict[str, str] = json.loads(raw)
    return metrics


def test_engine_records_the_narrative_wave_at_entry(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path, _config(padre_soon=TEST_STRATEGY))
    mints = []
    for n in range(2):
        fake = FakeCurve(f"Mint{n}" + "1" * 39, clock.at, symbol="ELON")
        engine.on_event(replace(fake.create(), name="Elon"), clock.at)
        _pump(engine, clock, fake, 31)
        mints.append(fake.mint)
    first, copy = _metrics(tmp_path, mints[0]), _metrics(tmp_path, mints[1])
    assert (first["narrativa_mesmo_nome"], first["narrativa_primeiro"]) == ("0", "1")
    assert (copy["narrativa_mesmo_nome"], copy["narrativa_primeiro"]) == ("1", "0")


# ---------------------------------------------------------------- C: DexScreener


def test_parse_orders_with_a_paid_profile_and_boosts() -> None:
    raw = {
        "orders": [
            {"type": "tokenProfile", "status": "approved", "paymentTimestamp": 1},
            {"type": "tokenAd", "status": "cancelled", "paymentTimestamp": 2},
        ],
        "boosts": [{"amount": 10}, {"amount": 5}],
    }
    assert parse_orders(raw) == {
        "dex": "ok",
        "dex_perfil_pago": "1",
        "dex_pedidos": "tokenAd:cancelled,tokenProfile:approved",
        "dex_boosts": "15",
    }


def test_parse_orders_without_anything_paid() -> None:
    fields = parse_orders({"orders": [], "boosts": []})
    assert (fields["dex_perfil_pago"], fields["dex_pedidos"], fields["dex_boosts"]) == (
        "0",
        "nenhum",
        "0",
    )
    rejected = {"orders": [{"type": "tokenProfile", "status": "rejected"}]}
    assert parse_orders(rejected)["dex_perfil_pago"] == "0"


def test_parse_orders_refuses_an_unexpected_format() -> None:
    with pytest.raises(ProviderError):
        parse_orders({"orders": "nada"})


async def test_fetch_orders_calls_the_configured_host() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"orders": [], "boosts": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fields = await fetch_orders("MintX", DEX, client, RateLimiter(6000))
    assert seen == ["https://dex.example/orders/v1/solana/MintX"]
    assert fields["dex"] == "ok"


def test_dex_config_requires_https() -> None:
    with pytest.raises(ValidationError):
        DexConfig(base_url="http://dex.example")


def test_engine_requests_dex_once_and_keeps_the_metadata(tmp_path: Path) -> None:
    config = _config(a=TEST_STRATEGY, b=TEST_STRATEGY).model_copy(update={"dexscreener": DEX})
    engine, clock = _engine(tmp_path, config)
    fake = FakeCurve("Mint1" + "1" * 39, clock.at)
    engine.on_event(fake.create(), clock.at)
    _pump(engine, clock, fake, 31)
    assert engine.take_dex_requests() == {fake.mint}  # um pedido para as duas estratégias
    assert engine.take_dex_requests() == set()
    engine.on_metadata(fake.mint, {"metadata": "ok", "tem_twitter": "1"})
    engine.on_dex(fake.mint, {"dex": "ok", "dex_perfil_pago": "1"})
    metrics = _metrics(tmp_path, fake.mint)
    assert (metrics["tem_twitter"], metrics["dex_perfil_pago"]) == ("1", "1")


def test_round_7_lab_yaml_turns_on_the_new_records() -> None:
    from botsolana.lab.config import load_lab_config

    from .helpers import ROOT

    config = load_lab_config(ROOT / "config" / "lab.rodada7.yaml")
    assert config.dexscreener is not None
    assert config.dexscreener.base_url == "https://api.dexscreener.com"
    assert config.tracking.narrative_window_minutes == 30
    assert config.metadata is not None

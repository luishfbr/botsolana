import json
import sqlite3
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from botsolana.lab.chain.pumpfun import CurveCreate, Migration, events_from_logs
from botsolana.lab.config import LabConfig, MetadataConfig, TrackingConfig
from botsolana.lab.ledger import Ledger
from botsolana.lab.metadata import (
    SocialTracker,
    extract_cid,
    fetch_metadata,
    normalize_twitter,
    parse_links,
    uri_host,
)
from botsolana.lab.strategies import entry_blockers
from botsolana.lab.wallet import Wallet
from botsolana.providers.http import ProviderError, RateLimiter

from .helpers import LAB_CONFIG, TEST_STRATEGY, FakeCurve
from .test_engine import MINT, T0, _engine, _pump
from .test_migrated_and_delay import H1, _config, _migrate, _pool_trade
from .test_pumpfun import FIXTURES

D = Decimal
CID = "QmdR4go9ymU7APCt58qTe6w345KWYmJc5x5Gc8DoxyBPhQ"
METADATA = MetadataConfig(gateways=("https://gw1.example/ipfs/", "https://gw2.example/ipfs/"))

# ---------------------------------------------------------------- limites do dia


def test_wallet_day_limits() -> None:
    wallet = Wallet(strategy="s", cash=D(5))
    assert wallet.check_day_limits(D(4), D(10), D(5)) is None  # dia ainda não começou
    wallet.roll_day(T0.date(), D(5))
    assert wallet.check_day_limits(D("4.6"), D(10), D(5)) is None  # -8%
    assert wallet.check_day_limits(D("4.5"), D(10), D(5)) == "stop_do_dia"  # -10%
    assert "limite do dia (stop_do_dia)" in wallet.blockers("x", D(0), LAB_CONFIG.wallet)
    assert wallet.roll_day(T0.date(), D(5)) is False  # mesmo dia: continua parada
    assert wallet.day_stop == "stop_do_dia"
    wallet.roll_day(T0.date() + timedelta(days=1), D("4.5"))
    assert wallet.day_stop is None
    assert wallet.check_day_limits(D("4.725"), D(10), D(5)) == "alvo_do_dia"  # +5%


def _limited() -> LabConfig:
    limited = TEST_STRATEGY.model_copy(
        update={"daily_stop_loss_pct": D(10), "daily_take_profit_pct": D(5)}
    )
    return _config(limitada=limited, livre=TEST_STRATEGY)


def test_day_target_blocks_entries_until_midnight_in_brasilia(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path, _limited())
    engine.tick()  # começa o dia (T0 = 09:00 em Brasília)
    engine.wallets["limitada"].cash += D("0.3")  # +6% no dia
    engine.wallets["livre"].cash += D("0.3")
    engine.tick()
    assert engine.wallets["limitada"].day_stop == "alvo_do_dia"
    assert engine.wallets["livre"].day_stop is None  # sem limite configurado
    fake = FakeCurve(MINT, clock.at)
    engine.on_event(fake.create(), clock.at)
    _pump(engine, clock, fake, 31)
    assert MINT not in engine.wallets["limitada"].open
    assert MINT in engine.wallets["livre"].open
    clock.at = T0.replace(hour=2) + timedelta(days=1)  # 23:00 em Brasília: mesmo dia
    engine.tick()
    assert engine.wallets["limitada"].day_stop == "alvo_do_dia"
    clock.at = T0.replace(hour=3, minute=1) + timedelta(days=1)  # 00:01 em Brasília
    engine.tick()
    assert engine.wallets["limitada"].day_stop is None


# ---------------------------------------------------------------- termômetro


def test_market_stats_rates_and_reached_share() -> None:
    ledger = Ledger(TrackingConfig(max_token_age_minutes=60, stale_minutes=10, history_minutes=10))
    for n in range(4):  # 4 tokens criados há 10 min; só o primeiro sobe até ~$9k
        fake = FakeCurve(f"M{n}" + "1" * 41, T0)
        ledger.apply(fake.create(), T0)
        if n == 0:
            ledger.apply(fake.buy("a", D(40), T0), T0)
    ledger.apply(Migration(mint="x", pool="p", timestamp=0), T0)
    now = T0 + timedelta(minutes=6)
    stats = ledger.market(now, D(200), D(9000))
    assert stats.creations_per_min == D("0.4")  # 4 em 10 min
    assert stats.migrations_per_min == D("0.1")
    assert stats.volume_sol_per_min > D(3)
    assert stats.reached_pct == D(25)
    later = ledger.market(T0 + timedelta(minutes=31), D(200), D(9000))
    assert later.creations_per_min == 0
    assert later.reached_pct is None  # coorte de 5 a 30 min vazia


def test_entry_metrics_carry_the_market_thermometer(tmp_path: Path) -> None:
    engine, clock = _engine(tmp_path, _config(padre_soon_fast_exit=TEST_STRATEGY))
    fake = FakeCurve(MINT, clock.at)
    engine.on_event(fake.create(), clock.at)
    _pump(engine, clock, fake, 31)
    raw = sqlite3.connect(tmp_path / "lab.sqlite").execute(
        "SELECT entry_metrics FROM positions"
    ).fetchone()[0]  # fmt: skip
    metrics = json.loads(raw)
    assert D(metrics["mercado_criacoes_min"]) == D("0.1")
    assert D(metrics["mercado_volume_sol_min"]) > 0
    assert "mercado_ref_n" not in metrics  # a referência ainda não fechou trades


# ---------------------------------------------------------------- H1


def test_h1_waits_the_minimum_after_migration(tmp_path: Path) -> None:
    engine, clock = _migrate(tmp_path, _config(h1=H1))
    engine.on_event(_pool_trade("p", 80, 1), clock.at)  # primeiro trade no pool
    token = engine.ledger.tokens[MINT]
    filters = H1.entry.model_copy(update={"min_minutes_since_migration": D(1)})
    early = entry_blockers(token, filters, clock.at + timedelta(seconds=3), D(200), "migrated")
    assert any("min_desde_migracao" in b and "<" in b for b in early)
    late = entry_blockers(token, filters, clock.at + timedelta(minutes=2), D(200), "migrated")
    assert not any("min_desde_migracao" in b for b in late)


# ---------------------------------------------------------------- metadata


def test_create_event_keeps_the_uri() -> None:
    events, _ = events_from_logs(FIXTURES["create_sol"])
    create = next(e for e in events if isinstance(e, CurveCreate))
    assert extract_cid(create.uri) is not None


@pytest.mark.parametrize(
    ("uri", "cid"),
    [
        (f"https://ipfs.io/ipfs/{CID}", CID),
        (f"ipfs://{CID}", CID),
        (f"https://x.mypinata.cloud/ipfs/{CID}?a=1", CID),
        ("https://ipfs.io/ipfs/bafkreidioahansch6pebkxyipkeg6dx35f735lsfrqk6leysevp5ktlk3y",
         "bafkreidioahansch6pebkxyipkeg6dx35f735lsfrqk6leysevp5ktlk3y"),
        ("https://evil.example/meta.json", None),
        (f"https://ipfs.io/ipfs/{CID}../../etc", None),
        ("", None),
    ],
)  # fmt: skip
def test_extract_cid(uri: str, cid: str | None) -> None:
    assert extract_cid(uri) == cid


def test_uri_host_is_only_recorded() -> None:
    assert uri_host("https://metadata.j7tracker.io/metadata/b9.json") == "metadata.j7tracker.io"
    assert uri_host("https://IPFS.io/ipfs/x") == "ipfs.io"
    assert uri_host("not a url") == "?"
    assert uri_host("https://ev il.com/") == "?"


def test_normalize_twitter() -> None:
    assert normalize_twitter("https://x.com/Foo/") == "twitter.com/foo"
    assert normalize_twitter("www.twitter.com/foo?s=20") == "twitter.com/foo"


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler, follow_redirects=False)


async def test_fetch_uses_only_the_configured_gateways() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "gw1.example":
            return httpx.Response(500)
        return httpx.Response(200, json={"twitter": "https://x.com/abc", "website": ""})

    async with _client(httpx.MockTransport(handler)) as client:
        raw = await fetch_metadata(CID, METADATA, client, RateLimiter(6000))
    assert seen == [f"https://gw1.example/ipfs/{CID}", f"https://gw2.example/ipfs/{CID}"]
    meta = parse_links(raw)
    assert meta.twitter == "https://x.com/abc"


async def test_fetch_refuses_a_large_response() -> None:
    config = METADATA.model_copy(update={"gateways": ("https://gw1.example/ipfs/",)})
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, content=b"x" * 70_000))
    async with _client(transport) as client:
        with pytest.raises(ProviderError, match="grande demais"):
            await fetch_metadata(CID, config, client, RateLimiter(6000))


async def test_fetch_fails_when_every_gateway_fails() -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(429))
    async with _client(transport) as client:
        with pytest.raises(ProviderError, match="HTTP 429"):
            await fetch_metadata(CID, METADATA, client, RateLimiter(6000))


def test_metadata_with_a_wrong_type_is_refused() -> None:
    with pytest.raises(ProviderError):
        parse_links({"twitter": ["not", "a", "string"]})


def test_social_tracker_counts_reused_twitter() -> None:
    tracker = SocialTracker()
    first = tracker.fields("m1", parse_links({"twitter": "https://x.com/abc"}))
    second = tracker.fields("m2", parse_links({"twitter": "https://twitter.com/ABC/"}))
    none = tracker.fields("m3", parse_links({"telegram": "https://t.me/x"}))
    assert first["twitter_reutilizado"] == "0"
    assert second["twitter_reutilizado"] == "1"
    assert none == {
        "metadata": "ok",
        "tem_twitter": "0",
        "tem_telegram": "1",
        "tem_site": "0",
        "twitter_reutilizado": "0",
        "twitter_tipo": "nenhum",
    }


def test_engine_requests_metadata_and_merges_the_answer(tmp_path: Path) -> None:
    config = _config(padre_soon=TEST_STRATEGY).model_copy(update={"metadata": METADATA})
    engine, clock = _engine(tmp_path, config)
    fake = FakeCurve(MINT, clock.at)
    engine.on_event(replace(fake.create(), uri=f"https://ipfs.io/ipfs/{CID}"), clock.at)
    _pump(engine, clock, fake, 31)
    assert engine.take_metadata_requests() == {MINT: f"https://ipfs.io/ipfs/{CID}"}
    assert engine.take_metadata_requests() == {}
    engine.on_metadata(MINT, {"metadata": "ok", "tem_twitter": "1"})
    raw = sqlite3.connect(tmp_path / "lab.sqlite").execute(
        "SELECT entry_metrics FROM positions"
    ).fetchone()[0]  # fmt: skip
    metrics = json.loads(raw)
    assert metrics["tem_twitter"] == "1"
    assert "mcap_usd" in metrics  # os campos antigos continuam


def test_active_lab_yaml_is_round_7() -> None:
    from .helpers import REAL_CONFIG, ROOT

    config = REAL_CONFIG
    assert config.metadata is not None
    assert (ROOT / "config" / "lab.yaml").read_text(encoding="utf-8") == (
        ROOT / "config" / "lab.rodada7.yaml"
    ).read_text(encoding="utf-8")
    assert set(config.strategies) == {
        "padre_soon_fast_exit",
        "padre_soon_principal",
        "soon_vencedoras",
        "migrated_h1",
        "estabelecidos",
    }
    for control in ("padre_soon_fast_exit", "soon_vencedoras", "migrated_h1"):
        assert config.stop_below_for(control) == D(0)
        assert config.strategies[control].daily_stop_loss_pct is None
    for main in ("padre_soon_principal", "estabelecidos"):
        strategy = config.strategies[main]
        assert (strategy.daily_stop_loss_pct, strategy.daily_take_profit_pct) == (D(10), D(5))
        assert config.stop_below_for(main) == config.wallet.stop_below_sol
    principal = config.strategies["padre_soon_principal"]
    assert (principal.max_entries_per_name, principal.name_reentry_after) == (2, "win")

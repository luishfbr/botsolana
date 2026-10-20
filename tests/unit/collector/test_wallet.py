from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from botsolana.collector.wallet import WatchedWalletImporter
from botsolana.core.config import WatchedWalletConfig
from botsolana.providers.base import SignatureInfo, WalletTransactionData
from botsolana.providers.http import ProviderError

WALLET = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
T0 = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
CONFIG = WatchedWalletConfig(
    address=WALLET, poll_seconds=300, signatures_page_size=2, max_pages_per_poll=3
)


def _sig(n: int) -> str:
    return str(n) * 87 + "A"


class Source:
    """Histórico simulado: `history` vai da assinatura mais nova para a mais antiga."""

    def __init__(self, history: list[str], unavailable: set[str] | None = None) -> None:
        self.history = history
        self.unavailable = unavailable or set()
        self.calls: list[dict[str, Any]] = []

    async def signatures(
        self, address: str, *, limit: int, before: str | None = None, until: str | None = None
    ) -> list[SignatureInfo]:
        self.calls.append({"before": before, "until": until})
        start = self.history.index(before) + 1 if before else 0
        stop = self.history.index(until) if until else len(self.history)
        page = self.history[start:stop][:limit]
        return [SignatureInfo(signature=s, slot=1, block_time=T0) for s in page]

    async def wallet_transaction(self, signature: str, wallet: str) -> WalletTransactionData | None:
        if signature in self.unavailable:
            return None
        return WalletTransactionData(
            signature=signature,
            slot=1,
            block_time=T0,
            succeeded=True,
            fee_sol=Decimal("0.000005"),
            sol_delta=Decimal("-0.000005"),
            token_deltas=(),
            raw={},
        )


class Rates:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def sol_brl(self) -> Decimal:
        if self.fail:
            raise ProviderError("sem cotação")
        return Decimal("850")


class Repo:
    def __init__(self) -> None:
        self.saved: list[str] = []

    async def latest_wallet_signature(self, wallet: str) -> str | None:
        return self.saved[-1] if self.saved else None

    async def save_wallet_transaction(
        self, wallet: str, tx: WalletTransactionData, *, sol_brl_rate: Decimal
    ) -> bool:
        self.saved.append(tx.signature)
        return True


def _importer(source: Source, repo: Repo, rates: Rates | None = None) -> WatchedWalletImporter:
    return WatchedWalletImporter(WALLET, CONFIG, source, rates or Rates(), repo)  # type: ignore[arg-type]


async def test_imports_oldest_first_across_pages() -> None:
    source, repo = Source([_sig(5), _sig(4), _sig(3)]), Repo()
    assert await _importer(source, repo).import_new() == 3
    assert repo.saved == [_sig(3), _sig(4), _sig(5)]
    assert source.calls[1]["before"] == _sig(4)  # 2ª página continua da última assinatura


async def test_next_poll_starts_after_latest_imported() -> None:
    source, repo = Source([_sig(1)]), Repo()
    importer = _importer(source, repo)
    await importer.import_new()
    source.history = [_sig(2), _sig(1)]
    assert await importer.import_new() == 1
    assert source.calls[-1]["until"] == _sig(1)
    assert repo.saved == [_sig(1), _sig(2)]


async def test_nothing_new_does_not_fetch_rate() -> None:
    assert await _importer(Source([]), Repo(), Rates(fail=True)).import_new() == 0


async def test_stops_at_unavailable_transaction_to_keep_order() -> None:
    source, repo = Source([_sig(3), _sig(2), _sig(1)], unavailable={_sig(2)}), Repo()
    assert await _importer(source, repo).import_new() == 1
    assert repo.saved == [_sig(1)]


async def test_history_is_capped_per_poll() -> None:
    source, repo = Source([_sig(n) for n in range(9, 0, -1)]), Repo()
    assert await _importer(source, repo).import_new() == 6  # 3 páginas de 2
    assert repo.saved[-1] == _sig(9)


async def test_run_survives_provider_errors() -> None:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise RuntimeError("fim do teste")

    importer = WatchedWalletImporter(
        WALLET,
        CONFIG,
        Source([_sig(1)]),
        Rates(fail=True),
        Repo(),
        sleep=sleep,  # type: ignore[arg-type]
    )
    with pytest.raises(RuntimeError, match="fim do teste"):
        await importer.run()
    assert sleeps == [300, 300]

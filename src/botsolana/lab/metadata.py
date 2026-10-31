"""Metadata do token (links sociais), só para registro (ADR 0027).

A URI gravada na criação do token vem da blockchain e não é confiável. Por isso:

- só o CID do IPFS é extraído dela; URI sem CID não é buscada (`fora_ipfs`). Em 30/10,
  ~25% dos tokens novos usavam o servidor de uma ferramenta de lançamento
  (`metadata.j7tracker.io`, `meta.uxento.io`): o nome do host é gravado
  (`metadata_host`), mas nunca acessado;
- a busca vai sempre para os gateways fixos de `metadata.gateways` no `lab.yaml`,
  só https e sem seguir redirecionamentos;
- a resposta é lida até `max_bytes` e validada com Pydantic.

O resultado entra no `entry_metrics` das posições do token (`tem_twitter`,
`tem_telegram`, `tem_site`, `twitter_reutilizado`, `twitter_tipo`, `metadata`). A
compra não espera pela busca.

`twitter_tipo` (ADR 0029) diz para onde aponta o link do twitter: `tweet` (um post
específico, em geral a origem da narrativa), `comunidade`, `perfil`, `outro` (link que
não é do twitter) ou `nenhum`.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from botsolana.core.logging import get_logger
from botsolana.lab.config import MetadataConfig
from botsolana.providers.http import ProviderError, RateLimiter, build_client

log = get_logger(__name__)

# CIDv0 (Qm + base58, 46 caracteres) ou CIDv1 em base32 (b + minúsculas e 2-7).
_CID = re.compile(r"(?:ipfs://|/ipfs/)(Qm[1-9A-HJ-NP-Za-km-z]{44}|b[a-z2-7]{20,120})(?:[/?#]|$)")
_TWITTER_HOSTS = ("https://", "http://", "www.", "mobile.")
_HOST = re.compile(r"^[a-z0-9.-]{1,80}$")
POLL_SECONDS = 0.5

Fields = dict[str, str]


class _Metadata(BaseModel):
    model_config = ConfigDict(extra="ignore")
    twitter: str | None = None
    telegram: str | None = None
    website: str | None = None


def extract_cid(uri: str) -> str | None:
    match = _CID.search(uri.strip())
    return match.group(1) if match else None


def uri_host(uri: str) -> str:
    """Host da URI, só para registro; "?" se não for um host válido."""
    try:
        host = (urlsplit(uri.strip()).hostname or "").lower()
    except ValueError:
        return "?"
    return host if _HOST.match(host) else "?"


def normalize_twitter(link: str) -> str:
    """Mesma conta escrita de jeitos diferentes vira a mesma chave."""
    text = link.strip().lower()
    for prefix in _TWITTER_HOSTS:
        text = text.removeprefix(prefix)
    text = text.replace("x.com/", "twitter.com/")
    return text.split("?", 1)[0].split("#", 1)[0].rstrip("/")


def twitter_kind(normalized: str) -> str:
    """Tipo do link já passado por `normalize_twitter`."""
    if not normalized:
        return "nenhum"
    if not normalized.startswith("twitter.com/"):
        return "outro"
    parts = [p for p in normalized.removeprefix("twitter.com/").split("/") if p]
    if "status" in parts[:-1]:
        return "tweet"
    if parts[:2] == ["i", "communities"]:
        return "comunidade"
    if len(parts) == 1 and parts[0] not in ("i", "home", "search", "hashtag"):
        return "perfil"
    return "outro"


def parse_links(raw: object) -> _Metadata:
    try:
        meta = _Metadata.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("metadata: formato inesperado") from exc
    return meta


async def fetch_metadata(
    cid: str, config: MetadataConfig, client: httpx.AsyncClient, limiter: RateLimiter
) -> object:
    """JSON do metadata, tentando cada gateway uma vez."""
    errors: list[str] = []
    for gateway in config.gateways:
        await limiter.acquire()
        try:
            async with client.stream("GET", gateway + cid) as response:
                if response.status_code != 200:
                    errors.append(f"HTTP {response.status_code}")
                    continue
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > config.max_bytes:
                        raise ProviderError("metadata: resposta grande demais")
        except httpx.TransportError as exc:
            errors.append(type(exc).__name__)
            continue
        try:
            raw: object = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            errors.append("JSON inválido")
            continue
        return raw
    raise ProviderError("metadata: " + "; ".join(errors))


class SocialTracker:
    """Transforma o metadata em campos e conta twitter repetido entre tokens."""

    def __init__(self) -> None:
        self._twitter_mints: dict[str, set[str]] = {}

    def fields(self, mint: str, meta: _Metadata) -> Fields:
        twitter = normalize_twitter(meta.twitter) if meta.twitter else ""
        reused = 0
        if twitter:
            mints = self._twitter_mints.setdefault(twitter, set())
            mints.add(mint)
            reused = len(mints) - 1
            if len(self._twitter_mints) > 50_000:
                self._twitter_mints.clear()
        return {
            "metadata": "ok",
            "tem_twitter": "1" if twitter else "0",
            "tem_telegram": "1" if meta.telegram and meta.telegram.strip() else "0",
            "tem_site": "1" if meta.website and meta.website.strip() else "0",
            "twitter_reutilizado": str(reused),
            "twitter_tipo": twitter_kind(twitter),
        }


async def metadata_loop(
    get_config: Callable[[], MetadataConfig | None],
    take_requests: Callable[[], dict[str, str]],
    deliver: Callable[[str, Fields], None],
) -> None:
    """Busca o metadata dos tokens pedidos pelo motor, um por vez, com rate limit."""
    tracker = SocialTracker()
    # Cliente e limite refeitos quando a configuração muda (lab.yaml recarregado).
    session: tuple[MetadataConfig, httpx.AsyncClient, RateLimiter] | None = None
    try:
        while True:
            config = get_config()
            if config is None:
                take_requests()  # desligado: descarta os pedidos
                await asyncio.sleep(POLL_SECONDS)
                continue
            if session is None or session[0] != config:
                if session is not None:
                    await session[1].aclose()
                session = (
                    config,
                    build_client(config.timeout_seconds),
                    RateLimiter(config.per_minute),
                )
            _, client, limiter = session
            for mint, uri in take_requests().items():
                host = {"metadata_host": uri_host(uri)}
                cid = extract_cid(uri)
                if cid is None:
                    deliver(mint, {"metadata": "fora_ipfs"} | host)
                    continue
                try:
                    meta = parse_links(await fetch_metadata(cid, config, client, limiter))
                except ProviderError as exc:
                    log.warning("lab_metadata_failed", mint=mint, error=str(exc))
                    deliver(mint, {"metadata": "falhou"} | host)
                    continue
                deliver(mint, tracker.fields(mint, meta) | host)
            await asyncio.sleep(POLL_SECONDS)
    finally:
        if session is not None:
            await session[1].aclose()

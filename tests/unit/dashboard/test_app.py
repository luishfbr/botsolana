"""O painel por HTTP: login, sessão, CSRF e headers de segurança."""

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from argon2 import PasswordHasher
from pydantic import SecretStr

from botsolana.core.clock import FrozenClock
from botsolana.dashboard.app import (
    LOGIN_CSRF_COOKIE,
    SECURITY_HEADERS,
    SESSION_COOKIE,
    DashboardDeps,
    create_app,
)
from botsolana.dashboard.auth import LoginLimiter, PasswordVerifier, SessionStore
from tests.unit.dashboard.fakes import FakeReader, app_config
from tests.unit.dashboard.test_auth import CONFIG

PASSWORD = "senha-forte-de-teste-123"  # noqa: S105 - só para o teste
T0 = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
FAST = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(T0)


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
async def client(clock: FrozenClock, reader: FakeReader) -> AsyncIterator[httpx.AsyncClient]:
    deps = DashboardDeps(
        config=app_config(),
        clock=clock,
        sessions=SessionStore(CONFIG, clock),
        limiter=LoginLimiter(CONFIG, clock),
        verifier=PasswordVerifier(SecretStr(FAST.hash(PASSWORD)), FAST),
        reader=reader,
    )
    transport = httpx.ASGITransport(app=create_app(deps))
    # https: o cliente só devolve cookies `Secure` numa origem segura, como o navegador.
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as c:
        yield c


def _hidden_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


async def _login(client: httpx.AsyncClient, password: str = PASSWORD) -> httpx.Response:
    form = await client.get("/login")
    return await client.post(
        "/login", data={"password": password, "csrf_token": _hidden_csrf(form.text)}
    )


async def test_healthz_is_public_and_has_security_headers(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    for header, value in SECURITY_HEADERS.items():
        assert response.headers[header] == value
    assert "server" not in response.headers


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/operations",
        "/operations/live",
        "/wallet",
        "/pnl",
        "/pnl/trades.csv",
        "/screener",
        "/screener/sample.csv",
        "/screener/token/7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr",
        "/docs",
        "/openapi.json",
    ],
)
async def test_pages_require_login_and_api_docs_do_not_exist(
    client: httpx.AsyncClient, path: str
) -> None:
    response = await client.get(path)
    assert response.status_code in {303, 404}
    if response.status_code == 303:
        assert response.headers["location"] == "/login"


async def test_htmx_request_without_session_gets_hx_redirect(client: httpx.AsyncClient) -> None:
    response = await client.get("/operations/live", headers={"HX-Request": "true"})
    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


async def test_login_sets_hardened_session_cookie(client: httpx.AsyncClient) -> None:
    response = await _login(client)
    assert response.status_code == 303
    cookie = next(
        v for v in response.headers.get_list("set-cookie") if v.startswith(SESSION_COOKIE)
    )
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=strict" in cookie
    home = await client.get("/operations")
    assert home.status_code == 200
    assert "Sair" in home.text


async def test_login_without_csrf_cookie_is_rejected(client: httpx.AsyncClient) -> None:
    form = await client.get("/login")
    token = _hidden_csrf(form.text)
    client.cookies.delete(LOGIN_CSRF_COOKIE)
    response = await client.post("/login", data={"password": PASSWORD, "csrf_token": token})
    assert response.status_code == 403


async def test_wrong_password(client: httpx.AsyncClient) -> None:
    response = await _login(client, "errada")
    assert response.status_code == 401
    assert "Senha incorreta" in response.text
    assert SESSION_COOKIE not in client.cookies


async def test_lockout_blocks_even_the_right_password(
    client: httpx.AsyncClient, clock: FrozenClock
) -> None:
    for _ in range(CONFIG.login_max_failures):
        await _login(client, "errada")
    response = await _login(client)
    assert response.status_code == 429
    assert "Muitas tentativas" in response.text
    clock.advance(timedelta(minutes=CONFIG.login_lockout_minutes))
    assert (await _login(client)).status_code == 303


async def test_each_login_gets_a_new_session_id(client: httpx.AsyncClient) -> None:
    await _login(client)
    first = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    form = await client.get("/login")
    login_csrf = client.cookies[LOGIN_CSRF_COOKIE]
    client.cookies.clear()
    # O navegador ainda manda o id anterior junto com o login.
    response = await client.post(
        "/login",
        data={"password": PASSWORD, "csrf_token": _hidden_csrf(form.text)},
        headers={"Cookie": f"{SESSION_COOKIE}={first}; {LOGIN_CSRF_COOKIE}={login_csrf}"},
    )
    assert response.status_code == 303
    second = client.cookies[SESSION_COOKIE]
    assert first != second
    client.cookies.clear()
    old = await client.get("/operations", headers={"Cookie": f"{SESSION_COOKIE}={first}"})
    assert old.status_code == 303  # a sessão antiga foi encerrada


async def test_logout_requires_csrf(client: httpx.AsyncClient) -> None:
    await _login(client)
    assert (await client.post("/logout")).status_code == 403
    assert (await client.post("/logout", data={"csrf_token": "falso"})).status_code == 403
    assert (await client.get("/operations")).status_code == 200


async def test_logout_ends_the_session(client: httpx.AsyncClient) -> None:
    await _login(client)
    session_id = client.cookies[SESSION_COOKIE]
    token = _hidden_csrf((await client.get("/operations")).text)
    response = await client.post("/logout", headers={"X-CSRF-Token": token})
    assert response.status_code == 303
    client.cookies.set(SESSION_COOKIE, session_id)  # reusar o id não funciona
    assert (await client.get("/operations")).status_code == 303


async def test_idle_session_expires(client: httpx.AsyncClient, clock: FrozenClock) -> None:
    await _login(client)
    clock.advance(timedelta(minutes=CONFIG.session_idle_minutes + 1))
    assert (await client.get("/operations")).status_code == 303


async def test_vendored_scripts_are_served(client: httpx.AsyncClient) -> None:
    response = await client.get("/static/vendor/htmx.min.js")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"

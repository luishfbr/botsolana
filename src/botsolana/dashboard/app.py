"""Aplicação FastAPI do painel (RF6; ADR 0008).

Segurança (CLAUDE.md §6):
- toda página exige sessão, exceto `/login`, `/healthz` e os arquivos estáticos;
- cookies `HttpOnly`, `Secure` e `SameSite=Strict`;
- todo POST confere um token CSRF: o da sessão, ou, no login, um token em cookie
  próprio repetido no formulário;
- CSP só com recursos do próprio painel, sem scripts nem estilos inline;
- nenhuma página é guardada em cache.

Sem `from __future__ import annotations`: o FastAPI precisa avaliar as anotações
das rotas, e as dependências são funções locais de `create_app`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path as FilePath
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Form, HTTPException, Path, Query, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from botsolana import __version__
from botsolana.core.clock import Clock, to_local
from botsolana.core.config import AppConfig
from botsolana.core.enums import TradeMode
from botsolana.core.logging import get_logger
from botsolana.dashboard import formatting, views
from botsolana.dashboard.auth import (
    LoginLimiter,
    PasswordVerifier,
    Session,
    SessionStore,
    new_token,
    tokens_match,
)
from botsolana.dashboard.queries import DashboardReader

log = get_logger(__name__)

HERE = FilePath(__file__).resolve().parent
# Endereço base58 da Solana (32 a 44 caracteres), validado antes de chegar ao banco.
MINT_PATTERN = r"^[1-9A-HJ-NP-Za-km-z]{32,44}$"
# Semente padrão da amostra de revisão: o mesmo link sempre sorteia os mesmos tokens.
DEFAULT_SAMPLE_SEED = 1
SESSION_COOKIE = "botsolana_session"
LOGIN_CSRF_COOKIE = "botsolana_login_csrf"
CSRF_HEADER = "X-CSRF-Token"
CSRF_FIELD = "csrf_token"
LOGIN_CSRF_MAX_AGE_SECONDS = 600

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class LoginRequiredError(Exception):
    """Pedido sem sessão válida."""


class CsrfError(Exception):
    """POST sem token CSRF válido."""


@dataclass(frozen=True, slots=True)
class DashboardDeps:
    config: AppConfig
    clock: Clock
    sessions: SessionStore
    limiter: LoginLimiter
    verifier: PasswordVerifier
    reader: DashboardReader


def _format_local(moment: datetime | None) -> str:
    if moment is None:
        return "—"
    return to_local(moment).strftime("%d/%m/%Y %H:%M:%S")


def _set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name, value, max_age=max_age, httponly=True, secure=True, samesite="strict", path="/"
    )


def create_app(deps: DashboardDeps) -> FastAPI:
    app = FastAPI(
        title="botsolana",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["local_time"] = _format_local
    templates.env.filters["brl"] = formatting.brl
    templates.env.filters["sol"] = formatting.sol
    templates.env.filters["number"] = formatting.number
    templates.env.filters["pct"] = formatting.pct
    templates.env.filters["duration"] = formatting.duration
    templates.env.globals["EXIT_REASONS"] = formatting.EXIT_REASONS
    templates.env.globals["COST_KINDS"] = formatting.COST_KINDS
    templates.env.globals["TRADE_STATUS"] = formatting.TRADE_STATUS
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response

    @app.exception_handler(LoginRequiredError)
    async def login_required(request: Request, _exc: LoginRequiredError) -> Response:
        if request.headers.get("HX-Request"):
            # O HTMX não segue redirecionamento de página inteira; ele obedece este header.
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(CsrfError)
    async def csrf_failed(_request: Request, _exc: CsrfError) -> Response:
        log.warning("dashboard_csrf_rejected")
        return PlainTextResponse("Token CSRF inválido. Recarregue a página.", status_code=403)

    def current_session(request: Request) -> Session:
        session = deps.sessions.get(request.cookies.get(SESSION_COOKIE))
        if session is None:
            raise LoginRequiredError
        return session

    async def checked_session(
        request: Request, session: Annotated[Session, Depends(current_session)]
    ) -> Session:
        """Sessão de um POST: exige o token CSRF no header (HTMX) ou no formulário."""
        received = request.headers.get(CSRF_HEADER)
        if received is None:
            form = await request.form()
            value = form.get(CSRF_FIELD)
            received = value if isinstance(value, str) else None
        if not tokens_match(session.csrf_token, received):
            raise CsrfError
        return session

    def page(request: Request, name: str, session: Session | None, **context: Any) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            name,
            {
                "session": session,
                "dashboard": deps.config.dashboard,
                "version": __version__,
                **context,
            },
        )

    # ------------------------------------------------------------------ rotas públicas

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.get("/login", response_class=HTMLResponse)
    async def login_form(request: Request) -> Response:
        if deps.sessions.get(request.cookies.get(SESSION_COOKIE)) is not None:
            return RedirectResponse("/", status_code=303)
        return _login_page(request)

    def _login_page(request: Request, error: str | None = None, status: int = 200) -> Response:
        token = new_token()
        response = page(request, "login.html", None, login_csrf=token, error=error)
        response.status_code = status
        _set_cookie(response, LOGIN_CSRF_COOKIE, token, LOGIN_CSRF_MAX_AGE_SECONDS)
        return response

    @app.post("/login")
    async def login(
        request: Request,
        password: Annotated[str, Form(max_length=1024)],
        csrf_token: Annotated[str, Form(max_length=128)],
    ) -> Response:
        if not tokens_match(request.cookies.get(LOGIN_CSRF_COOKIE, ""), csrf_token):
            raise CsrfError
        locked_until = deps.limiter.locked_until()
        if locked_until is not None:
            log.warning("dashboard_login_locked")
            message = f"Muitas tentativas. Tente de novo depois de {_format_local(locked_until)}."
            return _login_page(request, message, status=429)
        if not deps.verifier.verify(password):
            deps.limiter.record_failure()
            log.warning("dashboard_login_failed")
            return _login_page(request, "Senha incorreta.", status=401)
        deps.limiter.record_success()
        # Sessão nova a cada login: um id anterior nunca vira sessão autenticada.
        old = request.cookies.get(SESSION_COOKIE)
        if old:
            deps.sessions.delete(old)
        session = deps.sessions.create()
        log.info("dashboard_login_ok")
        response = RedirectResponse("/", status_code=303)
        _set_cookie(response, SESSION_COOKIE, session.id, deps.sessions.max_age_seconds)
        response.delete_cookie(LOGIN_CSRF_COOKIE, path="/")
        return response

    # ------------------------------------------------------------------ rotas com sessão

    @app.post("/logout")
    async def logout(session: Annotated[Session, Depends(checked_session)]) -> Response:
        deps.sessions.delete(session.id)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/")
    async def home(_session: Annotated[Session, Depends(current_session)]) -> Response:
        return RedirectResponse("/operations", status_code=303)

    @app.get("/operations", response_class=HTMLResponse)
    async def operations(
        request: Request, session: Annotated[Session, Depends(current_session)]
    ) -> Response:
        view = await views.operations(deps.reader, deps.config, deps.clock.now())
        return page(request, "operations.html", session, view=view)

    @app.get("/operations/live", response_class=HTMLResponse)
    async def operations_live(
        request: Request, session: Annotated[Session, Depends(current_session)]
    ) -> Response:
        """Trecho atualizado pelo HTMX a cada `refresh_seconds`."""
        view = await views.operations(deps.reader, deps.config, deps.clock.now())
        return page(request, "_operations_live.html", session, view=view)

    @app.get("/wallet", response_class=HTMLResponse)
    async def wallet(
        request: Request, session: Annotated[Session, Depends(current_session)]
    ) -> Response:
        view = await views.wallet(deps.reader, deps.config)
        return page(request, "wallet.html", session, view=view)

    @app.get("/pnl", response_class=HTMLResponse)
    async def pnl(
        request: Request,
        session: Annotated[Session, Depends(current_session)],
        mode: Annotated[TradeMode, Query()] = TradeMode.PAPER,
    ) -> Response:
        view = await views.pnl(deps.reader, deps.config, mode)
        return page(request, "pnl.html", session, view=view)

    @app.get("/pnl/trades.csv")
    async def pnl_csv(
        _session: Annotated[Session, Depends(current_session)],
        mode: Annotated[TradeMode, Query()] = TradeMode.PAPER,
    ) -> Response:
        stamp = deps.clock.now().strftime("%Y%m%dT%H%M%SZ")
        return Response(
            await views.pnl_csv(deps.reader, mode),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="operacoes-{mode.value}-{stamp}.csv"'
            },
        )

    @app.get("/screener", response_class=HTMLResponse)
    async def screener(
        request: Request,
        session: Annotated[Session, Depends(current_session)],
        view_filter: Annotated[views.ScreenerFilter, Query(alias="filter")] = (
            views.ScreenerFilter.ALL
        ),
    ) -> Response:
        view = await views.screener(deps.reader, deps.config, view_filter)
        return page(request, "screener.html", session, view=view)

    @app.get("/screener/token/{mint}", response_class=HTMLResponse)
    async def screener_token(
        request: Request,
        session: Annotated[Session, Depends(current_session)],
        mint: Annotated[str, Path(pattern=MINT_PATTERN)],
    ) -> Response:
        view = await views.screener_token(deps.reader, mint)
        if view is None:
            raise HTTPException(status_code=404)
        return page(request, "screener_token.html", session, view=view)

    @app.get("/screener/sample.csv")
    async def screener_sample(
        _session: Annotated[Session, Depends(current_session)],
        seed: Annotated[int, Query(ge=0, le=2**31 - 1)] = DEFAULT_SAMPLE_SEED,
    ) -> Response:
        stamp = deps.clock.now().strftime("%Y%m%dT%H%M%SZ")
        return Response(
            await views.screener_sample_csv(deps.reader, deps.config, seed),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="revisao-screener-semente{seed}-{stamp}.csv"'
                )
            },
        )

    return app

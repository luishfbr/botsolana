"""Autenticação do painel: senha Argon2, limite de tentativas e sessões (ADR 0008).

- Um único usuário. O hash Argon2 vem do segredo `dashboard_password_hash`.
- Sessões ficam na memória do processo; o cookie leva só um id aleatório de
  256 bits. Reiniciar o painel desloga, e sair encerra a sessão no servidor.
- Cada sessão tem o seu token CSRF, comparado em tempo constante.
- O limite de tentativas é global: atrás do túnel SSH todos os pedidos chegam do
  mesmo IP, então contar por IP não diferenciaria nada.
"""

from __future__ import annotations

import hmac
import secrets
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from pydantic import SecretStr

from botsolana.core.clock import Clock
from botsolana.core.config import DashboardConfig

TOKEN_BYTES = 32


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def tokens_match(expected: str, received: str | None) -> bool:
    if not received:
        return False
    return hmac.compare_digest(expected.encode(), received.encode())


class PasswordVerifier:
    def __init__(self, password_hash: SecretStr, hasher: PasswordHasher | None = None) -> None:
        self._hash = password_hash
        self._hasher = hasher or PasswordHasher()
        # Valida o formato na inicialização: hash inválido impede o painel de subir.
        self._hasher.check_needs_rehash(self._hash.get_secret_value())

    def verify(self, password: str) -> bool:
        try:
            return self._hasher.verify(self._hash.get_secret_value(), password)
        except (VerificationError, InvalidHashError):
            return False


class LoginLimiter:
    """Bloqueia o login depois de muitas senhas erradas numa janela de tempo."""

    def __init__(self, config: DashboardConfig, clock: Clock) -> None:
        self._max = config.login_max_failures
        self._window = timedelta(minutes=config.login_window_minutes)
        self._lockout = timedelta(minutes=config.login_lockout_minutes)
        self._clock = clock
        self._failures: deque[datetime] = deque()
        self._locked_until: datetime | None = None

    def locked_until(self) -> datetime | None:
        now = self._clock.now()
        if self._locked_until is not None and now >= self._locked_until:
            self._locked_until = None
        return self._locked_until

    def record_failure(self) -> None:
        now = self._clock.now()
        self._failures.append(now)
        while self._failures and now - self._failures[0] > self._window:
            self._failures.popleft()
        if len(self._failures) >= self._max:
            self._locked_until = now + self._lockout
            self._failures.clear()

    def record_success(self) -> None:
        self._failures.clear()


@dataclass(slots=True)
class Session:
    id: str
    csrf_token: str
    created_at: datetime
    last_seen_at: datetime


class SessionStore:
    def __init__(self, config: DashboardConfig, clock: Clock) -> None:
        self._idle = timedelta(minutes=config.session_idle_minutes)
        self._max_age = timedelta(hours=config.session_max_hours)
        self._clock = clock
        self._sessions: dict[str, Session] = {}

    @property
    def max_age_seconds(self) -> int:
        return int(self._max_age.total_seconds())

    def create(self) -> Session:
        self._purge()
        now = self._clock.now()
        session = Session(new_token(), new_token(), created_at=now, last_seen_at=now)
        self._sessions[session.id] = session
        return session

    def get(self, session_id: str | None) -> Session | None:
        """Sessão válida (e renovada) ou `None` se não existir ou tiver expirado."""
        if not session_id:
            return None
        session = self._sessions.get(session_id)
        if session is None:
            return None
        now = self._clock.now()
        if self._expired(session, now):
            del self._sessions[session_id]
            return None
        session.last_seen_at = now
        return session

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def _expired(self, session: Session, now: datetime) -> bool:
        return now - session.last_seen_at > self._idle or now - session.created_at > self._max_age

    def _purge(self) -> None:
        now = self._clock.now()
        for session_id in [s.id for s in self._sessions.values() if self._expired(s, now)]:
            del self._sessions[session_id]

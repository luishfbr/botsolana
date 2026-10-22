"""Serviço do painel: `python -m botsolana.dashboard`.

Variáveis de ambiente: as de conexão ao banco (ver botsolana.db.session, papel
botsolana_dashboard, só SELECT), BOTSOLANA_CONFIG (caminho do config.yaml) e
BOTSOLANA_LOG_LEVEL (padrão INFO).
Segredo obrigatório: `dashboard_password_hash` (ver secrets/README.md).

Dentro do container o servidor escuta em todas as interfaces, porque é assim que
o Docker entrega as conexões. No host, o Compose publica a porta só em 127.0.0.1.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn
from argon2.exceptions import InvalidHashError

from botsolana.core.clock import SystemClock
from botsolana.core.config import ConfigError, load_config
from botsolana.core.logging import configure_logging, get_logger
from botsolana.core.secrets import SecretError, read_secret
from botsolana.dashboard.app import DashboardDeps, create_app
from botsolana.dashboard.auth import LoginLimiter, PasswordVerifier, SessionStore
from botsolana.dashboard.queries import DatabaseReader
from botsolana.db.session import DatabaseConfigError, create_engine

# Nome do arquivo de segredo, não a senha.
PASSWORD_HASH_SECRET = "dashboard_password_hash"  # noqa: S105  # nosec B105
# Só dentro do container; o host publica a porta em 127.0.0.1.
CONTAINER_HOST = "0.0.0.0"  # noqa: S104  # nosec B104

log = get_logger("botsolana.dashboard")


def main() -> int:
    configure_logging(service="dashboard", level=os.environ.get("BOTSOLANA_LOG_LEVEL", "INFO"))
    try:
        config = load_config(Path(os.environ.get("BOTSOLANA_CONFIG", "config/config.yaml")))
        verifier = PasswordVerifier(read_secret(PASSWORD_HASH_SECRET))
        engine = create_engine(application_name="botsolana-dashboard")
    except (ConfigError, DatabaseConfigError) as exc:
        log.error("invalid_config", error=str(exc))
        return 2
    except SecretError as exc:
        log.error("missing_secret", error=str(exc))
        return 2
    except InvalidHashError:
        log.error("invalid_password_hash", secret=PASSWORD_HASH_SECRET)
        return 2
    clock = SystemClock()
    dashboard = config.dashboard
    app = create_app(
        DashboardDeps(
            config=config,
            clock=clock,
            sessions=SessionStore(dashboard, clock),
            limiter=LoginLimiter(dashboard, clock),
            verifier=verifier,
            reader=DatabaseReader(engine),
        )
    )
    log.info("dashboard_started", port=dashboard.port)
    uvicorn.run(
        app,
        host=CONTAINER_HOST,
        port=dashboard.port,
        # Os eventos do painel saem no log JSON; o uvicorn só fala em caso de problema.
        log_config=None,
        log_level="warning",
        access_log=False,
        server_header=False,
        proxy_headers=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

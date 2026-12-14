# syntax=docker/dockerfile:1
#
# Imagem única do botsolana (ADR 0001): cada serviço roda um entrypoint
# diferente, escolhido pelo `command` no docker-compose.yml.
#
# Build:  docker compose build

# ---------------------------------------------------------------- builder
FROM ghcr.io/astral-sh/uv:0.13.15 AS uv
# A versão do Python acompanha `requires-python` do pyproject.toml e o uv.lock (3.12).
# O Dependabot só propõe patches da 3.12 (.github/dependabot.yml).
FROM python:3.12-slim AS builder

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_FROZEN=1

WORKDIR /app

# Dependências primeiro (camada em cache enquanto o uv.lock não mudar).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --no-dev --no-install-project

# Código do projeto.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --no-dev --no-editable

# ---------------------------------------------------------------- runtime
FROM python:3.12-slim AS runtime

# Usuário sem privilégios, com UID fixo (facilita permissões em volumes).
RUN groupadd --system --gid 10001 botsolana \
 && useradd --system --uid 10001 --gid botsolana --no-create-home --shell /usr/sbin/nologin botsolana

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BOTSOLANA_CONFIG=/app/config/config.yaml

WORKDIR /app
COPY --from=builder --chown=root:root /app/.venv /app/.venv
COPY --chown=root:root config ./config
COPY --chown=root:root alembic.ini ./alembic.ini
COPY --chown=root:root migrations ./migrations

# Código e configuração pertencem ao root e são só leitura para o processo.
USER botsolana

# Sem CMD padrão de propósito: o serviço precisa declarar o que roda.
ENTRYPOINT ["python", "-m"]

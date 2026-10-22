# botsolana

Sistema em Python que coleta dados de meme coins na Solana, filtra tokens com um checklist anti-golpe, opera em simulação (paper trading) e, só depois de aprovado pelos números, opera com uma banca real de R$ 200.

O objetivo é aprender e medir com honestidade se a estratégia tem expectativa positiva após custos.

> ⚠️ Projeto pessoal e educacional. Meme coins são extremamente arriscadas; a banca é dinheiro que o autor aceita perder integralmente. Nada aqui é recomendação de investimento.

## Status

| Fase | Conteúdo | Status |
| --- | --- | --- |
| 0 — Fundação | Estrutura, Docker, banco, coletor (RF1), painel básico (RF6) | 🚧 em andamento — coletor completo (detecção, mercado, holders via Helius, janelas); painel a seguir |
| 1 — Screener e alertas | RF2, RF5 | ⏳ |
| 2 — Paper trading | RF3 | ⏳ |
| 3 — Operação real | RF4 (15 dias) | ⏳ |

## Documentação

- [Requisitos](docs/requisitos.md)
- [Padrão de trabalho, Git e código](CLAUDE.md)
- [Política de segurança](SECURITY.md)
- [Decisões de arquitetura (ADRs)](docs/adr/)
- [Runbook: janelas de coleta e créditos da Helius](docs/runbooks/janelas-de-coleta.md)

## Como rodar

### Pré-requisitos

- Git
- Docker Desktop (no Windows, com o backend WSL 2)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) — ele instala o Python 3.12 sozinho se precisar

### Primeira vez

```bash
git clone https://github.com/luishfbr/botsolana.git
cd botsolana
git checkout fase-0-fundacao

uv sync                                   # ambiente de desenvolvimento
uv run python scripts/install_git_hooks.py  # pre-commit + bloqueio de push na main (ADR 0007)
uv run python scripts/generate_secrets.py # senhas do banco em secrets/ (não versionadas)
uv run python scripts/set_dashboard_password.py  # senha do painel (só o hash é gravado)

docker compose up -d --build             # banco, migrações, coletor e painel
docker compose ps                         # db, collector e dashboard devem ficar "healthy"
docker compose logs -f collector          # eventos do coletor, em JSON
```

### Conferindo o coletor

```bash
# Tokens detectados e lacunas de coleta (RF1.1 e RF1.5)
docker compose exec db psql -U postgres -d botsolana -c \
  "SELECT mint, detected_at FROM botsolana.tokens ORDER BY detected_at DESC LIMIT 10;"
docker compose exec db psql -U postgres -d botsolana -c \
  "SELECT component, started_at, ended_at, reason FROM botsolana.collector_gaps ORDER BY id;"
```

O `psql` pede a senha de administrador, que está em `secrets/db_admin_password`.

### Painel

Abra <http://127.0.0.1:8090> e entre com a senha do painel. São três abas: Operação (saúde do coletor e o gate da Fase 0), Carteira de teste e P&L. O painel só escuta em `127.0.0.1`. Acesso de outra máquina, só por túnel SSH. Detalhes em [docs/runbooks/painel.md](docs/runbooks/painel.md).

### Verificações locais

```bash
uv run pytest            # testes
uv run ruff check .      # lint
uv run mypy              # tipos
```

### Onde fica cada coisa

| Pasta | Conteúdo |
| --- | --- |
| `src/botsolana/` | Código (um pacote, um serviço por módulo) |
| `config/config.yaml` | Parâmetros de negócio versionados (sem segredos) |
| `secrets/` | Senhas e tokens locais — nunca versionados |
| `docker/` | Dockerfile e scripts de inicialização do banco |
| `docs/` | Requisitos e decisões de arquitetura (ADRs) |
| `tests/` | Testes unitários e de integração |

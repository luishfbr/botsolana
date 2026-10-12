# botsolana

Sistema em Python que coleta dados de meme coins na Solana, filtra tokens com um checklist anti-golpe, opera em simulação (paper trading) e, só depois de aprovado pelos números, opera com uma banca real de R$ 200.

O objetivo é aprender e medir com honestidade se a estratégia tem expectativa positiva após custos.

> ⚠️ Projeto pessoal e educacional. Meme coins são extremamente arriscadas; a banca é dinheiro que o autor aceita perder integralmente. Nada aqui é recomendação de investimento.

## Status

| Fase | Conteúdo | Status |
| --- | --- | --- |
| 0 — Fundação | Estrutura, Docker, banco, coletor (RF1), painel básico (RF6) | 🚧 em andamento |
| 1 — Screener e alertas | RF2, RF5 | ⏳ |
| 2 — Paper trading | RF3 | ⏳ |
| 3 — Operação real | RF4 (15 dias) | ⏳ |

## Documentação

- [Requisitos](docs/requisitos.md)
- [Padrão de trabalho, Git e código](CLAUDE.md)
- [Política de segurança](SECURITY.md)
- [Decisões de arquitetura (ADRs)](docs/adr/)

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
uv run pre-commit install                 # verificações antes de cada commit
uv run python scripts/generate_secrets.py # senhas do banco em secrets/ (não versionadas)

docker compose up -d                      # sobe o PostgreSQL
docker compose ps                         # o serviço db deve ficar "healthy"
```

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

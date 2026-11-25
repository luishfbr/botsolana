# botsolana

Sistema em Python que coleta dados de meme coins na Solana, filtra tokens com um checklist anti-golpe e opera em simulação (paper trading). A ideia era operar com uma banca real de R$ 200 só depois de a simulação ser aprovada pelos números.

O objetivo era aprender e medir com honestidade se a estratégia tem expectativa positiva após custos. **A resposta foi não**, e o projeto foi encerrado como estudo antes de qualquer operação real ([ADR 0032](docs/adr/0032-encerramento-do-projeto.md)).

> ⚠️ Projeto pessoal e educacional. Meme coins são extremamente arriscadas. Nada aqui é recomendação de investimento.

## Status: encerrado como estudo

| Fase | Conteúdo | Status |
| --- | --- | --- |
| 0 — Fundação | Estrutura, Docker, banco, coletor (RF1), painel (RF6) | ✅ gate cumprido (v0.1.0) |
| 1 — Screener | Checklist anti-golpe (RF2) | ✅ gate cumprido (v0.2.0) |
| 2 — Paper trading | Motor de simulação (RF3) e laboratório de paper trading rápido | ⛔ encerrada sem gate (v0.3.0) |
| 3 — Operação real | Execução real (RF4), alertas (RF5), fiscal | ❌ não acontece |

**O que o estudo mostrou** ([diário completo](docs/analises/estudo-laboratorio.md)):

- passar no filtro anti-golpe não é sinal de compra;
- em seis rodadas de simulação, nenhuma estratégia teve média por token acima de zero com confiança estatística;
- o stop realizado sai bem pior que o configurado, porque a queda vem num bloco só;
- a ida e volta custa ~3,3% por trade;
- nenhuma métrica medida antes da entrada previu os dias bons.

## O que dá para rodar

| Parte | O que faz | Precisa de |
| --- | --- | --- |
| **Laboratório** (`python -m botsolana.lab`) | Paper trading em tempo real com os trades do pump.fun lidos da RPC pública da Solana; várias estratégias lado a lado em carteiras fictícias | Só Python (via `uv`); sem Docker e sem chave |
| **Stack completa** (`docker compose`) | Banco PostgreSQL, coletor, screener, serviço de paper trading e painel web | Docker e uma chave gratuita da [Helius](https://www.helius.dev/) |

Nenhuma parte usa carteira, chave privada ou dinheiro real.

## Pré-requisitos

- [uv](https://docs.astral.sh/uv/getting-started/installation/). Ele instala o Python 3.12 sozinho se precisar.
  - **Windows:** `winget install astral-sh.uv`
  - **macOS:** `brew install uv`
  - **Linux:** `curl -LsSf https://astral.sh/uv/install.sh | sh`
- Para a stack completa: [Docker Desktop](https://docs.docker.com/get-docker/) (no Windows, com o backend WSL 2) ou Docker Engine no Linux.
- Git é opcional (só para quem contribui com o repositório).

Os comandos abaixo funcionam no terminal de qualquer sistema (PowerShell, Terminal do macOS ou shell do Linux), a partir da pasta do projeto.

## Primeira vez

```bash
uv sync                                    # ambiente Python com todas as dependências
uv run pytest -m "not integration"         # opcional: confere que está tudo certo
```

Se você clonou com Git e vai contribuir, instale também os hooks: `uv run python scripts/install_git_hooks.py` (pre-commit e bloqueio de push na `main`; ADR 0007).

## Rodar o laboratório

```bash
uv run python -m botsolana.lab             # liga; Ctrl+C para parar
uv run python -m botsolana.lab report      # resultado por estratégia (com o bot ligado ou parado)
```

- As estratégias ficam em `config/lab.yaml`, que é relido com o bot rodando.
- Os trades e o log ficam em `data/`, que não é versionada.
- Detalhes, filtros e outros relatórios: [runbook do laboratório](docs/runbooks/lab.md).

## Rodar a stack completa

1. **Segredos.** Cada pessoa gera os seus; eles nunca vêm junto com o código. Veja [secrets/README.md](secrets/README.md).

   ```bash
   uv run python scripts/generate_secrets.py         # senhas do banco
   uv run python scripts/set_dashboard_password.py   # senha do painel (grava só o hash)
   ```

   Crie também o arquivo `secrets/helius_api_key` com a sua chave da Helius (instruções no `secrets/README.md`). O coletor não sobe sem ele.

2. **Configuração.** Revise `config/config.yaml` antes de subir:
   - `collector.windows`: a única janela de coleta configurada já passou. Sem uma janela futura, o coletor não detecta tokens novos. Para coletar, defina uma janela ([runbook](docs/runbooks/janelas-de-coleta.md)).
   - `collector.test_wallet.address`: vem `null` (desligado). Para ver a aba Carteira de teste funcionando, coloque o endereço **público** de uma carteira sua; o coletor importa as transações dela gastando créditos da Helius.

3. **Subir.**

   ```bash
   docker compose up -d --build     # banco, migrações, coletor, screener, paper e painel
   docker compose ps                # db, collector, screener, paper e dashboard devem ficar "healthy"
   docker compose logs -f collector # eventos do coletor, em JSON
   ```

4. **Painel.** Abra <http://127.0.0.1:8090> e entre com a senha do painel. São quatro abas: Operação, Screener, Carteira de teste e P&L. O painel só escuta em `127.0.0.1`. Detalhes no [runbook do painel](docs/runbooks/painel.md).

Para parar: `docker compose down`. Os dados continuam no volume `pgdata`. Backup: [runbook de backup](docs/runbooks/backup.md).

### Conferindo o banco

```bash
docker compose exec db psql -U postgres -d botsolana -c "SELECT mint, detected_at FROM botsolana.tokens ORDER BY detected_at DESC LIMIT 10;"
docker compose exec db psql -U postgres -d botsolana -c "SELECT component, started_at, ended_at, reason FROM botsolana.collector_gaps ORDER BY id;"
```

O `psql` pede a senha de administrador, que está em `secrets/db_admin_password`.

## Verificações de código

```bash
uv run ruff check .                  # lint
uv run ruff format --check .         # formatação
uv run mypy                          # tipos (strict)
uv run bandit -c pyproject.toml -r src   # segurança estática
uv run pytest -m "not integration"   # testes unitários
```

Os testes de integração precisam de um PostgreSQL (`BOTSOLANA_TEST_DATABASE_URL`); o CI roda todos.

## Documentação

- [Requisitos](docs/requisitos.md) e [padrão de trabalho, Git e código](CLAUDE.md)
- [Estudo da estratégia (diário do laboratório)](docs/analises/estudo-laboratorio.md)
- [Decisões de arquitetura (ADRs)](docs/adr/), da 0001 à [0032 (encerramento)](docs/adr/0032-encerramento-do-projeto.md)
- [Política de segurança](SECURITY.md) e [incidentes](docs/incidentes/README.md)
- Runbooks:
  - [laboratório](docs/runbooks/lab.md)
  - [painel](docs/runbooks/painel.md)
  - [janelas de coleta e créditos da Helius](docs/runbooks/janelas-de-coleta.md)
  - [backup](docs/runbooks/backup.md)
  - [papéis do banco](docs/runbooks/papeis-do-banco.md)
  - [empacotar o projeto em .zip](docs/runbooks/empacotar-zip.md)
- [Revisões do screener](docs/revisoes/fase-1-screener.md)

## Onde fica cada coisa

| Pasta | Conteúdo |
| --- | --- |
| `src/botsolana/` | Código: um pacote, com um serviço por módulo (`collector`, `screener`, `paper`, `dashboard`, `lab`) |
| `config/` | `config.yaml` (parâmetros de negócio) e `lab.yaml` (estratégias do laboratório), sem segredos |
| `secrets/` | Senhas e chaves locais, nunca versionadas |
| `docker/` | Dockerfile e scripts de inicialização do banco |
| `migrations/` | Migrações do banco (Alembic) |
| `docs/` | Requisitos, ADRs, análises, revisões e runbooks |
| `scripts/` | Utilitários: segredos, senha do painel, backup, hooks e análises antigas |
| `tests/` | Testes unitários e de integração |

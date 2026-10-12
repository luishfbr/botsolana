# ADR 0002 — Verificações automáticas e acesso ao banco

- **Status:** aceito
- **Data:** 2026-10-12
- **Decisores:** Luis Henrique

## Contexto

O bot vai movimentar dinheiro real na Fase 3. Um erro que passe despercebido (um segredo commitado, uma regra de banca quebrada, uma migração que diverge dos modelos) pode custar a banca. As verificações precisam ser automáticas e não depender de memória.

## Decisão 1 — pre-commit local + GitHub Actions

| Opção | Prós | Contras |
| --- | --- | --- |
| **pre-commit + CI (escolhida)** | O erro aparece antes do commit; o CI garante que nada chegue à `main` sem passar | Duas configurações para manter |
| Só pre-commit | Simples | Depende de estar instalado; pode ser pulado com `--no-verify` |

- **pre-commit:** ruff, mypy, gitleaks, detecção de chave privada, bloqueio de commit na `main`.
- **CI:** qualidade (ruff, mypy, bandit), testes com PostgreSQL real e os papéis criados pelo mesmo script do Docker, `pip-audit` e gitleaks no histórico inteiro.
- Actions fixadas por SHA de commit e permissões só de leitura (ataques à cadeia de suprimentos costumam entrar por tags de Actions alteradas).

## Decisão 2 — SQLAlchemy 2.0 (async) + Alembic

| Opção | Prós | Contras |
| --- | --- | --- |
| **SQLAlchemy 2.0 + Alembic (escolhida)** | Padrão de mercado; tipagem com `Mapped[]`; histórico versionado de cada mudança de schema; `alembic check` detecta modelo sem migração | Mais uma camada para aprender |
| SQL puro com asyncpg | Mais rápido e direto | Migrações e mapeamento feitos à mão; sem detecção de divergência |

- Driver `asyncpg`, coerente com o `asyncio` do coletor.
- Migrações rodam com o papel `botsolana_owner`; cada serviço conecta com o seu próprio papel.
- O teste `test_models_match_migrations` falha se alguém mudar um modelo sem criar a migração.

## Consequências

- Todo PR passa pelos mesmos portões, inclusive os do Dependabot.
- Mudanças de schema só entram como migração revisada (CLAUDE.md §1).

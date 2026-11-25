# CLAUDE.md — Padrão de trabalho do projeto

Este arquivo define como o projeto é construído. Vale para qualquer sessão do Claude e para qualquer pessoa que contribua. Se algo aqui conflitar com um pedido pontual, pergunte antes de seguir.

> **Projeto encerrado como estudo em 25/11/2026** (`docs/adr/0032-encerramento-do-projeto.md`). A Fase 2 terminou sem gate e a Fase 3 não acontece. As regras abaixo continuam valendo para manutenção (dependências, documentação, correções). Retomar o projeto exige um ADR novo que substitua o 0032.

Documento de requisitos: `docs/requisitos.md` (cópia do projeto "Bot Solana" no claude.ai).
Estudo da estratégia (diário do laboratório): `docs/analises/estudo-laboratorio.md` — ver seção 8.

---

## 1. Forma de trabalhar

**Perguntar e recomendar, sempre.**

- Antes de cada etapa (um módulo, uma tabela, uma dependência nova), apresente as opções relevantes, a sua recomendação com o motivo e os trade-offs. Espere a decisão do autor.
- Ao fim de cada etapa, diga o que foi feito, o que ficou pendente e qual é o próximo passo recomendado.
- Nunca decida sozinho sobre:
  - nova dependência ou serviço externo;
  - mudança de schema do banco;
  - qualquer parâmetro de risco (banca, limites, percentuais de entrada e saída);
  - qualquer coisa que envolva chaves, carteiras, segredos ou exposição de rede.
- Se um requisito estiver ambíguo ou parecer errado, aponte e pergunte. Não preencha a lacuna em silêncio.
- Decisões aceitas viram um ADR em `docs/adr/` (ver seção 5).

## 2. Git e commits

**Uma branch por fase, PR no gate, tag na entrega.**

| Fase | Branch | Tag ao fazer merge |
| --- | --- | --- |
| 0 — Fundação | `fase-0-fundacao` | `v0.1.0` (feita) |
| 1 — Screener | `fase-1-screener` | `v0.2.0` (feita) |
| 2 — Paper trading | `fase-2-paper-trading` | `v0.3.0` (encerrada sem gate) |
| 3 — Operação real | `fase-3-operacao-real` | `v1.0.0` (não acontece; ADR 0032) |

- `main` só recebe código por PR, e só quando o gate da fase foi cumprido. Nunca commitar direto na `main`, nunca `push --force` nela.
- O PR de fase traz um checklist do gate (do documento de requisitos) com a evidência de cada item.
- Correções urgentes depois do merge: branch `fix/<descricao>` a partir da `main`, PR, tag de patch (`v0.1.1`).
- Commits pequenos e atômicos, no padrão [Conventional Commits](https://www.conventionalcommits.org/), com descrição em português:

  ```
  <tipo>(<escopo>): <descrição no imperativo>

  feat(collector): grava snapshots com frequência decrescente
  fix(screener): exclui endereços de queima do top 10
  ```

  - **Tipos:** `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`, `perf`, `security`.
  - **Escopos:** `core`, `db`, `collector`, `screener`, `paper`, `trader`, `alerts`, `dashboard`, `fiscal`, `infra`, `deps`.
- Cada commit deve deixar os testes passando.

## 3. Stack e arquitetura

Decisões registradas em `docs/adr/0001-stack-e-arquitetura.md`.

- Python 3.12+, com `asyncio` na coleta.
- Dependências com **uv**: `pyproject.toml` + `uv.lock` versionado.
- Um único pacote (`src/botsolana`), com vários serviços: cada container roda um entrypoint diferente do mesmo pacote.
- PostgreSQL para dados operacionais; DuckDB/pandas para análise.
- Painel em FastAPI + HTMX.
- Docker Compose orquestra tudo. Os serviços se comunicam **apenas pelo banco**, e só o `trader` fala com a carteira.

Estrutura (como ficou no encerramento):

```
botsolana/
├── src/botsolana/
│   ├── core/          # config, modelos de domínio, dinheiro (Decimal), relógio, logging
│   ├── db/            # engine, modelos ORM, repositórios
│   ├── providers/     # clientes de API (PumpPortal, DexScreener, Helius, RugCheck, Jupiter, câmbio)
│   ├── collector/     # RF1
│   ├── screener/      # RF2
│   ├── paper/         # RF3
│   ├── dashboard/     # RF6
│   └── lab/           # laboratório de paper trading rápido (ADR 0025–0030), fora do Docker
├── migrations/        # Alembic
├── tests/             # unit/ e integration/, espelhando src/
├── docker/            # Dockerfile(s) e configs de containers
├── config/            # config.yaml e lab.yaml (parâmetros versionados, sem segredos)
├── secrets/           # arquivos de segredo locais — NUNCA versionados
├── docs/              # requisitos, ADRs, análises, revisões, incidentes, runbooks
└── scripts/           # utilitários de operação
```

Planejados e nunca implementados (ADR 0032): `trader/` (RF4), `alerts/` (RF5) e `fiscal/` (RFI1–RFI5).

## 4. Padrões de código

- Tipagem completa; `mypy --strict` sem erros.
- `ruff` para lint e formatação; nenhum aviso ignorado sem comentário explicando o motivo.
- **Dinheiro sempre em `Decimal`**, nunca `float`. Todo valor monetário é gravado em SOL e em BRL, junto com a cotação usada.
- Horários em UTC, com timezone explícito (`datetime` aware). A conversão para Brasília acontece só na exibição.
- Parâmetros de negócio só em `config/config.yaml`, validados com Pydantic na inicialização. Nenhum número mágico no código.
- Limites de banca (RF4.5) codificados também como constantes de segurança que a configuração não pode ultrapassar.
- Dados externos (APIs, blockchain) validados com Pydantic na entrada. Nunca confiar no formato de terceiros.
- Logs estruturados em JSON, com o motivo de cada decisão do screener e do motor.
- Testes com `pytest`. As regras de entrada, saída e limites de banca têm cobertura obrigatória.
- Código e identificadores em inglês; documentação, commits e mensagens ao usuário em português.

## 5. Decisões (ADRs)

- Cada decisão de arquitetura, dependência relevante ou mudança de regra vira um arquivo `docs/adr/NNNN-titulo.md`, com contexto, opções, decisão e consequências.
- ADRs não são editados depois de aceitos. Uma decisão nova substitui a antiga e referencia o ADR que ela substitui.

## 6. Segurança

Detalhes e como reportar problemas: `SECURITY.md`.

**Segredos**
- Nas Fases 0 a 2 **não existe chave privada** no sistema. Nenhum código das Fases 0 a 2 pode ler, gerar ou pedir uma.
- Segredos (senhas, tokens de API, token do Telegram) ficam em arquivos dentro de `secrets/`, montados como Docker secrets em `/run/secrets/`. Nunca em variável de ambiente no `docker-compose.yml`, nunca no código, nunca em log.
- `.env`, `secrets/` e chaves estão no `.gitignore` desde o primeiro commit. O `gitleaks` roda no pre-commit e no CI.
- Se um segredo vazar para o Git, ele é considerado comprometido: revogar e trocar primeiro, limpar o histórico depois.

**Containers**
- Imagens base slim, com versão fixada; build multi-stage.
- Processos rodam como usuário não-root, com filesystem somente leitura sempre que possível, `no-new-privileges` e capabilities removidas.
- Nenhuma porta do banco exposta ao host. O painel escuta só em `127.0.0.1` e é acessado por VPN ou túnel.
- Um usuário de banco por serviço, com o mínimo de permissões (ex.: o painel só lê).

**Aplicação**
- Painel com senha forte (hash Argon2), sessão com cookie `HttpOnly`/`Secure`/`SameSite`, proteção CSRF, headers de segurança e limite de tentativas de login.
- Bot do Telegram responde só a uma lista de chat IDs autorizados. O kill switch exige confirmação.
- Toda chamada externa com timeout, retentativas com backoff e respeito ao rate limit.

**Dependências e cadeia de suprimentos**
- Versões travadas no `uv.lock`; `pip-audit` no CI; Dependabot ativo.
- Nova dependência só com justificativa (ver seção 1). Preferir bibliotecas mantidas e amplamente usadas.
- `bandit` para análise estática de segurança.

## 7. Definição de pronto

Uma tarefa só está pronta quando:

1. o código passa em `ruff`, `mypy`, `bandit` e `pytest`;
2. tem testes para o comportamento novo;
3. não introduz segredos nem portas expostas;
4. a documentação foi atualizada (README, ADR ou runbook, conforme o caso);
5. está num commit no padrão da seção 2.

## 8. Estudo da estratégia

`docs/analises/estudo-laboratorio.md` é a fonte de verdade do que já foi testado, o que foi confirmado, o que foi refutado e o que está em aberto.

- **Consultar antes** de propor ou mudar estratégia, filtro, saída ou parâmetro do `config/lab.yaml`, e sempre que houver dúvida sobre o que já se sabe. Não repetir hipótese já refutada sem um motivo novo.
- **Atualizar ao fim de cada rodada e de cada análise**, no modelo da seção 8 do documento:
  - resultados por estratégia;
  - achados, com a divisão por token;
  - mudanças no conhecimento consolidado;
  - a decisão do autor.

  Atualizar no mesmo commit da mudança de estratégia que a análise motivou.
- **Seguir o protocolo de análise** da seção 4 do documento:
  - contar tokens, não trades;
  - pelo menos 50 tokens por estratégia;
  - IC 95% por bootstrap;
  - validar com dados novos;
  - manter uma referência intacta.
- **Registrar também os erros:** bugs que invalidaram dados, conclusões revistas e correções de rumo.

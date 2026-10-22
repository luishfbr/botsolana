# ADR 0008 — Painel web: escopo, acesso e dados de operação

- **Status:** aceito
- **Data:** 2026-10-20
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0001 (painel em FastAPI + HTMX)

## Contexto

O RF6 pede um painel web de P&L e IR, e o gate da Fase 0 exige "painel lendo transações de uma carteira de teste". O ADR 0001 já escolheu FastAPI + HTMX, e o banco já tem o papel `botsolana_dashboard`, só leitura.

O autor também quer acompanhar o andamento da aplicação: se o coletor está vivo, as lacunas, a janela de coleta e o consumo da Helius. Isso não está no RF6. Hoje esses dados não estão disponíveis para outro serviço:

- o healthcheck do coletor grava num arquivo em `/tmp` dentro do próprio container (`collector/health.py`), e o painel não tem como lê-lo;
- os créditos da Helius são contados só em memória e se perdem quando o coletor reinicia.

Como os serviços só se comunicam pelo banco (CLAUDE.md §3), esses dados precisam ir para o banco.

## Opções

**Escopo**

| Opção | Prós | Contras |
| --- | --- | --- |
| **RF6 + aba Operação (escolhida)** | Acompanha o gate de 72h da Fase 0; útil desde já | Amplia o RF6; exige tabelas novas |
| Só o RF6 | Segue o requisito à risca | Painel vazio até a Fase 2 |
| Só a operação | Rápido | Não cumpre o gate da Fase 0 |

**Gráficos**

| Opção | Prós | Contras |
| --- | --- | --- |
| **Chart.js copiado para o repositório (escolhida)** | Sem CDN, compatível com CSP restritiva; conhecido | Mais um arquivo para atualizar manualmente |
| SVG gerado no servidor | Nenhum JS extra | Mais código nosso; pouca interação |
| Só tabelas | Mínimo de código | Curva da banca e drawdown ficam ilegíveis |

**Carteira de teste**

| Opção | Prós | Contras |
| --- | --- | --- |
| **Endereço público, leitura via Helius (escolhida)** | Prova a integração real; nenhuma chave privada | Gasta créditos da Helius |
| Transações fictícias no banco | Simples | Não prova nada sobre a integração |

## Decisão

1. **Escopo.** O painel tem três áreas:
   - **Operação:** estado dos serviços, janela de coleta, lacunas, ritmo de snapshots, créditos da Helius e progresso do gate de 72h;
   - **Carteira de teste:** transações importadas;
   - **P&L:** RF6.1, RF6.2, RF6.5 e RF6.6.
   RF6.3 (simulado × real) e RF6.4 (contador fiscal) ficam para quando existirem os dados e o módulo `fiscal`.
2. **Dependências novas:** `fastapi`, `uvicorn`, `jinja2`, `argon2-cffi` e `python-multipart`. Os arquivos `htmx.min.js` e `chart.umd.min.js` são copiados para `src/botsolana/dashboard/static/` com versão fixada e hash SHA-256 conferido e registrado.
3. **Tabelas novas:**
   - `service_heartbeats`: uma linha por serviço, com o último batimento;
   - `provider_usage`: créditos usados por provedor e por dia (UTC);
   - `wallet_transactions`: transações da carteira de teste, com valores em `Decimal`, a cotação usada e o JSON bruto já validado.
   O coletor escreve nelas; o painel só tem `SELECT`.
4. **Carteira de teste.** Só o endereço público fica em `config/config.yaml`. A importação roda no coletor, que já tem acesso à internet; o painel nunca fala com a rede externa. Nenhuma chave privada é lida, gerada ou pedida.
5. **Acesso.**
   - Um único usuário, com senha guardada como hash Argon2 em `secrets/dashboard_password_hash`, gerado por `scripts/generate_secrets.py` e montado como Docker secret.
   - Cookie de sessão `HttpOnly`/`Secure`/`SameSite=Strict`.
   - Token CSRF em todo POST.
   - CSP sem scripts inline e headers de segurança.
   - Limite de tentativas de login.
   - Publicado só em `127.0.0.1:8080` no host. Na VPS, acesso por túnel SSH.
6. **Rede.** O container do painel fica na rede `backend` (interna) e numa rede própria só para publicar a porta, sem saída para a internet.

## Consequências

- Mudança de schema com migração Alembic e ajuste de permissões nos papéis.
- O coletor ganha duas tarefas: gravar o batimento e importar a carteira de teste. A importação gasta créditos da Helius e entra no mesmo orçamento das janelas (ADR 0006).
- O Chart.js e o HTMX precisam ser atualizados à mão. O Dependabot não acompanha arquivos copiados.
- O painel mostra "sem dados" nas telas de P&L até a Fase 2.
- O kill switch (RF4.6) entra no painel só na Fase 3, com um ADR próprio. O painel continua só lendo até lá.

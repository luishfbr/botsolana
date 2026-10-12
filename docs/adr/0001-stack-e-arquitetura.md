# ADR 0001 — Stack, arquitetura e fluxo de Git

- **Status:** aceito
- **Data:** 2026-10-12
- **Decisores:** Luis Henrique

## Contexto

O projeto começa do zero e precisa de uma base que sirva às quatro fases sem retrabalho. Os requisitos pedem Python 3.12+, PostgreSQL, Docker Compose, serviços isolados que se comunicam só pelo banco e um painel protegido por senha. Faltava decidir o fluxo de Git, o gerenciador de dependências, a tecnologia do painel e a organização do código.

## Decisões

### 1. Fluxo de Git: branch por fase + PR + tag

| Opção | Prós | Contras |
| --- | --- | --- |
| **Branch por fase + PR (escolhida)** | `main` sempre corresponde a uma fase aprovada; o PR documenta o gate; tags permitem voltar a qualquer fase | Exige abrir um PR por fase |
| Tudo na `main` + tag | Mais simples | Sem revisão antes do merge; `main` pode ficar quebrada |
| Um commit por fase | Histórico curto | Difícil de revisar e de reverter partes |

Cada fase tem a branch `fase-N-<nome>`, commits no padrão Conventional Commits, e um PR para a `main` quando o gate é cumprido, seguido de uma tag semântica.

### 2. Dependências: uv

| Opção | Prós | Contras |
| --- | --- | --- |
| **uv (escolhida)** | Muito rápido; lockfile multiplataforma; padrão `pyproject.toml`; bom em builds Docker | Ferramenta mais nova |
| Poetry | Maduro | Mais lento; imagens maiores |
| pip + requirements | Simples | Sem lock real, sem grupos de dependência |

### 3. Painel: FastAPI + HTMX

| Opção | Prós | Contras |
| --- | --- | --- |
| **FastAPI + HTMX (escolhida)** | Controle total de autenticação, CSRF, headers e rotas; leve; mesma stack do resto do sistema | Mais código para montar gráficos |
| Streamlit | Gráficos rápidos | Autenticação e hardening limitados; menos controle sobre o que é exposto |

Como o painel vai ter o kill switch (RF4.6), controle de segurança pesa mais que a velocidade de prototipação.

### 4. Código: um pacote, vários serviços

| Opção | Prós | Contras |
| --- | --- | --- |
| **Pacote único `src/botsolana` (escolhida)** | Modelos, configuração e regras compartilhados sem duplicação; uma única suíte de testes | Todos os serviços dividem o mesmo conjunto de dependências |
| Um pacote por serviço | Isolamento total | Duplica modelos e configuração; versões divergentes |

Cada container roda um entrypoint diferente (`python -m botsolana.collector`, etc.). O isolamento em tempo de execução vem dos containers e dos usuários de banco separados, não da divisão do código.

## Consequências

- A `main` precisa de proteção de branch no GitHub (PR obrigatório, sem force push).
- O `Dockerfile` é único e multi-stage; o serviço é escolhido pelo comando no `docker-compose.yml`.
- Dependências que só um serviço usa (ex.: biblioteca de assinatura Solana, na Fase 3) ficam em grupos opcionais do `pyproject.toml` e só são instaladas na imagem que precisa delas.

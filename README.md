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

As instruções de instalação e execução entram aqui ao longo da Fase 0. Pré-requisitos previstos: Git, Docker Desktop e Python 3.12 com [uv](https://docs.astral.sh/uv/).

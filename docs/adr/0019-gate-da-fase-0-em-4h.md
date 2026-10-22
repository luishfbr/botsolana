# ADR 0019 — Gate da Fase 0: 4h seguidas em vez de 72h

- **Status:** aceito
- **Data:** 2026-10-22
- **Decisores:** Luis Henrique
- **Substitui:** a duração de 72h do gate da Fase 0 (documento de requisitos; ADRs 0014 e 0015). A regra de contagem desses ADRs continua valendo.

## Contexto

O gate da Fase 0 pedia "coletor rodando 72h seguidas com lacunas registradas". Desde os ADRs 0014 e 0015, a contagem é o tempo de pé do processo do coletor e zera quando ele reinicia ou quando o PC entra em repouso.

Nas Fases 0 a 2, o sistema roda no Mac do autor, que não fica ligado e acordado por 72h seguidas. A contagem já zerou várias vezes (repouso na bateria em 21/10, deploys, reinício do Docker em 22/10). Mantida em 72h, ela segura a Fase 0 sem provar nada que as outras métricas não provem.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| Manter 72h | Prova mais estabilidade de longo prazo | Na prática não fecha no PC local; segura o deploy pendente e as fases seguintes |
| 24h | Ainda cobre um ciclo de dia inteiro | Continua exigindo o Mac acordado de um dia para o outro |
| **4h (escolhida)** | Cabe numa sessão de uso do Mac; ainda prova que o coletor sobe, coleta, registra lacunas e se mantém de pé por várias faixas do RF1.3 | Prova pouca estabilidade de longo prazo |

## Decisão

1. O gate da Fase 0 passa a ser **coletor rodando 4h seguidas** com lacunas registradas e o painel lendo transações da carteira de teste.
2. A contagem continua como nos ADRs 0014 e 0015: tempo desde o início do processo ou o fim da última suspensão do PC. Reinício e repouso zeram; lacunas de provedor e pausas planejadas não.
3. O valor fica em `dashboard.gate_continuous_hours` (`config/config.yaml`) e um teste o trava.

## Consequências

- A estabilidade de longo prazo deixa de ser provada na Fase 0. Ela continua medida pelo critério "dias sem falha do coletor ≥ 90% dos dias de janela" do gate da Fase 2, que não muda.
- O deploy que esperava o fim das 72h (fix do JSONB da carteira, migração 0004 do `pool_sol`, ADR 0018) pode subir já. A contagem de 4h começa depois dele.
- O `docs/requisitos.md` muda na linha do gate da Fase 0. A cópia no claude.ai precisa da mesma mudança.

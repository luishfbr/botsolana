# ADR 0026 — Aba migrated e latência por estratégia no laboratório

- **Status:** aceito
- **Data:** 2026-10-30
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0025 (laboratório de paper trading rápido)

## Contexto

A rodada 4 do laboratório confirmou que entrar na aba *soon* do pump.fun perde (C5 em `docs/analises/estudo-laboratorio.md`). O stop realizado (−28,6%) é muito pior que o configurado (−15%). Depois disso, o autor decidiu, em 30/10:

1. parar de variar a entrada da aba *soon*;
2. medir se uma latência menor muda o resultado (A7);
3. rodar a H1 pré-registrada em 21/10, sobre tokens migrados (A5).

O ADR 0025 previa a aba *migrated* com DexScreener e RugCheck. Os eventos do PumpSwap já são decodificados pelo laboratório, então dá para medir o pool direto na blockchain, mais rápido e sem depender de outro serviço.

## Opções consideradas

- **Aba migrated com DexScreener + RugCheck + `screener/rules`:** fiel ao screener da Fase 1. Mas são chamadas HTTP com limite de taxa e snapshots de 1 min, a mesma lentidão que o laboratório quis evitar.
- **Aba migrated on-chain (escolhida):** assina o pool do PumpSwap de cada token visto desde a criação que migra, e calcula preço, volume, holders, top 10 e criador a partir dos eventos.
- **Latência:** mudar o `execution.delay_ms` global, ou permitir um `delay_ms` por estratégia (escolhida). O valor por estratégia compara latências nos mesmos tokens e na mesma hora, com a referência intacta.

## Decisões

- `StrategyConfig.tab`: `soon` (compra na curva, padrão) ou `migrated` (compra no pool).
- **Acompanhamento do pool:**
  - quando um token visto desde a criação migra e existe alguma estratégia `migrated` ativa, o pool dele é assinado por `tracking.migrated_watch_minutes` (120 min, como o screener);
  - na migração, o histórico de preço do token recomeça. Assim, a variação e o volume da janela contam só o pool.
- **Filtros novos:** `min_market_cap_sol`, `min_pool_sol`, `max_minutes_since_migration` e `min_window_volume_pct_of_mcap` (volume da janela sobre o market cap).
- **H1 adaptada (`migrated_h1`):**
  - no lugar do "screener aprovou", usa os critérios que dá para medir on-chain: pool ≥ 10 SOL, top 10 ≤ 30%, criador ≤ 5% e até 120 min depois da migração;
  - ficam de fora os critérios do RugCheck (insiders e extensões do token), que o pump.fun padrão não usa;
  - a entrada e a saída são as da H1.
- **Saída por falta de trades:** a H1 não define essa saída. Usamos 10 min.
- **Critério de aprovação:** o da H1 (≥ 30 operações e média > +5% por operação), contado em tokens e com o IC do protocolo do estudo.
- **Latência por estratégia:** `delay_ms` opcional em cada estratégia. Sem ele, vale o `execution.delay_ms`. O `whatif` usa o atraso de cada estratégia.
- `tracking.max_token_age_minutes` vai de 60 para 180 min, para que tokens que migram tarde ainda estejam na memória.

## Consequências

- **Assinaturas:** cada pool migrado ocupa uma assinatura na RPC pública por 2 h. Se a RPC limitar, o sintoma é `lab_feed_disconnected` ou erro de assinatura no log.
- **Só entram tokens vistos desde a criação.** Tokens criados antes do laboratório ligar ficam de fora, então as primeiras horas da rodada têm menos candidatos.
- **Saldos incompletos:** holders e top 10 continuam contando só as compras e vendas (curva e pool). Transferências diretas não aparecem.
- **A H1 do laboratório não é idêntica à H1 do backtest.** Um resultado positivo aqui é uma candidata, e só vira regra da Fase 2 com novo ADR.
- **Latência de 0 ms é um limite teórico:** se perder até com ela, a aba *soon* fica descartada para este projeto.

# ADR 0018 — Orçamento da Helius por ciclo de cobrança e janela 2

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Substitui:** a regra do ADR 0006 que dividia o orçamento pelos dias de janela do mês do calendário

## Contexto

O coletor dividia os créditos da Helius (1M, com 10% de reserva) pelos dias de janela do **mês do calendário**. A Helius renova os créditos no **ciclo de cobrança**, que nesta conta vira no **dia 20**, conforme o painel da Helius.

Com essa regra, uma janela no começo de novembro sairia do mesmo saldo da janela de 21 a 27/10. O coletor acharia que tem 900 mil créditos novos, e eles acabariam no meio da janela: a Helius passaria a recusar as consultas, e os dados ficariam com lacunas.

Consumo medido em 21/10: 22.908 créditos pelo coletor e cerca de 25 mil pelo painel da Helius (diferença de ~8%, que a reserva de 10% cobre), para 259 tokens, no ritmo de cerca de 32 tokens por hora.

## Decisão

1. **Ciclo de cobrança:** nova chave `providers.helius.billing_cycle_day` (1 a 28), hoje 20. O orçamento diário é a parte usável dos créditos dividida pelos dias de janela **dentro do ciclo** (`window_days_in_cycle`). Uma janela que atravesse a renovação é dividida entre os dois ciclos.
2. **Painel:** os créditos da aba Operação passam a somar o ciclo atual ("Ciclo desde 20/10"), e não o mês.
3. **Janela 2:** de 21/11/2026 00:00 a 29/11/2026 00:00 UTC (8 dias, com detecção até 27/11).
   - Começa um dia depois da renovação, porque não sabemos a hora exata em que a Helius renova no dia 20.
   - A duração de 8 dias é provisória: será confirmada ou ajustada com o consumo medido na janela 1, depois de 25/10.
4. **Uma janela por ciclo** como prática. A regra de divisão já protege o caso de duas janelas no mesmo ciclo, mas cada uma recebe menos dias de orçamento.

## Consequências

- A mudança está no coletor e só vai para o ar no deploy de 24/10, depois do gate da Fase 0 (ADR 0014).
- Com cerca de 8 dias de janela por ciclo, os 20 dias de janela da Fase 2 levam três ciclos, até o fim de janeiro de 2027. Acelerar exige um plano pago da Helius ou consultas menos frequentes nas primeiras 2h. As duas coisas são decisão do autor.
- A hipótese H1 (`docs/analises/2026-10-21-laboratorio-sinais.md`), se ficar inconclusiva por falta de operações, continua na janela 2 com o mesmo critério.
- O PC precisa ficar ligado e acordado durante toda a janela 2 (ADR 0015), a menos que o sistema vá para uma VPS antes.

# ADR 0017 — Alertas (RF5) adiados: a Fase 1 fecha só com o screener

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Substitui:** o ADR 0011 (Telegram e fila `alert_outbox`) no que toca o prazo. O desenho dele continua valendo quando os alertas forem feitos.

## Contexto

A Fase 1 se chama "Screener e alertas", e o ADR 0011 previa alertas no Telegram já nela: token aprovado (RF5.1) e falhas do coletor (parte do RF5.4). O gate da fase, no documento de requisitos, só pede o screener: "avaliou ≥ 200 tokens e o autor revisou manualmente uma amostra".

A primeira revisão mostrou que o screener ainda aprova tokens ruins (ADR 0016). Alertar sobre aprovações agora geraria ruído, e o painel já mostra as aprovações e as lacunas.

## Decisão

1. Os alertas não entram na Fase 1. Nada do ADR 0011 é implementado agora: nem a tabela `alert_outbox`, nem o serviço `alerts`, nem o segredo do Telegram.
2. A Fase 1 fecha com o gate do screener. O PR da fase registra o RF5 como adiado, citando este ADR.
3. Os alertas voltam a ser decididos antes da Fase 2. Lá entram os que dependem de posições (RF5.2, RF5.3 e RF5.5), além do RF5.1 e do RF5.4.

## Consequências

- As falhas do coletor só aparecem no painel. Durante a coleta, a aba Operação precisa ser olhada com frequência. O repouso do PC já é registrado como lacuna (ADR 0015).
- Nenhum segredo novo e nenhum serviço novo com saída para a internet na Fase 1.
- O documento de requisitos não muda: o RF5 continua válido, só sai do prazo da Fase 1.

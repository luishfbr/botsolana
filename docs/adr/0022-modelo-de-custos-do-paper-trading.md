# ADR 0022 — RF3.3: modelo de custos do paper trading

- **Status:** aceito
- **Data:** 2026-10-22
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0003 (modelo de dados) e ADR 0021 (cotação pelo Jupiter)

## Contexto

O RF3.3 pede somar a cada operação simulada a taxa de rede, a taxa de prioridade, a taxa do agregador e do pool, o aluguel da conta do token (e a devolução dele) e uma penalidade configurável de slippage/MEV.

A cotação do Jupiter sem `taker` (ADR 0021) já desconta a taxa do pool e a do agregador do `outAmount`, mas vem com prioridade e aluguel zerados. Num teste de 22/10, a ida e volta de 0,019 SOL (R$ 10) num token do pump.fun custou 2,87% só pela cotação. A posição é pequena, então os custos fixos pesam muito: 0,0001 SOL equivale a ~0,5% dela.

## Decisão

Cada execução simulada grava os custos em `trade_costs` com `is_estimate = true`, em SOL e em BRL com a cotação do momento:

| Custo | Compra | Venda | Valor |
| --- | --- | --- | --- |
| Rede (`network`) | sim | sim | 5.000 lamports por assinatura, 1 assinatura (fixo do protocolo) |
| Prioridade (`priority`) | sim | sim | **0,0001 SOL** por transação |
| Aluguel (`rent`) | sim | — | 0,00203928 SOL (conta de token, 165 bytes) |
| Devolução do aluguel (`rent_refund`) | — | na venda total | −0,00203928 SOL. Não há devolução se a venda for impossível (RF3.4) |
| Penalidade de slippage/MEV (`slippage_penalty`) | sim | sim | **1%** do valor em SOL da execução |
| Pool e agregador | — | — | Já descontados na cotação: entram no preço efetivo e ficam visíveis na rota da execução (`fee_bps`, DEX). Não viram linha de custo, para não contar duas vezes no P&L ("vendas − compras − custos") |

Os valores ficam na seção `costs` do `config.yaml`. Prioridade e penalidade foram escolhidas pelo autor em 22/10/2026.

## Consequências

- O custo estimado de ida e volta fica em torno de **6%** da posição: ~2,9% da cotação, ~1,05% de prioridade, 2% de penalidade e ~0,05% de rede.
- **Efeito na H1.** O critério pré-registrado em 21/10 usa 3% de custos (média > +5% depois deles). O modelo aceito aqui é mais caro. Em 25/10, a H1 é avaliada pelo critério pré-registrado, sem mudança. Junto, sai o resultado com 6%, para o autor decidir a adoção. Os parâmetros do sinal não são reajustados com os dados de teste.
- A Fase 3 mede o custo real (taxa paga, preço efetivo × cotado) e recalibra prioridade e penalidade por um novo ADR.

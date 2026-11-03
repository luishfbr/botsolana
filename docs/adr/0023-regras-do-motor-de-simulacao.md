# ADR 0023 — Regras do motor de simulação: pontos que o documento deixava em aberto

- **Status:** aceito
- **Data:** 2026-10-22
- **Decisores:** Luis Henrique
- **Complementa:** Regras de negócio do `docs/requisitos.md`, ADR 0003 e ADR 0022

## Contexto

Ao codificar as Regras de negócio no motor (RF3), apareceram pontos que o documento não define. Cada um muda o risco ou o resultado medido.

## Decisões

1. **Saída por tempo vale para a posição toda.** Nenhuma posição passa de `exit.max_holding_hours` (6h), nem o restante que ficou depois da realização parcial em 2x. Isso garante que toda posição fecha antes do fim da janela de coleta (ADR 0006).
2. **Perda diária conta só trades fechados.** O resultado do dia é o realizado (vendas − compras − custos, em BRL, cada linha com a cotação do seu momento), igual ao P&L do painel. O dia começa às 00:00 de `bankroll.daily_reset_timezone`. A perda das posições abertas já é limitada pelo corte de −40%.
3. **Checagem de saída a cada 30 s**, com uma cotação de venda do Jupiter para cada posição aberta. A saída usa o preço efetivo dessa cotação. Com 4 posições, são 8 cotações por minuto, dentro do limite de 30.
4. **Venda impossível (RF3.4) depois de 3 cotações seguidas sem rota** (`exit.sell_failed_after_no_route`). Uma única falha do Jupiter não vira perda total. Erro de rede ou HTTP 5xx não conta como "sem rota". Proposto pelo Claude e confirmado pelo autor em 22/10/2026: quando o pool é esvaziado, o Jupiter ainda devolve rota (com valor quase zero) e quem age é o corte de perda; "sem rota" indica que não há como vender, o que não se resolve esperando. A janela 2 conta as sequências de "sem rota" para rever o valor.
5. **Moeda da banca.** A banca vive em SOL (`bankroll_events`). Os limites em reais usam a cotação SOL/BRL do momento: tamanho da posição, perda diária e stop da banca (capital < R$ 100). O capital do stop é o saldo livre mais o custo das posições abertas.
6. **Ordem das saídas** quando mais de uma vale no mesmo instante:
   1. venda impossível;
   2. authority reativada;
   3. queda de liquidez (`pool_sol` caiu mais de 50% em relação ao maior valor dos últimos 5 min de snapshots);
   4. corte de perda (−40%) ou, depois da parcial, stop no preço de entrada;
   5. realização parcial em 2x;
   6. tempo.

## Consequências

- A queda de liquidez depende dos snapshots do coletor: 1 por minuto nas 2 primeiras horas do token, depois 1 a cada 15 min. Depois disso, quem reage a um pool esvaziado é a cotação de 30 s, pelo corte de perda.
- Todas as regras ficam em funções puras (`paper/rules.py`), com cobertura obrigatória de testes (CLAUDE.md §4).

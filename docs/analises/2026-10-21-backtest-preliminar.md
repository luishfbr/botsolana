# Backtest preliminar — 21/10/2026

**Pergunta:** comprar um token na primeira aprovação do screener e sair pelas regras de negócio (−40%, metade em 2x e 6h) tem chance de expectativa positiva?

**Resposta preliminar: não.** Nenhuma variação testada chegou perto de zero, nem antes dos custos.

Reproduzir: `docker compose exec -T dashboard python - [idade_minima] < scripts/backtest_preliminar.py`.

## Dados e limitações

- 220 tokens avaliados pela versão 1 do screener em 21/10, de cerca de 11:00 a 19:30 UTC. É um único dia, e a amostra é pequena.
- Os aprovados que já estavam mortos (market cap abaixo de 30 SOL na entrada, o erro do ADR 0016) ficam de fora: 33 de 94.
- Sem custos. A entrada é o preço do primeiro snapshot depois da aprovação. A saída é o preço do primeiro snapshot que cruza a regra. Os snapshots são de 1 a 4 minutos, então o stop de −40% é realizado com a queda inteira até o snapshot seguinte. Isso é parecido com o que um robô lento conseguiria, mas é pior que uma execução em segundos.
- Os preços vêm do DexScreener, e não de uma cotação real de venda (Jupiter), que é o que a Fase 2 vai usar.

## Resultado

| Entrada | Entradas | Fechadas | Bateram 2x | Com ganho | Retorno médio (bruto) | Mediana |
| --- | --- | --- | --- | --- | --- | --- |
| Na primeira aprovação | 61 | 45 | 9 | 5 | −62% | −81% |
| Aprovação com idade ≥ 15 min | 39 | 21 | 8 | 2 | −63% | −87% |
| Aprovação com idade ≥ 30 min | 30 | 17 | 4 | 2 | −54% | −56% |
| Aprovação com idade ≥ 60 min | 13 | 7 | 1 | 1 | −50% | −52% |

- Das 45 operações fechadas na entrada imediata, 40 saíram no stop. A queda costuma acontecer de uma vez: entre dois snapshots, o preço vai de perto da entrada para −80% ou pior.
- O pico mediano depois da entrada foi 1,17x: na maioria dos tokens, o preço quase não sobe depois da aprovação.

## Sinal de insiders atrasado

Em 11 tokens, o RugCheck só marcou redes de insiders depois da aprovação. A aprovação veio, na mediana, 6 minutos depois da detecção, e o sinal, 19 minutos depois (atraso mediano de 11 minutos, máximo de 134).

| Idade mínima antes de aprovar | Sinais atrasados que pegaria |
| --- | --- |
| 15 min | 4 de 11 |
| 20 min | 6 de 11 |
| 30 min | 7 de 11 |
| 60 min | 9 de 11 |

Uma idade mínima melhora o filtro anti-golpe, mas, pela tabela anterior, não torna a entrada lucrativa.

## Leitura

1. O screener é um filtro anti-golpe e funciona como tal: os reprovados da amostra 1 foram 20 acertos em 20. Mas **"passou no screener" não é sinal de compra**. Depois da migração, a maioria dos tokens só cai.
2. A Fase 2, como está nos requisitos, tende a reprovar no próprio gate (expectativa > 0). Isso é um resultado válido do projeto ("medir com honestidade"), mas vale saber antes de investir semanas nela.
3. Antes de construir o motor da Fase 2, vale estudar com os dados coletados um **sinal de entrada** além do screener: momento, volume ou fluxo de compradores. Qualquer regra nova de entrada é decisão do autor, com ADR.

Repetir esta análise em 24/10, com mais dados e já com os snapshots que têm `pool_sol`.

# Revisão do screener — amostra 1 (reprovada)

- **Data da revisão:** 21/10/2026
- **Revisor:** Claude, a pedido de Luis Henrique
- **Amostra:** `/screener/sample.csv?seed=1`, com 20 aprovados e 20 nunca aprovados, baixada às 15:47 (Brasília)
- **Versão do screener:** `1+1191b5cc`
- **Resultado:** não serve como gate. Revelou o erro de medida de liquidez corrigido no ADR 0016.

## Método

Para cada token, o preço a partir da primeira aprovação (ou da primeira avaliação, nos reprovados) foi comparado com os snapshots do próprio coletor. O estado atual veio do DexScreener, incluindo o SOL de fato no pool (`liquidity.quote`). A janela é curta: no máximo 4h depois da aprovação.

## Resultado

| Grupo | Acertou | Errou | Indeterminado |
| --- | --- | --- | --- |
| Aprovados (falso positivo = errou) | 2 | 16 | 2 |
| Nunca aprovados (falso negativo = errou) | 20 | 0 | 0 |

## Erros encontrados

- **5 aprovados já mortos** (Gemini, DeepSeek, kimchi/acc `GjvT…`, HUMANOID e BOOBS): a liquidez do provedor ficava em torno de 18 SOL, com menos de 1 SOL no pool. Um deles (kimchi/acc `HVLQ…`) foi reaprovado 73 vezes depois de morrer. Causa e correção: ADR 0016.
- **11 aprovados vivos** caíram de 84% a 100% em cerca de uma hora depois da aprovação. Alguns subiram de 26% a 196% antes. Esta amostra não mostra se quem vendeu foi o criador ou insiders.
- **2 indeterminados** (USOE `KA4D…` e NAFF `144J…`): market cap de cerca de US$ 160 milhões, mais de 5.000 SOL no pool, preço subindo em degraus regulares e cerca de 15 compras para cada venda. O USOE tem 31 holders. Não colapsaram, mas o padrão não é natural.
- Três aprovados (KIMCHI, o/acc e YouTube) só foram reprovados por redes de insiders depois. O sinal do RugCheck aparece com atraso.
- **Candidato a falso negativo:** Alpenglow (`Fy32…`), reprovado só por redes de insiders. No fim, estava 38% acima, com 51 SOL no pool.
- Dois tokens (solcat e PUMPLON) continuavam na curva do pump.fun, sem migração, apesar de o detector ter registrado uma.

## Conclusões e próximos passos

1. Liquidez pelo SOL do pool (ADR 0016), com deploy depois do gate da Fase 0.
2. A decidir: um critério de queda a partir do pico, para não reaprovar um token em colapso.
3. Refazer a revisão com uma amostra nova, só de tokens avaliados pela versão 2 das regras.

O CSV com o veredito e o comentário de cada token (`revisao-screener-semente1-preenchida.csv`) está com o autor.

# Laboratório de sinais de entrada — 21/10/2026

Continuação do [backtest preliminar](2026-10-21-backtest-preliminar.md). Pergunta: algum sinal de entrada, além da aprovação do screener, ou alguma saída diferente melhora o resultado?

Reproduzir: `docker compose exec -T dashboard python - [alvo] [tempo_min] < scripts/laboratorio_sinais.py`.

## Método

- **Entrada:** uma por token, no primeiro snapshot em que a avaliação do screener *daquele snapshot* aprovou, o market cap é ≥ 30 SOL e o sinal é verdadeiro. O sinal usa só dados até aquele instante.
- **Saída:** stop de −40%, metade no alvo com o resto protegido no preço de entrada, e tempo máximo. Uma operação ainda aberta é avaliada pelo último preço.
- **Divisão:** os tokens são divididos ao meio pelo horário de detecção (corte às 16:51 UTC). A exploração tem menos operações, porque o screener só entrou no ar às 14:25 UTC, e os tokens mais antigos já estavam mortos quando foram avaliados.
- **Limitações:** um dia, sem custos, preços do DexScreener e snapshots a cada ~1,5 min. Não há contagem de compradores e vendedores, e holders só aparece em 3% dos snapshots.

## Resultado

Retorno médio por operação (bruto), exploração | validação:

| Entrada \ Saída | 2x, 6h (regra atual) | 1,3x, 30 min | 1,5x, 60 min | 1,2x, 15 min |
| --- | --- | --- | --- | --- |
| Só a aprovação (n = 20 \| 51) | −39% \| −38% | −43% \| −14% | −42% \| −28% | −24% \| −17% |
| Alta ≥ 25% em 5 min (n = 7 \| 20) | −37% \| −19% | −23% \| +6% | −32% \| −1% | −6% \| −3% |
| **Alta ≥ 25% + volume 5 min ≥ 10% do market cap** (n = 5 \| 15) | −24% \| +4% | −17% \| **+30%** | −29% \| +19% | −2% \| +10% |
| Volume ≥ 10% do market cap (n = 13 \| 39) | −22% \| −45% | −29% \| −22% | −28% \| −33% | −24% \| −27% |
| Perto do pico, ≥ 80% (n = 11 \| 40) | −47% \| −36% | −50% \| −9% | −51% \| −20% | −20% \| −8% |

Também testei: altas de 10% e de 50%, volume de 5% e de 20%, combinações com "perto do pico" e repique depois de −50%. Nenhuma ficou positiva nas duas metades.

## Leitura

- **Saídas mais curtas ajudam em quase todas as entradas.** A alta depois da aprovação dura pouco, e o stop de −40% não protege, porque a queda vem inteira entre dois snapshots.
- **A melhor família é alta forte com volume, saindo rápido.** Ela ficou positiva na validação em todas as saídas curtas, mas foi negativa na exploração, com só 5 operações. Foram cerca de 70 combinações testadas: a melhor parecer boa é esperado, mesmo sem vantagem real. **Isto é uma hipótese, não um resultado.**

## Hipótese pré-registrada (H1)

Registrada antes de ver os dados de teste, para não ser ajustada a eles:

- **Entrada:** screener aprovou no snapshot, market cap ≥ 30 SOL, alta ≥ 25% nos últimos 5 min e volume de 5 min ≥ 10% do market cap.
- **Saída:** stop −40%, metade em 1,3x com o resto protegido na entrada, e tudo vendido em 30 min.
- **Dados de teste:** só tokens detectados a partir de 22/10/2026 00:00 UTC até o fim da detecção da janela (25/10 00:00 UTC). Depois de 24/10, a entrada também exige `pool_sol` ≥ 10 SOL (ADR 0016).
- **Critério, proposto e a confirmar pelo autor:** ≥ 30 operações e retorno médio > +5% por operação depois de 3% de custo de ida e volta. Se falhar, H1 é descartada e não é reajustada nos mesmos dados.

Mesmo aprovada, H1 é só uma candidata para a regra de entrada da Fase 2. Ela muda as regras de negócio (alvo e tempo de saída), então precisa de decisão do autor e de ADR.

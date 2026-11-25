# Revisão manual do screener — gate da Fase 1

O gate da Fase 1 ("screener avaliou ≥ 200 tokens e o autor revisou manualmente uma amostra de aprovados e reprovados") foi cumprido em 22/10/2026 com a **amostra 2**. A tag é a v0.2.0.

| Amostra | Data | Versão | Resultado | Arquivo |
| --- | --- | --- | --- | --- |
| 1 | 21/10/2026 | `1+1191b5cc` | Reprovada como gate: revelou o erro de medida de liquidez corrigido no ADR 0016 | [amostra 1](fase-1-screener-amostra-1.md) |
| 2 | 22/10/2026 | `2+1191b5cc` | **Gate cumprido:** 222 tokens avaliados; revisão conferida pelo autor | [amostra 2](fase-1-screener-amostra-2.md) |

Conclusão que guiou o resto do projeto: **o screener filtra golpe evidente, mas não é sinal de entrada.** Na amostra 2, 16 dos 20 aprovados erraram; os 20 nunca aprovados acertaram.

Os CSVs preenchidos ficaram com o autor, fora do repositório.

## Para uma revisão nova

Passo a passo em `docs/runbooks/painel.md` (seção Screener). Registre num arquivo novo nesta pasta, no formato da amostra 2:

- data, revisor, semente da amostra, versão do screener e tokens avaliados;
- a regra de veredito, fixada **antes** de olhar os casos;
- a tabela de acertos e erros por grupo, os erros encontrados e as conclusões.

Qualquer mudança de limite é uma mudança de risco: ela vira decisão do autor, registrada no `config.yaml` com justificativa e, se mudar uma regra, num ADR.

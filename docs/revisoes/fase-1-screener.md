# Revisão manual do screener — gate da Fase 1

> Modelo. Preencha depois de revisar a amostra (passo a passo em `docs/runbooks/painel.md`, seção Screener).

- **Data da revisão:** _a preencher_
- **Revisor:** Luis Henrique
- **Amostra:** `/screener/sample.csv?seed=_` — 20 aprovados e 20 nunca aprovados
- **Versão do screener:** _a preencher (aparece no painel e no CSV)_
- **Tokens avaliados até a data:** _a preencher (gate: ≥ 200)_

## Resultado

| Grupo | Acertou | Errou | Taxa de acerto |
| --- | --- | --- | --- |
| Aprovados (falso positivo = errou) | | | |
| Nunca aprovados (falso negativo = errou) | | | |

**Critério de "acertou":**
- **Aprovado:** o token não era golpe evidente nas horas seguintes (sem rug, sem venda impossível, sem dump do criador ou de insiders).
- **Nunca aprovado:** havia motivo real para descartar o token, mesmo que ele tenha subido depois.

## Erros encontrados

| Mint | Grupo | O que aconteceu | Critério envolvido |
| --- | --- | --- | --- |
| | | | |

## Conclusões e ajustes propostos

- _Ex.: o top 10 de 30% reprova tokens bons? A liquidez mínima de 10 SOL é alta ou baixa demais?_
- Qualquer mudança de limite é uma mudança de risco: ela vira decisão do autor, registrada no `config.yaml` com justificativa e, se mudar uma regra, num ADR.

## CSV preenchido

Anexar ao PR da Fase 1, ou colar aqui as linhas com veredito.

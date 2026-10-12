# ADR 0003 — Modelo de dados e parâmetros de risco não definidos nos requisitos

- **Status:** aceito
- **Data:** 2026-10-12
- **Decisores:** Luis Henrique (aprovou as recomendações abaixo)

## Contexto

Ao transformar o modelo de dados do documento de requisitos em tabelas, apareceram lacunas: a regra de saída parcial não cabe numa única linha de `trades`, e alguns parâmetros de risco estavam descritos só qualitativamente ("janela curta") ou não estavam descritos (o que acontece com um token depois de 48h).

Critério usado em cada decisão: fechar a diferença entre simulação e realidade, que o documento aponta como o maior risco do projeto, e seguir as práticas usuais de sistemas de negociação.

## Decisões de modelagem

### 1. Execuções separadas das posições: tabela `trade_fills` (8ª tabela)

A regra "ao atingir 2x, vende 50%; o resto segue com stop no preço de entrada" gera duas vendas por posição, com preços, horários e hashes diferentes.

- `trades` passa a representar a **posição** (modo, token, status, abertura, fechamento, motivo final, checklist que aprovou a entrada).
- `trade_fills` guarda **cada execução**: lado (compra/venda), motivo da venda, quantidade, SOL, preço **cotado** e preço **efetivo**, impacto de preço, rota, cotação SOL/BRL, valor em BRL e hash.

Por quê:
- É a separação padrão em sistemas de negociação (ordem/posição × execução).
- Ter preço cotado e efetivo em cada execução mede a divergência exigida pelo gate da Fase 2 em 100% dos trades.
- O ganho de capital por custo médio (RFI2) é calculado execução a execução, como a Receita considera cada alienação.
- Novas regras de saída (ex.: venda em três partes) não exigem mudar o schema.

Custos (`trade_costs`) podem apontar para a execução que os gerou.

### 2. Snapshots em SOL + cotação; operações em SOL e BRL

- `token_snapshots`: valores em SOL e a cotação SOL/BRL do momento. O valor em BRL sai exato dessas duas colunas, sem duplicar dados em milhões de linhas.
- `trade_fills`, `trade_costs` e `bankroll_events`: SOL **e** BRL gravados explicitamente, com a cotação usada, como pede o documento. São os registros com valor fiscal.

### 3. Critérios do screener em JSONB, com versão

`screener_results` guarda `criteria` (JSONB com o valor medido e o resultado de cada critério), `score`, `approved` e `screener_version`. Os critérios vão ser calibrados na Fase 1; com a versão gravada, dá para comparar falsos positivos e negativos entre versões sem migração a cada ajuste.

### 4. Integridade garantida pelo banco, não só pelo código

- No máximo uma posição aberta por token em cada modo (índice único parcial) — regra de entrada 5.
- Posição fechada exige `closed_at` e `exit_reason`; venda exige motivo; devolução de aluguel é negativa.
- `bankroll_events`: o saldo depois precisa ser igual ao saldo antes mais a variação.
- Nenhum `DELETE` para os serviços; chaves estrangeiras com `RESTRICT` (RF1.4: nada é apagado).
- Chaves com `GENERATED ALWAYS AS IDENTITY`: o banco gera os ids e os serviços não precisam de permissão em sequências.
- Enums como `TEXT` + `CHECK`, para que um valor novo seja uma migração simples.

## Decisões de parâmetros

| Parâmetro | Valor | Fundamento |
| --- | --- | --- |
| Monitoramento após 48h | 1 snapshot/hora até 7 dias; depois 1 checagem/dia até a morte | Sem isso, mortes tardias não seriam registradas e a base teria viés de sobrevivência (risco listado no documento) |
| Janela da saída de emergência | 5 minutos | Rug pulls removem liquidez em segundos ou minutos; uma janela maior reagiria tarde demais |
| Tetos de banca no código | Iguais aos valores do documento | RF4.5: subir um teto exige código, ADR e PR, não só editar o YAML |
| Teto de impacto de preço | 5% (configurado: 2%) | Margem para calibrar no paper trading sem permitir entradas com impacto absurdo |

Todos ficam em `config/config.yaml` (exceto os tetos, em `src/botsolana/core/limits.py`) e podem ser revistos com dados do paper trading.

## Consequências

- O modelo de dados passa de 7 para 8 tabelas; `docs/requisitos.md` foi atualizado.
- O motor de simulação (RF3) e o de execução (RF4) gravam uma linha em `trade_fills` por compra ou venda.

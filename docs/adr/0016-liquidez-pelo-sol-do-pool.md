# ADR 0016 — RF2.3: liquidez medida pelo SOL de fato no pool

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0005 (snapshots de mercado) e ADR 0010 (critérios do screener)

## Contexto

Na primeira revisão manual do screener (amostra de 40 tokens, semente 1; ver `docs/revisoes/fase-1-screener-amostra-1.md`), 16 dos 20 aprovados eram erros. Cinco deles já estavam mortos quando foram aprovados, e um foi reaprovado 73 vezes depois de morrer.

A causa é a medida de liquidez. O coletor gravava `liquidity.usd` do DexScreener convertido para SOL. Esse valor soma os dois lados do pool, com o token valendo o preço do próprio pool. Quando o token morre, quase todo o supply volta para o pool, e a "liquidez" fica perto do market cap: cerca de 18 SOL. No caso do Gemini, eram US$ 1.917 de liquidez para **0,27 SOL** no pool. Como o mínimo é 10 SOL, o token morto passava.

## Opções

1. **Coluna nova `pool_sol` com `liquidity.quote`** (o SOL do par cotado em wSOL). `liquidity_sol` continua como está.
2. Reaproveitar `liquidity_sol` com o novo significado. Não muda o schema, mas os snapshots antigos e os novos passam a significar coisas diferentes na mesma coluna.
3. Ler as reservas do pool on-chain pela Helius. Não depende do DexScreener, mas custa créditos, e o orçamento já está em cerca de 113 mil dos 150 mil por dia.

## Decisão

Opção 1.

- Migração `0004`: coluna `token_snapshots.pool_sol`, `NUMERIC(30, 9)`, não negativa e anulável.
- O cliente do DexScreener lê `liquidity.quote` e escolhe o par com **mais SOL no pool**. A liquidez do provedor só desempata. Antes, um pool com liquidez inflada pelo próprio token podia ganhar.
- O RF2.3 compara `pool_sol` com `screener.min_liquidity_sol`. O limite continua em **10 SOL**, agora de SOL de verdade. Isso é mais rigoroso que antes: um pool equilibrado com 10 SOL tinha cerca de 20 SOL de "liquidez".
- A chave do critério em `screener_results.criteria` continua `min_liquidity_sol`, para o histórico seguir comparável. `RULES_VERSION` sobe para `2`, e as avaliações novas aparecem com outra versão.
- As razões volume/liquidez da pontuação (`criteria.ranking`) também passam a usar `pool_sol`.

## Consequências

- Os snapshots antigos ficam com `pool_sol` nulo. O screener só avalia o snapshot mais recente, então não há avaliação retroativa.
- Snapshot sem `liquidity.quote` fica com `pool_sol` nulo, e o critério sai `unknown`: o token é reprovado.
- A mudança vale para o coletor, que precisa reiniciar. Isso zera o gate de 72h da Fase 0 (ADR 0014), então o deploy fica para depois do fechamento do gate, em 24/10.
- A revisão do gate da Fase 1 precisa ser refeita com uma amostra nova, de tokens avaliados pela versão 2.
- Pendente: o critério de token morto (`collector.snapshots.dead_liquidity_sol`, RF1.4, limite 0) ainda usa a liquidez do provedor, que quase nunca zera. Mudar isso altera a coleta e fica para uma decisão à parte.

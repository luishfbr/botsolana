# ADR 0005 — Snapshots de mercado

- **Status:** aceito
- **Data:** 2026-10-12
- **Decisores:** Luis Henrique

## Contexto

Com a detecção pronta (ADR 0004), o coletor precisa gravar preço, liquidez, volume e market cap com a frequência decrescente do RF1.3, cotar SOL/BRL e marcar os tokens que morrem (RF1.4).

## Decisões

1. **Cliente HTTP: `httpx`** (no lugar de `aiohttp`). Assíncrono, timeouts por padrão e transporte simulável nos testes, sem rede. Toda chamada passa por uma base comum com timeout, até 3 tentativas com backoff e `Retry-After`, limite por minuto por provedor, resposta máxima de 5 MiB, só https e sem seguir redirecionamentos.
2. **JSON lido com `Decimal`.** A API do DexScreener devolve números JSON; lê-los como float perderia precisão antes de chegarem ao banco.
3. **Conversão USD → SOL pela taxa do próprio par** (`priceUsd / priceNative`). Só pares cotados em wSOL são aceitos; com mais de um par, vale o de maior liquidez. Liquidez gravada é a **total do pool** (os dois lados), em SOL.
4. **Token sem dados no provedor também ganha um snapshot**, com valores nulos. Registra que foi checado e evita consultá-lo a cada ciclo.
5. **Morte = liquidez ≤ `dead_liquidity_sol`** (hoje 0). O token sai do monitoramento, mas nunca é apagado.
6. **Sem tabela de heartbeat.** Os próprios snapshots servem de sinal de vida para estimar paradas inesperadas, com precisão de 1 a 15 minutos. Uma tabela dedicada exigiria mudança de schema sem ganho relevante para os gates.
7. **Falha do provedor de mercado abre lacuna** do componente `market_data`; falha da cotação SOL/BRL **não** impede o snapshot (gravado com `sol_brl_rate` NULL e aviso no log).

## Consequências

- `config.yaml` ganha `providers.dexscreener`, `providers.sol_brl` e `collector.snapshot_tick_seconds`.
- Holders, top 10 e autoridades continuam NULL nos snapshots até a etapa da Helius.
- O formato real das respostas precisa ser confirmado no primeiro teste no PC; payloads inesperados aparecem no log como `dexscreener_invalid_pair` ou `dexscreener_unexpected_payload`.

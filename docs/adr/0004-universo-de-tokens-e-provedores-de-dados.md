# ADR 0004 — Universo de tokens e provedores de dados

- **Status:** aceito
- **Data:** 2026-10-12
- **Decisores:** Luis Henrique
- **Resolve:** questão em aberto "Qual provedor de dados principal?" do documento de requisitos

## Contexto

O RF1 pede "detectar tokens novos" e gravar snapshots frequentes. A Solana tem dezenas de milhares de lançamentos de meme coins por dia, quase todos na curva de bonding do pump.fun. Os planos gratuitos dos provedores (premissa do documento para as Fases 0 a 2) não comportam snapshots de todos eles:

| Provedor | Plano gratuito (outubro de 2026) |
| --- | --- |
| Helius | 1M créditos/mês; RPC 10 req/s; DAS 2 req/s; WebSocket padrão. RPC simples = 1 crédito, DAS e `getProgramAccounts` = 10 |
| Birdeye | 30 mil créditos/mês, 1 req/s |
| DexScreener | Sem chave; 300 req/min nos endpoints de pares, até 30 tokens por chamada |
| GeckoTerminal | Sem chave; pools novos atualizados a cada 60s |
| PumpPortal | WebSocket gratuito com eventos de token novo e de migração (confirmar formato no primeiro teste real) |

## Decisão 1 — Universo: tokens migrados do pump.fun para um pool de DEX

O coletor acompanha os tokens no momento em que **migram da curva de bonding para um pool de DEX** (PumpSwap, Raydium), e a partir daí até morrerem.

| Opção | Prós | Contras |
| --- | --- | --- |
| **Só migrados (escolhida)** | Liquidez da migração travada (elimina o rug mais comum); pool real para o swap de R$ 10 via Jupiter; volume cabe no gratuito | Perde a fase de bonding |
| Incluir a curva de bonding | Base mais completa | Exige plano pago; fase com risco de rug muito maior |

Não há viés de sobrevivência **dentro** desse universo: todo token migrado é gravado no momento da migração, e os que morrem continuam na base (RF1.4).

## Decisão 2 — Combinação de provedores, atrás de interfaces

| Dado | Provedor | Observação |
| --- | --- | --- |
| Detecção de migrações (RF1.1) | PumpPortal (WebSocket) | GeckoTerminal como reserva, em commit posterior |
| Preço, liquidez, volume, market cap (RF1.2) | DexScreener | Em lote, 30 tokens por chamada |
| Top 20 holders e autoridades | Helius (gratuito) | Com orçamento de créditos no `config.yaml`; o coletor reduz a frequência sozinho e registra quando faz isso |
| Contagem de holders | Helius DAS | Só em pontos fixos: detecção, 1h, 6h, 24h e 48h |
| Cotação SOL/BRL | Ticker público SOL/BRL da Binance | CoinGecko como reserva |

Cada provedor fica em `src/botsolana/providers/` atrás de uma interface, para que possa ser trocado sem mexer no coletor. Todo dado de terceiros é validado com Pydantic na entrada (CLAUDE.md §4).

A assinatura da Helius Developer (US$ 49/mês, ~R$ 270, mais que a banca) só será considerada se os dados do coletor mostrarem que o gratuito não basta antes do paper trading.

## Decisão 3 — Dependência nova: `websockets`

Para o WebSocket do PumpPortal. Biblioteca madura, mantida e sem dependências transitivas. O cliente HTTP (`httpx`) entra no commit que usar DexScreener/Helius.

## Consequências

- O documento de requisitos passa a definir "tokens novos" como tokens migrados para DEX.
- Um segredo novo (`helius_api_key`) será necessário quando a etapa de holders for implementada.
- Tokens do pump.fun têm 6 casas decimais por padrão do protocolo; a detecção grava esse valor e o enriquecimento via Helius confirma on-chain.
- A estratégia fica restrita a tokens que já passaram pela migração; se isso mudar, um novo ADR substitui este.

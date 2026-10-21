# ADR 0009 — Falhas on-chain por token e mints ignorados

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0004 (provedores), ADR 0006 (coleta em janelas e lacunas) e ADR 0008 (gate de 72h no painel)

## Contexto

Em 21/10/2026, às 12:39 UTC, o PumpPortal mandou uma "migração" `pump-amm` cujo mint é o **USDC** (`EPjFWdd5…`). O detector gravou o USDC como token. A Helius recusa `getTokenLargestAccounts` para ele, porque o mint tem milhões de contas, e devolve o erro JSON-RPC `-32600`.

No coletor, qualquer `ProviderError` em um único token:

1. abria uma lacuna de falha no componente `onchain_data` inteiro;
2. encerrava o ciclo, e os tokens que vinham depois ficavam sem dado on-chain;
3. zerava a contagem das 72h do gate da Fase 0, que começa no fim da última lacuna de falha.

Isso se repetia a cada checagem do USDC: de minuto em minuto nas primeiras 2h e de hora em hora até completar 48h de idade. No mesmo período, dois tokens legítimos tiveram uma falha isolada com o mesmo código.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| **Mints ignorados + falha isolada por token (escolhida)** | Resolve o USDC e qualquer outro token recusado; o gate passa a medir o coletor de fato | Mais um parâmetro de configuração |
| Só a lista de mints ignorados | Simples | Outro token recusado derruba tudo de novo |
| Só isolar a falha por token | Resolve qualquer token | O USDC continua no banco gastando créditos a cada checagem |

## Decisão

1. **Mints ignorados.** `collector.ignored_mints` no `config.yaml` (endereço → motivo), inicialmente com USDC, USDT e wSOL. O detector não grava esses mints. Os que já estão no banco ficam lá (RF1.4), mas `alive_tokens` os deixa de fora, sem mudança de schema e sem marcar `dead_at`, que significa "liquidez zerada".
2. **Dois tipos de falha do provedor.**
   - `ProviderResponseError` (subclasse de `ProviderError`): o provedor respondeu, mas recusou o pedido. Na Helius, isso vale para os códigos `-32600` (pedido inválido), `-32602` (parâmetros inválidos) e `-32010` (conta fora dos índices secundários). Só o token falha: ele espera `token_failure_backoff_seconds`, a espera dobra a cada falha até `token_failure_backoff_max_seconds`, e os outros tokens do ciclo seguem. Nenhuma lacuna é aberta.
   - Qualquer outro `ProviderError` (rede, timeout, HTTP 5xx, limite de taxa `-32429`, erro interno ou código desconhecido) continua tratado como provedor indisponível: abre lacuna e encerra o ciclo.
3. **Gate da Fase 0.** Uma falha de um único token, com o provedor funcionando, **não** é lacuna e não zera as 72h. Uma lacuna representa o coletor ou o provedor indisponível.
4. A mensagem do erro JSON-RPC (truncada) passa a ir para o log, junto com o código.

## Consequências

- O log `onchain_token_failed` (mint, erro, falhas, espera) é o registro dessas falhas. O painel ainda não as mostra.
- Um token que sempre falha fica sem dado on-chain. Pelo backoff, ele é tentado cerca de 12 vezes nas primeiras 48h, em vez de ~180.
- A lista de códigos tratados como falha do pedido é fixa no código (`REQUEST_ERROR_CODES` em `providers/helius.py`). Um código desconhecido continua abrindo lacuna, o que é o lado seguro.
- A espera por token fica em memória e recomeça do zero quando o coletor reinicia.

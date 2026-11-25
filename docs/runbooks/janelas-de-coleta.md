# Runbook — Janelas de coleta e orçamento da Helius

Decisão: [ADR 0006](../adr/0006-coleta-em-janelas.md) e [ADR 0018](../adr/0018-ciclo-de-cobranca-e-janela-2.md). Requisito: RF1.6.

> **Situação atual (ADR 0032):** o projeto foi encerrado como estudo e a janela 2 (21–29/11/2026) foi cancelada. O `config/config.yaml` só tem a janela 1, que já passou. Com isso, o coletor sobe e só atualiza o mercado dos tokens que já estão no banco; num banco novo, não faz nada. Para coletar, defina uma janela futura (abaixo) e use a sua própria chave da Helius.

## O que acontece em cada momento

| Momento | Detecção (PumpPortal) | Mercado (DexScreener) | On-chain (Helius) |
| --- | --- | --- | --- |
| Antes da janela | pausada (`planned_pause`) | tokens já detectados | pausado (`planned_pause`) |
| Janela, até 48h antes do fim | **ligada** | todos os tokens | tokens com até 48h de vida |
| Últimas 48h da janela | pausada (`planned_pause`) | todos os tokens | tokens com até 48h de vida |
| Depois da janela | pausada (`planned_pause`) | até a morte de cada token | pausado (`planned_pause`) |

A regra de não abrir posições nas últimas 6h da janela (`stop_entries_before_end_hours`) existe em `collector/windows.py` (`entries_allowed`), mas nunca foi ligada ao serviço `paper` (ADR 0032).

## Definir a janela do ciclo

1. Edite `collector.windows` em `config/config.yaml` (horários em UTC, com `Z`):

   ```yaml
   windows:
     - start: "2026-12-21T00:00:00Z"
       end: "2026-12-29T00:00:00Z"
   ```

2. Regras validadas na inicialização: as janelas ficam em ordem, sem sobreposição, e cada uma dura mais que as 48h de corte da detecção.
3. Faça commit pelo fluxo normal (PR) e reinicie o coletor: `docker compose up -d collector`.

O PC precisa ficar ligado durante toda a janela. Fora dela, se o PC estiver ligado, o coletor continua só com os snapshots de mercado. Se estiver desligado, nada se perde além desses snapshots, e as lacunas ficam registradas.

## Orçamento de créditos

- Orçamento diário = créditos do ciclo (1M) menos a reserva (10%), divididos pelos dias de janela **dentro do ciclo de cobrança**. O ciclo renova no dia `providers.helius.billing_cycle_day` (hoje 20; ADR 0018), e não no dia 1.
- Uma janela por ciclo, começando um dia depois da renovação. Duas janelas no mesmo ciclo dividem os mesmos créditos.
- Tokens com menos de 2h usam o orçamento inteiro. Os mais velhos só gastam até o ritmo do dia, para que a manhã não consuma o que os tokens novos vão precisar à tarde.
- Quando o orçamento do dia acaba, aparece no log `helius_daily_budget_exhausted`. Tokens pulados por ritmo aparecem como `onchain_throttled`.
- Uma janela que atravesse a renovação tem o orçamento dividido entre os dois ciclos.

### Custo real por token (revisão da estimativa do ADR 0006)

O ADR 0006 estimou ~85 mil créditos/dia, contando 1 crédito por checagem. A implementação gasta:

| Item | Créditos |
| --- | --- |
| Maiores contas (cada checagem) | 1 |
| Supply e autoridades (no máximo 1x/hora, com cache) | 1 |
| Donos das contas (só contas novas, com cache) | 1 por lote |
| Contagem de holders (0h, 1h, 6h, 24h, 48h) | 10 por página de 1.000 contas |

Estimativa feita antes da janela 1: ~120 checagens nas 2h + 46 até 48h + ~50 de mint e donos + 5 contagens × 10 a 50 ≈ 270 a 470 créditos por token, ou 4 a 7 dias de janela por ciclo.

**Medido em 21/10, primeiro dia da janela 1 (ADR 0018):** 22.908 créditos pelo coletor (~25 mil pelo painel da Helius) para 259 tokens, cerca de 90 a 100 por token. É uma medição parcial: esses tokens ainda não tinham passado pelas 48h on-chain, então o custo final por token é maior. Com ela, a janela 2 foi planejada com 8 dias provisórios. Se for definir uma janela nova, meça o consumo nos primeiros dias com as consultas abaixo e com o painel da Helius. O coletor grava os créditos que ele mesmo contou em `provider_usage`, a cada 30 s. Se ele cair, perde no máximo os últimos 30 s, e o dia contado é o UTC.

## Consultas úteis

```sql
-- Créditos e requisições contados pelo coletor, por dia (UTC)
SELECT day, credits, requests, updated_at
FROM botsolana.provider_usage
WHERE provider = 'helius'
ORDER BY day DESC;

-- O coletor está vivo? (batimento a cada 30 s)
SELECT service, last_beat_at, now() - last_beat_at AS atraso, started_at, version
FROM botsolana.service_heartbeats;

-- Checagens on-chain e contagens de holders por dia (base da estimativa de créditos)
SELECT date_trunc('day', ts) AS dia,
       count(*) FILTER (WHERE top_holders IS NOT NULL) AS checagens,
       count(*) FILTER (WHERE holders IS NOT NULL)     AS contagens,
       count(DISTINCT mint) FILTER (WHERE top_holders IS NOT NULL) AS tokens
FROM botsolana.token_snapshots
GROUP BY 1 ORDER BY 1 DESC;

-- Lacunas que contam como falha (pausas planejadas não contam)
SELECT component, started_at, ended_at, reason
FROM botsolana.collector_gaps
WHERE reason <> 'planned_pause'
ORDER BY started_at DESC;
```

Para o gate "≥ 90% dos dias de janela sem falha", considere só a parte de cada lacuna que cai dentro de uma janela. Uma parada inesperada que comece na janela e termine depois dela é registrada inteira com o motivo de falha.

## Carteira de teste (gate da Fase 0)

O coletor importa as transações de uma carteira pelo **endereço público** (ADR 0008). Isso roda sempre, inclusive fora da janela, a cada `poll_seconds`.

1. Use uma carteira exclusiva para teste, com poucos centavos de SOL.
2. Coloque só o endereço público em `collector.test_wallet.address` no `config/config.yaml`. **Nunca** coloque a chave privada nem a frase de recuperação, e o config recusa tudo que não for um endereço.
3. Reinicie o coletor (`docker compose up -d collector`). Faça uma transferência pequena e espere até `poll_seconds`.

Custo: 1 crédito por consulta e 1 por transação nova, cerca de 300 por dia. Esses créditos entram em `provider_usage`.

Na primeira importação, o coletor traz no máximo `signatures_page_size × max_pages_per_poll` transações, da mais recente para trás. O histórico mais antigo que isso é ignorado, e o log avisa com `test_wallet_history_truncated`. A cotação SOL/BRL gravada é a do momento da importação.

```sql
SELECT block_time, succeeded, sol_delta, sol_delta_brl, fee_sol, token_deltas
FROM botsolana.wallet_transactions
ORDER BY block_time DESC;
```

## Conferências que nunca foram feitas

Estas conferências ficaram pendentes desde o primeiro teste real e não foram registradas antes do encerramento (ADR 0032). Se voltar a usar o top 10 ajustado (RF2.4), faça-as antes:

- **Exclusão do pool no top 10:** o coletor assume que o dono da conta do pool é o próprio endereço do pool informado pelo DexScreener, como acontece no PumpSwap. Confira num token real se a maior conta foi marcada como `"pool do token"` em `top_holders`. Se não foi, adicione o dono certo em `collector.onchain.excluded_owners`.
- **Autoridades dos pools Raydium:** os endereços em `excluded_owners` precisam ser conferidos num explorer.

# ADR 0030 — Carteiras por mercado e carteiras vencedoras no laboratório

- **Status:** aceito
- **Data:** 2026-11-01
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0025 (laboratório), ADR 0026 (aba migrated) e ADR 0027 (limites do dia)

## Contexto

A rodada 6 terminou com 381 tokens no controle da aba soon (análise no diário, `docs/analises/estudo-laboratorio.md`):
- o resultado muda de um dia para o outro: −7,7% em 31/10 e +0,1% em 01/11;
- nenhum corte das mais de 35 métricas de entrada se repetiu de um dia para o outro. O "dev ainda segura tokens" trocou de sinal entre as rodadas;
- a meta do autor (sair rápido com 5%) não funciona na aba soon. A ida e volta custa 3,26%, e tocar 1,05x antes de −10% é cara ou coroa (C6).

O autor pediu diversificação: várias carteiras, cada uma especializada num tipo de mercado, com mais acerto e com a meta de 5%.

## Opções consideradas

- **A. Alvo de 1,05x em todas as carteiras.** Recusada: rende +1,5% líquido por acerto, e seria preciso acertar ~87%.
- **B. 5% líquido em todas, inclusive na soon.** Recusada pelo C6.
- **C. 5% líquido só num mercado em que 5% é um movimento de verdade:** pools fundos, algumas horas depois da migração, com taxa de 0,3% em vez de 1,25%. **Escolhida.**
- **D. Um sinal de entrada estruturalmente novo (C5):** carteiras com histórico de lucro, medido no próprio feed, sem dependência nova. **Escolhida, gravando e já filtrando.**
- **E. Vigia do feed e retomada do estado ao religar.** Recusada pelo autor por enquanto. Os buracos ficam anotados na análise.

## Decisões

### 1. Pontuação de carteiras (`lab/smartmoney.py`, `WalletBook`)

- **Fonte:** cada trade da curva (e do pool, quando o pool está assinado) nos tokens que o ledger acompanha desde a criação. O feed já traz a carteira (`user`).
- **Por carteira e por token:** SOL gasto, SOL recebido, tokens comprados, tokens vendidos e o horário da 1ª compra.
- **Um token "fecha" para a carteira** quando ela já vendeu ≥ 90% do que comprou. O resultado é o SOL recebido menos o SOL gasto, e a retenção é o tempo desde a 1ª compra.
- **Viés de sobrevivência:** quando o token sai da memória (morto, parado ou velho), as posições ainda abertas fecham marcadas pelo último preço. Sem isso, uma carteira que nunca vende tokens mortos pareceria vencedora.
- **Carteira vencedora** (fixada antes da rodada 7, em `tracking.smart_money`; valores aprovados pelo autor):
  - ≥ 5 tokens fechados nas últimas 24 h;
  - acerto ≥ 60%;
  - resultado somado > 0;
  - retenção mediana ≥ 20 s. Isso exclui os bots de snipe, que não dá para copiar com 1 s de atraso.
- **Causal:** só conta o que aconteceu antes do momento da decisão. O que a carteira faz depois da nossa entrada não muda a pontuação daquela entrada.
- **Memória:**
  - no máximo 200 mil carteiras; sai a menos recente;
  - até 100 fechamentos por carteira;
  - compras recentes guardadas só pela janela do filtro (60 s);
  - posições abertas só nos tokens em memória.
- **Ao religar, o livro começa vazio** (decisão E). Cada entrada grava o tamanho do livro e há quantos minutos ele existe, para a análise separar o aquecimento.
- **Em cada entrada de todas as estratégias:**
  - `vencedoras_compraram`: carteiras vencedoras distintas que compraram o token nos últimos 60 s;
  - `vencedoras_seguram`: carteiras vencedoras com posição aberta no token;
  - `carteiras_no_livro`;
  - `livro_minutos`.
- **Novo filtro de entrada:** `min_smart_wallets`. É o mínimo de `vencedoras_compraram` e roda por último, depois dos filtros baratos.
- **Limitação:** os pools só são vistos quando estão assinados (aba migrated, 2 h, ou pool fundo, 24 h). A venda no pool de um token fora dessas janelas não aparece, e a posição fecha pelo último preço visto, quando o token sai da memória.

### 2. Pools fundos acompanhados por mais tempo (carteira `estabelecidos`)

- `tracking.deep_pool_min_sol` (100): o pool que chega a esse SOL durante a janela da aba migrated passa a ser acompanhado por `tracking.deep_pool_watch_hours` (24), a contar da migração.
- Ele deixa de ser acompanhado antes disso se ficar `tracking.stale_minutes` sem trades.
- `tracking.deep_pool_max` (150) limita quantos pools ficam assinados ao mesmo tempo na RPC pública. Acima do limite, o pool novo não entra.
- **Barras de 1 minuto** (máxima e mínima) no pool, guardadas por 60 min. Elas dão:
  - `min_drawdown_from_high_pct`: a queda do preço atual em relação à máxima das últimas `high_window_minutes` (30). O pico que o ledger já guarda conta desde a migração e não serve para tokens com horas de vida;
  - `min_rebound_pct`: a alta do preço atual sobre a mínima dos últimos `rebound_window_minutes` (5). Assim não compra enquanto o preço ainda está caindo.
- A janela de 2 a 24 h usa os filtros que já existem: `min_minutes_since_migration: 120` e `max_minutes_since_migration: 1440`.

### 3. Alvo líquido (`take_profit_net_pct`)

- Nova saída opcional em `ExitRules`. O alvo é atingido quando a venda de tudo, agora, renderia esse percentual **depois de taxas e custos**, com a fórmula exata da curva ou do pool sobre as reservas atuais.
- Ela vale ao lado de `take_profit_multiple`: o que vier primeiro.
- O stop continua no preço (`stop_loss_pct`), como em todas as estratégias. Com −5% no preço e os custos do pool, a perda realizada fica perto de −7,5%, mais o gap do C4.
- O `whatif` usa a taxa real de cada trade (a do fill de compra) em vez da taxa fixa da curva, e entende o alvo líquido.

### 4. Relatório por dia e de portfólio

- `python -m botsolana.lab report dias [arquivo]`: uma linha por estratégia e por dia de Brasília (tokens, acerto, média por token, IC 95% e banca).
- No fim, o "portfólio": a soma das carteiras por dia, o pior dia de cada uma e do portfólio, e o desvio padrão diário de cada uma e do portfólio.
- Responde à pergunta do autor: diversificar reduz a variação?

## Consequências

- Nenhuma dependência e nenhuma chamada externa nova: tudo vem do feed que já existe.
- Mais memória e mais trabalho por evento (uma atualização O(1) no livro a cada trade), além de até 150 assinaturas extras na RPC pública. Se a RPC recusar, aparece `lab_feed_subscribe_failed` no log.
- Os campos novos não existem nas rodadas anteriores. O banco não muda de schema: tudo vai no `entry_metrics`, em JSON.
- O filtro das carteiras vencedoras foi fixado antes da rodada e não muda durante ela. Ele só vira regra se a `soon_vencedoras` ficar à frente do controle no pareado e se repetir com dados novos (protocolo do estudo, seção 4).

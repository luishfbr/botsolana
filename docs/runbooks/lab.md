# Runbook — Laboratório de paper trading rápido

Histórico, resultados e conhecimento acumulado: [estudo do laboratório](../analises/estudo-laboratorio.md), que deve ser lido antes de mudar estratégias.

Simulação com carteiras fictícias de 5 SOL por estratégia, a partir dos trades do pump.fun lidos em tempo real da blockchain (ADR 0025). Não usa Docker, Postgres, carteira nem chave.

## Rodar

```bash
uv run python -m botsolana.lab
```

- O computador não pode dormir: se ele dormir, o feed para e as posições ficam sem preço até voltar.
  - **macOS:** `caffeinate -dimsu uv run python -m botsolana.lab`.
  - **Windows:** Configurações → Sistema → Energia → suspensão "Nunca" enquanto conectado (ou `powercfg /change standby-timeout-ac 0`).
  - **Linux:** `systemd-inhibit --what=sleep uv run python -m botsolana.lab`.
- O terminal mostra cada compra e venda simulada e, a cada 30 s, um resumo por estratégia (patrimônio marcado a mercado, resultado, trades fechados, acerto e posições abertas), mais o estado do feed e o atraso.
- O log detalhado (JSON, com as métricas de cada entrada) fica em `data/lab.log`.
- Os trades ficam em `data/lab.sqlite`. Ao reiniciar, as carteiras e as posições abertas voltam de lá.
- Para parar: `Ctrl+C`.

Nos primeiros ~18 min depois de ligar, quase não há entradas. O laboratório só opera tokens que viu nascer, porque os números dos tokens anteriores ficariam incompletos.

## Relatório

```bash
uv run python -m botsolana.lab report
```

Mostra, por estratégia, os trades, o acerto, o P&L em SOL, o P&L médio por trade e o resultado sobre a banca, além dos últimos trades fechados. Funciona com o bot rodando ou parado.

### Por dia e portfólio (ADR 0030)

```bash
uv run python -m botsolana.lab report dias                                    # banco atual
uv run python -m botsolana.lab report dias data/lab.sqlite_v5 data/lab.sqlite_v6  # vários bancos
```

Mostra uma linha por estratégia e por dia de Brasília: tokens, acerto, média por token, IC 95% e banca. No fim vem o portfólio, a soma de todas as carteiras, com o pior dia e o desvio padrão da banca por dia. Diversificar ajuda se o desvio do portfólio fica abaixo do de cada carteira sem piorar a média.

Para análises mais finas, abra o SQLite. A tabela `positions` tem as métricas do momento da entrada em `entry_metrics` (JSON) e a tabela `fills` tem cada execução:

```bash
sqlite3 data/lab.sqlite "select strategy, symbol, exit_reason, cost_sol, proceeds_sol, entry_metrics from positions order by id desc limit 20"
```

## E se a saída fosse outra? (`whatif`)

```bash
uv run python -m botsolana.lab whatif padre_soon_fast_exit   # ou sem nome, para todas
```

Por 10 min depois de cada entrada (`tracking.path_minutes`), o laboratório grava o caminho do preço. Isso continua mesmo depois de a posição fechar. O `whatif` refaz, sobre esses caminhos, uma grade de saídas:

- stop de 10% a 35%;
- alvo de 1,2x a 3x;
- tempo máximo de 2, 5 e 10 min.

O resultado mostra as melhores combinações. A primeira linha é a **calibração**, que compara a estimativa com o resultado real na saída que cada trade de fato teve. Se as duas forem parecidas, a tabela é confiável.

A melhor linha da tabela parece melhor do que é, porque foi escolhida olhando os mesmos trades. Use-a para criar uma variação nova no `lab.yaml` e validar com trades novos.

## Mudar estratégias com o bot rodando

Edite `config/lab.yaml` e salve. Em até 5 s, o terminal mostra uma destas mensagens:

- `✔ config recarregada`: as próximas entradas já usam a versão nova;
- `⚠ lab.yaml com erro`: nada mudou, e o erro diz o campo. Corrija e salve de novo.

| Quero... | Faça |
| --- | --- |
| Testar uma variação | Copie uma estratégia com outro nome. Ela ganha uma carteira nova de 5 SOL. |
| Pausar uma estratégia | `enabled: false`. As posições abertas continuam saindo pelas regras. |
| Mudar uma saída | Mude o `exit:`. Vale para as **próximas** posições; as abertas seguem as regras com que entraram. |
| Tirar um filtro | Apague a linha (filtro ausente = não aplicado). |

### Filtros de entrada disponíveis

| Campo | O que mede |
| --- | --- |
| `min_volume_usd` / `max_volume_usd` | volume desde a criação, em US$ |
| `min_market_cap_usd` / `max_market_cap_usd` | market cap, em US$ |
| `min_age_minutes` / `max_age_minutes` | idade do token |
| `min_holders` | carteiras com saldo (só compras e vendas na curva) |
| `min_fees_sol` | taxas pagas ao protocolo e ao criador |
| `min_progress_pct` / `max_progress_pct` | quanto da curva já foi vendido (100% = migra) |
| `max_top10_pct` | % do supply nos 10 maiores holders |
| `max_dev_pct` | % do supply com o criador |
| `window_seconds` | janela dos três filtros abaixo (padrão 120 s) |
| `min_price_change_pct` / `max_price_change_pct` | variação do preço na janela (o máximo evita comprar o topo da arrancada) |
| `min_drawdown_from_peak_pct` / `max_drawdown_from_peak_pct` | queda desde o maior preço do token (mínimo = esperar correção; máximo = não pegar token que já desabou) |
| `min_net_buys` | compras menos vendas na janela |
| `min_trades_in_window` | número de trades na janela |
| `min_window_volume_pct_of_mcap` | volume da janela em % do market cap |
| `min_market_cap_sol` | market cap, em SOL |
| `min_pool_sol` | SOL no pool do PumpSwap (só aba migrated) |
| `min_minutes_since_migration` / `max_minutes_since_migration` | minutos desde a migração (só aba migrated) |
| `min_drawdown_from_high_pct` + `high_window_minutes` | queda desde a máxima das últimas N barras de 1 minuto do pool (padrão 30) |
| `min_rebound_pct` + `rebound_window_minutes` | alta sobre a mínima das últimas N barras de 1 minuto do pool (padrão 5) |
| `min_smart_wallets` | carteiras vencedoras que compraram o token na janela de `tracking.smart_money` (60 s) |

### Aba e latência (ADR 0026)

- `tab: soon` (padrão) compra na curva. `tab: migrated` compra no pool do PumpSwap, só em tokens vistos desde a criação, até `tracking.migrated_watch_minutes` depois da migração.
- `delay_ms` na estratégia substitui o `execution.delay_ms` só para ela.

### Limites do dia, termômetro e metadata (ADR 0027)

- `daily_stop_loss_pct` / `daily_take_profit_pct` na estratégia: em % do patrimônio do início do dia (meia-noite de Brasília). Atingido um deles, a estratégia aparece com `(stop do dia)` ou `(alvo do dia)` e só volta a entrar no dia seguinte. Reiniciar o bot começa a contar de novo.
- A linha `mercado:` do resumo é o termômetro: criações e migrações por minuto, SOL por minuto na curva, % dos tokens novos que chegam a $9k e os últimos trades da referência. Os mesmos números vão para cada entrada (`mercado_*` no `entry_metrics`).
- A seção `metadata:` liga a busca dos links sociais (`tem_twitter`, `tem_telegram`, `tem_site`, `twitter_reutilizado`, `metadata_host`). Para desligar, apague a seção.

### Cópias e stop da carteira por estratégia (ADR 0028)

- `max_entries_per_name` na estratégia: no máximo N entradas em tokens com o mesmo símbolo (sem diferenciar maiúsculas e espaços) no mesmo dia de Brasília. `name_reentry_after` diz o que a entrada anterior do nome precisa ter dado para liberar a próxima: `win`, `loss` ou `any`. Enquanto a anterior está aberta, a cópia não entra.
- `stop_below_sol` na estratégia substitui o `wallet.stop_below_sol` só para ela. `"0"` desliga o stop da carteira (usado nos controles).

### Narrativa e DexScreener (ADR 0029)

- Toda entrada grava a onda de narrativa: `narrativa_mesmo_nome`, `narrativa_parecidos` e `narrativa_primeiro`, olhando os tokens criados nos `tracking.narrative_window_minutes` antes.
- Com a seção `metadata:`, grava também `twitter_tipo` (`tweet`, `comunidade`, `perfil`, `outro` ou `nenhum`).
- A seção `dexscreener:` liga a consulta de perfil pago e boosts: `dex`, `dex_perfil_pago`, `dex_pedidos` e `dex_boosts`. Para desligar, apague a seção.
- Tudo isso é só registro: nenhum desses campos é filtro de entrada.

### Carteiras vencedoras e pools fundos (ADR 0030)

- `tracking.smart_money` define a carteira vencedora: nas últimas 24 h, ≥ 5 tokens fechados, acerto ≥ 60%, resultado > 0 e retenção mediana ≥ 20 s. Toda entrada grava `vencedoras_compraram`, `vencedoras_seguram`, `carteiras_no_livro` e `livro_minutos`.
- O livro fica só na memória: ao religar, começa vazio. Nas primeiras horas quase não há vencedoras, e a `soon_vencedoras` quase não entra.
- `tracking.deep_pool_min_sol`: o pool que chega a esse SOL na janela da aba migrated segue acompanhado até `deep_pool_watch_hours` depois da migração, no máximo `deep_pool_max` ao mesmo tempo. A linha `livro:` do resumo mostra quantos estão sendo acompanhados.
- Se a RPC pública recusar assinaturas, aparece `lab_feed_subscribe_failed` no log. Nesse caso, baixe o `deep_pool_max`.

### Próxima rodada

Prepare a próxima rodada num arquivo à parte (`config/lab.rodadaN.yaml`), nunca no `lab.yaml` com o bot rodando. Para trocar de rodada: pare o bot, arquive o banco (ver "Começar do zero") e rode `git mv -f config/lab.rodadaN.yaml config/lab.yaml`. Use `git mv`, não `cp`, para não sobrar um arquivo duplicado. Sem Git, renomeie o arquivo por cima do `lab.yaml`.

O `lab.yaml` atual é o da rodada 7, a última antes do encerramento (ADR 0032).

### Resultado por faixa do mercado

`uv run python -m botsolana.lab regime [estratégia]` divide o resultado por token pelos tercis de cada campo `mercado_*` e pelos links sociais, com IC 95% por bootstrap. É exploratório: uma regra tirada daí só vale depois de se repetir na rodada seguinte.

### Saídas, na ordem em que são checadas

1. `stale_exit_minutes`: sem nenhum trade no token por esse tempo.
2. `stop_loss_pct`: queda desde a entrada. Depois da parcial, com `breakeven_after_partial: true`, o stop sobe para o preço de entrada.
3. `take_profit_multiple` + `take_profit_sell_fraction`: no alvo, vende essa fração (1 = tudo). Com `take_profit_net_pct`, o alvo também é atingido quando vender tudo agora renderia esse % depois de taxas e custos. O que vier primeiro.
4. `max_holding_minutes`: tempo máximo na posição.

As mudanças em `feed`, `wallet.initial_sol` e `tracking` só valem depois de reiniciar.

## Problemas comuns

| Sintoma | O que fazer |
| --- | --- |
| `feed DESCONECTADO` no resumo | A RPC pública caiu ou limitou. O laboratório reconecta sozinho, com espera crescente. Se durar mais de alguns minutos, veja `lab_feed_disconnected` em `data/lab.log`. |
| `SOL sem cotação` | A Binance e a CoinGecko falharam. Os filtros em US$ bloqueiam as entradas até a cotação voltar. |
| Atraso acima de 5 s | O computador ou a rede estão lentos. As entradas continuam, mas o resultado fica pior que o real. |
| Começar do zero | Pare o bot e renomeie `data/lab.sqlite` (ex.: `lab.sqlite_v4_rodada5`), junto com os arquivos `-wal`/`-shm`. A pasta `data/` não é versionada: faça cópia dela se quiser guardar as rodadas. |

## Limitações

Ver o ADR 0025. Em resumo:

- holders não contam transferências diretas;
- fees não incluem prioridade nem Jito;
- não há MEV além da penalidade fixa de 1%;
- só pump.fun, por enquanto.

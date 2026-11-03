# ADR 0027 — Limites do dia, termômetro de mercado e metadata no laboratório

- **Status:** aceito
- **Data:** 2026-10-30
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0025 e ADR 0026 (laboratório)

## Contexto

Durante a rodada 5, o autor levantou três pontos:

1. O mercado muda ao longo do dia. A referência ficou positiva às 11h da rodada 4 (+3,4%) e negativa em todas as outras horas. Ele sugere estratégias para mercados diferentes.
2. Para quem está começando, ele quer limites diários: stop de no máximo 10% e alvo de 5%, buscando consistência.
3. O valor de uma memecoin depende da narrativa (tweet, histórico).

Hoje o laboratório não tem limite diário nem registra nada do mercado como um todo ou das redes do token. O limite diário da operação real já existe (`max_daily_loss_brl`, R$ 20 de R$ 200, em `core/limits.py`). O alvo diário, não.

## Opções consideradas

- **Limites diários:**
  - um só, global na carteira;
  - **por estratégia (escolhida)**, o que permite rodar a mesma estratégia com e sem limite nos mesmos tokens.
- **Regime de mercado:**
  - classificar o horário depois, o que dá viés de olhar para trás;
  - **medir um termômetro em tempo real e gravá-lo em cada entrada (escolhida)**, para testar depois se ele prevê o resultado.
- **Narrativa:**
  - a API do X é paga e fica fora;
  - **o metadata do token (escolhida)** é gratuito, mas a URI vem da blockchain e não é confiável.

## Decisões

### Limites do dia
- `daily_stop_loss_pct` e `daily_take_profit_pct` são opcionais por estratégia, em % do patrimônio marcado a mercado no início do dia (meia-noite de Brasília).
- Atingido um deles, a estratégia não abre posição até o dia seguinte. As abertas saem pelas regras normais.
- O dia não é gravado no SQLite: depois de reiniciar, conta a partir do reinício.
- Valores do autor: stop de 10% e alvo de 5%.

### Termômetro de mercado
- Gravado no `entry_metrics` com as chaves `mercado_*`. Não muda o schema.
- Mede, em janela de `tracking.market_window_minutes` (10 min):
  - criações por minuto;
  - migrações por minuto;
  - SOL por minuto negociado na curva;
  - % dos tokens criados há 5 a 30 min que chegaram a `market_reached_usd` ($9k);
  - média e acerto dos últimos 20 trades da `market_reference_strategy`.
- Também aparece no resumo do terminal.

### Metadata
- Seção `metadata` opcional no `lab.yaml`. Ausente, nada é buscado.
- Só o CID do IPFS é extraído da URI. A busca vai sempre para os gateways fixos da configuração (https, sem redirecionamento, até `max_bytes`, JSON validado com Pydantic, rate limit).
- Em 30/10, `ipfs.io` e `dweb.link` recusaram com 429. `pump.mypinata.cloud` e `ipfs.filebase.io` responderam em ~0,5 s.
- URIs sem CID (~25% em 30/10, de ferramentas de lançamento como `metadata.j7tracker.io`) não são buscadas. Só o host é gravado.
- Grava:
  - `metadata` (`ok`, `fora_ipfs` ou `falhou`);
  - `metadata_host`;
  - `tem_twitter`, `tem_telegram` e `tem_site`;
  - `twitter_reutilizado`: outros tokens da sessão com o mesmo twitter.
- A compra não espera pela busca. O resultado é mesclado no `entry_metrics` quando chega.
- Só registra. Usar como filtro depende da análise.

### H1
- Novo filtro `min_minutes_since_migration`. Na rodada 6, a `migrated_h1` usa 1 min, o mais perto do primeiro snapshot da H1 original.

## Consequências

- **Limites do dia:**
  - não criam vantagem: com expectativa negativa por trade, só mudam a forma da perda;
  - a simulação nos dados das rodadas 2 a 5 (cada rodada contada como um dia) cortou a referência de −50% para −10% na rodada 4 e de −46% para −13% na rodada 5;
  - o alvo de 5% só fez diferença na rodada 4 (+5,4%).
- **Termômetro:** é só registro. Uma estratégia condicionada a ele exige análise com dados novos, como manda o protocolo do estudo.
- **Metadata:** é o primeiro acesso a um serviço externo do laboratório fora a cotação do SOL. Se os gateways caírem, as entradas continuam e ficam com `metadata: falhou`.

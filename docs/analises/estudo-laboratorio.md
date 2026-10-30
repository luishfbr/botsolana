# Estudo da estratégia — diário do laboratório

> **Documento vivo e fonte de verdade do estudo.** Consulte antes de propor ou mudar qualquer estratégia, filtro ou saída. Atualize ao fim de cada rodada (modelo na seção 8). Regras de uso: CLAUDE.md §8.

Última atualização: 30/10/2026, com a rodada 4 em andamento.

---

## 1. Objetivo

Descobrir se existe uma regra de entrada e saída com **expectativa positiva depois de custos** em memecoins do pump.fun, antes de qualquer operação com dinheiro real (Fase 3).

"Positiva" quer dizer média por trade > 0, confirmada com **dados novos**: dados que não foram usados para criar ou ajustar a regra.

## 2. Antes do laboratório (21 a 29/10)

| Data | Estudo | Resultado | Fonte |
| --- | --- | --- | --- |
| 21/10 | Backtest: comprar na aprovação do screener (tokens migrados) | −62% por trade; 40 de 45 trades saíram no stop | [backtest preliminar](2026-10-21-backtest-preliminar.md) |
| 21/10 | Laboratório de sinais: cerca de 70 combinações de entrada e saída | Nada positivo nas duas metades. Saída curta ajuda. Pré-registrou a H1. | [laboratório de sinais](2026-10-21-laboratorio-sinais.md) |
| 25/10 | Teste da H1 nos tokens de 22 a 25/10 | **Sem registro de execução.** Ainda pendente. | — |
| 22/10 | Serviço `paper` (ADR 0021 a 0024) | Parado: depende da janela da Helius, e a próxima só abre em 21/11 | ADR 0024 |

Lição que vale até hoje: **"passou no filtro anti-golpe" não é sinal de compra.** A queda costuma vir de uma vez, num bloco só.

## 3. O laboratório (desde 30/10)

Decisões no [ADR 0025](../adr/0025-laboratorio-de-paper-trading-rapido.md). Operação no [runbook](../runbooks/lab.md).

- **Dados:** trades do pump.fun lidos em tempo real da RPC pública da Solana, com atraso mediano de ~1 s. Grátis e sem chave.
- **Mercado:** aba *soon* do padre.gg. É o filtro que o autor usa manualmente: volume ≥ $5k, mcap ≥ $9k, idade ≤ 18 min, holders ≥ 5, fees ≥ 0,05 SOL.
- **Carteiras:** 5 SOL fictícios por estratégia, 0,25 SOL por trade, até 5 posições, uma entrada por token.
- **Execução simulada:**
  - 1 s de atraso, com o preço do evento seguinte;
  - fórmula exata da curva;
  - taxa de 1,25% da curva;
  - 1% de penalidade de slippage por lado e taxas fixas.

  A ida e volta custa cerca de 3,5%.
- **Ferramentas:**
  - `report`: resultado por estratégia;
  - `whatif`: refaz outras saídas sobre o caminho de preço gravado nos 10 min depois de cada entrada. Calibrado na rodada 3: estimou −22,6% contra −22,6% real;
  - `entry_metrics`: as métricas de cada entrada, em JSON no SQLite.

### Limitações conhecidas (afetam todas as rodadas)

- **Holders:** contam só compras e vendas na curva; transferências diretas não aparecem.
- **Fees:** são as do protocolo e do criador, sem prioridade nem Jito. Ficam abaixo do número do padre.
- **Execução:** sem MEV além da penalidade. O resultado é muito sensível ao momento da entrada: no BEAR, 5 s de diferença viraram 50 pontos.
- **Feed:** a RPC pública cai às vezes (erro 1002 ou HTTP 413). Até agora as quedas foram curtas e não pegaram posições abertas.

## 4. Protocolo de análise (obrigatório)

1. **Contar tokens, não trades.** Várias estratégias entram no mesmo token. "57 entradas" na rodada 1 eram 12 tokens. Divisões por filtro (progresso, idade, top 10) são feitas **por token**.
2. **Amostra mínima:** ≥ 50 tokens diferentes por estratégia para tirar conclusão; com menos, é só um indício.
3. **Intervalo de confiança:** reportar o IC 95% por bootstrap e a chance de a média ser > 0. Média positiva com o IC passando por zero não é resultado.
4. **Dados novos para validar.** Um padrão achado numa rodada só vira regra depois de se repetir numa rodada seguinte. Nunca ajustar uma estratégia nos mesmos trades em que ela foi avaliada.
5. **Referência intacta.** Cada rodada tem uma estratégia de referência sem mudanças, e as variações rodam ao lado dela. Uma variação só é promovida se ficar à frente da referência com dados novos.
6. **Comparação pareada:** quando duas estratégias operam o mesmo token, comparar no mesmo token. É a comparação mais justa.
7. **Separar o banco por rodada:** `mv data/lab.sqlite data/lab-rodadaN.sqlite` antes de mudar estratégias.
8. **Registrar aqui** (seção 8), inclusive o que deu errado e as correções de rumo.

## 5. Rodadas

Horários de Brasília. Todas usam a saída rápida, exceto quando a rodada indica outra.

### Pré-rodada: primeiro teste e bug da simulação (30/10, 09:17–09:34)

- 3 estratégias (`padre_soon`, `padre_soon_strict`, `padre_soon_fast_exit`). O `fast_exit` parecia o melhor.
- **Bug encontrado:** a compra simulada não entrava nas reservas reais da curva. Uma venda depois de um despejo até o piso recebia cerca de 0 em vez de cerca de −3%. Corrigido no commit `a0e8a6c`. **Os dados desta pré-rodada não valem** e foram apagados.

### Rodada 1 — o filtro do padre e saídas diferentes (30/10, 09:47–10:01)

- **Estratégias:**
  - `padre_soon` e `padre_soon_strict`: −25%, metade em 1,5x, stop na entrada, 15 min;
  - `padre_soon_fast_exit`: −15%, tudo em 1,3x, 5 min;
  - `fast_exit_1_2x`;
  - `fast_exit_idade_1min`.
- **Amostra:** 57 entradas em **12 tokens**. O banco não foi guardado.
- **Resultado:** todas negativas, de −9% a −18% por trade.
- **Achados:**
  - entramos 5–50 s depois da criação, logo após uma alta de 150–360% em 2 min. Ou seja, compramos o topo da arrancada;
  - tudo se decide em 2–60 s;
  - o stop de −15% saiu a −22% em média (pior caso −60%). Para compensar, seria preciso acertar mais de 55%;
  - segurar depois da parcial perde: o despejo leva tudo até o piso da curva num bloco só.
- **Decisão:** variar a **entrada** e manter a saída rápida em todas. Foram criados os filtros `max_price_change_pct` e `drawdown_from_peak`.

### Rodada 2 — variações de entrada (30/10, 10:09–10:44) · `data/lab.sqlite_v1_madurovenceu`

| Estratégia | Entrada | Trades | Acerto | Média | P&L SOL |
| --- | --- | --- | --- | --- | --- |
| padre_soon_fast_exit | referência | 35 | 13/35 | −2,4% | −0,214 |
| **soon_maduro** | idade 3–18 min | 17 | 10/17 | **+9,4%** | +0,408 |
| soon_sem_topo | alta ≤ 100% em 2 min | 21 | 10/21 | −0,3% | −0,014 |
| soon_pullback | 25–50% abaixo do pico | 23 | 7/23 | −9,9% | −0,582 |
| soon_perto_migracao | curva entre 80% e 95% | 18 | 8/18 | −10,3% | −0,470 |

Esses são os números do arquivo final. A análise foi feita no meio da rodada, com 15 trades do `maduro`: +8,4%, IC 95% de −3,8% a +20,6%, 91% de chance de a média ser > 0.

- 35 tokens no total.
- **Comparação pareada:** nos mesmos tokens, a referência (entrada cedo) fez −1,7% e o `maduro` (entrada depois de 3 min) fez +13,3%. Houve alternância: onde a entrada cedo perdeu, a tardia ganhou, e vice-versa.
- **Padrões vistos, sem confirmação:** a curva acima de 80% perdeu em 4 de 5 trades do `maduro`; top 10 acima de 30% foi pior; token parado (Qwen, 8 holders) teve a pior perda.
- **Decisão:** manter o `soon_maduro` intacto como referência; testar `v2` (top 10 ≤ 35% e ≥ 20 trades em 2 min) e `alvo_1_5`; desligar `pullback` e `perto_migracao`. Também foi criado o caminho de preço com o comando `whatif`.

### Rodada 3 — refinando o soon_maduro (30/10, 10:50–11:36) · `data/lab.sqlite_v2_piorrodada`

| Estratégia | Trades | Acerto | Média | P&L SOL |
| --- | --- | --- | --- | --- |
| padre_soon_fast_exit | 41 | 15/41 | −10,6% | −1,103 |
| soon_sem_topo | 21 | 8/21 | −16,3% | −0,873 |
| soon_maduro_v2 | 13 | 2/13 | −23,2% | −0,769 |
| soon_maduro_alvo_1_5 | 15 | 2/15 | −25,2% | −0,962 |
| soon_maduro | 15 | 2/15 | −27,6% | −1,054 |

Arquivo final. Ficaram 13 posições abertas quando o bot parou, e elas não entram na tabela.

- 44 tokens no total. O feed caiu 8 vezes, somando 78 s, sem pegar posições abertas: as quedas não explicam o resultado.
- **Os +9% do `maduro` na rodada 2 não se repetiram.** Juntando as duas rodadas, ele fica perto de −8% por trade.
- **Caminho do preço:** o pico depois da entrada ficou entre 1,0x e 1,15x, e o fundo nos 10 min seguintes entre 0,08x e 0,3x. Quase todos os tokens morreram logo depois da entrada.
- **Confirmado com dados novos: curva ≥ 80% é armadilha.** Rodada 2: −15,1% por token (8/18 com ganho). Rodada 3: −43,4% por token (1/9 com ganho). As três perdas catastróficas (−86% a −91%) entraram com a curva entre 86% e 96%.
- **Mesmo abaixo de 80%, nenhuma estratégia foi positiva:** de −3,5% a −10,5%.
- **`whatif`:** nenhuma das 75 combinações de saída deixa o `maduro` positivo (a melhor ficou em −11,8%). O problema é a entrada e o momento do mercado, não a saída.
- **Decisão:** `max_progress_pct: 80` em todas; manter a referência, o `maduro` e o `maduro_alvo_1_5`; rodar por várias horas.

### Rodada 4 — curva abaixo de 80%, rodada longa (30/10, desde 11:39) · `data/lab.sqlite`

- **Estratégias:** `padre_soon_fast_exit`, `soon_maduro` e `soon_maduro_alvo_1_5`, todas com `max_progress_pct: 80`. Commit `95b3029`.
- **Perguntas desta rodada:**
  1. Com várias horas de dados, alguma estratégia tem média > 0 com o IC acima de zero?
  2. O resultado muda conforme o horário?
  3. O alvo de 1,5x supera o de 1,3x nos mesmos tokens?
- **Resultado:** encerrada às 14:20 (2 h 41 min). 205 trades fechados, e 2 posições ficaram abertas fora da conta.

#### Análise final (30/10, 14:22)

| Estratégia | Tokens | Acerto | Média por token | IC 95% | P&L SOL | Banca |
| --- | --- | --- | --- | --- | --- | --- |
| padre_soon_fast_exit | 95 | 34% | −10,4% | [−17,6; −3,4] | −2,520 | −50,4% |
| soon_maduro | 55 | 27% | −12,3% | [−20,1; −4,0] | −1,723 | −34,5% |
| soon_maduro_alvo_1_5 | 55 | 20% | −13,4% | [−22,2; −4,1] | −1,878 | −37,6% |

- **Pela primeira vez, as três estratégias passaram de 50 tokens, e todas tiveram o IC inteiro abaixo de zero.**
- **A referência bateu o stop da carteira** (patrimônio ≤ 2,5 SOL) às 13:13 e parou de operar. Por isso não tem trades às 14h, e o pareado ficou com só 30 tokens.
- **Saídas:**

  | Estratégia | Alvo | Stop |
  | --- | --- | --- |
  | referência | +24,3% (29) | −28,4% (59) |
  | `maduro` | +33,7% (13) | −28,8% (38) |
  | `alvo_1_5` | +58,1% (8) | −28,6% (42) |

  Ao todo, os 139 stops tiveram média de −28,6%, contra os −15% configurados. Mesmo o alvo de 1,5x não compensa, porque é atingido raramente.
- **`whatif` (195 caminhos):**
  - a calibração bateu (−10,7% estimado contra −11,1% real);
  - a melhor saída ficou em −6,3% (alvo de 1,2x).

  Mudar a saída de novo não resolve.
- **Por hora:**
  - referência: 11h deu +3,4%, 12h deu −15,0% e 13h deu −14,1%;
  - `maduro`: 11h deu −9,0%, 12h −4,2%, 13h −11,7% e 14h −27,3%.

  Nenhuma hora é positiva com amostra razoável.
- **Pareado (30 tokens em comum):** o `maduro` ficou 1,7 ponto melhor que a referência, IC [−10,4; +14,2]. Sem efeito.
- **Cortes candidatos da parcial, conferidos contra as rodadas 2 e 3:**

  | Corte | Rodada 4 | Rodada 3 | Rodada 2 | Conclusão |
  | --- | --- | --- | --- | --- |
  | Queda ≥ 10% desde o pico (referência) | +4,1% (22) contra −14,8% | +14,5% (3) contra −12,5% | **−14,3%** (6) contra +0,1% | inconsistente |
  | Mcap ≥ $15k (referência) | +35,2% (6) contra −13,5% | **−38,4%** (8) contra −3,8% | +27,8% (3) contra −5,2% | inconsistente |
  | Top 10 ≥ 30% | ≈ igual na referência; pior no `maduro` (−18,9% contra −8,5%) | — | pior | sem efeito estável |
  | Idade ≥ 60 s (referência) | −8,6% contra −11,2% | pior | pior | sem efeito |

- **Feed:** 97 desconexões durante a rodada, a maioria entre 12h e 13h. Os reconectes foram rápidos e não explicam o resultado.
- **Decisão do autor (30/10, 14:30), fazer as três:**
  1. parar de variar a entrada da aba *soon* e manter só a referência, como controle;
  2. testar a A7 com a referência em 300 ms e em 0 ms;
  3. rodar a H1 na aba *migrated* (ADR 0026).

  O banco foi arquivado como `data/lab.sqlite_v3_rodada4`.
- **Prévia da A7 com o `whatif`:** reduzir só a latência da venda quase não muda o resultado. Nos 195 caminhos, com stop −15% e alvo 1,3x:
  - 1000 ms: −10,5%;
  - 300 ms: −10,3%;
  - 0 ms: −9,2%.

  O stop sai pior que o configurado porque o despejo vem num trade só, não por causa da latência. Falta medir a latência na **entrada**, e isso só dá para fazer ao vivo.

### Rodada 5 — latência (A7) e H1 na aba migrated (30/10, a iniciar) · `data/lab.sqlite`

- **Estratégias:**
  - `padre_soon_fast_exit`: a referência, sem mudança;
  - `padre_soon_300ms` e `padre_soon_0ms`: a referência com outra latência;
  - `migrated_h1`: a H1 adaptada ao laboratório.

  Commit desta preparação, com o ADR 0026.
- **Perguntas desta rodada:**
  1. **A7:** com 300 ms ou 0 ms, a referência fica positiva nos mesmos tokens? Análise pareada contra a de 1000 ms.
  2. **A5/H1:** com ≥ 30 tokens, a média por token passa de +5%, com o IC acima de zero?
- **Resultado:** *em andamento.*

#### Nota parcial (30/10, 15:50) — pontos do autor e dados por hora

O autor observou que "antes das 11h foi lindo, agora é só loss". Disse também que a `migrated_h1` parecia boa em mercado ruim. Propôs limites diários (stop de 10%, alvo de 5%) e lembrou que memecoin depende de narrativa.

- **Referência por hora, em todas as rodadas:**

  | Hora | Rodada | Resultado |
  | --- | --- | --- |
  | 10h | r2 | −2,4% |
  | 10h | r3 | −13,8% |
  | 11h | r3 | −9,9% |
  | 11h | r4 | **+3,4%** (+0,20 SOL, o lucro da manhã) |
  | 12h | r4 | −15,0% |
  | 13h | r4 | −14,1% |
  | 14h | r5 | −7,1% |
  | 15h | r5 | −23,8% |

  Só uma hora foi positiva. Não dá para separar "manhã boa" de acaso, e o horário só se conhece depois. Por isso o termômetro de mercado passou a ser gravado em cada entrada.
- **`migrated_h1`:** 2 trades às 15:50 (KITTY +7,7%, HYPE perdeu), −2,0% no total. Muito cedo para dizer que funciona em mercado ruim.
  - A KITTY entrou 3 s depois da migração, com a janela de 5 min quase vazia. Na rodada 6, a H1 passa a esperar 1 min.
- **Simulação dos limites diários (cada rodada contada como um dia, pelo resultado realizado):**

  | Estratégia | Sem limite | 10/5 | 10/10 ou 10/20 |
  | --- | --- | --- | --- |
  | referência r3 | −22,1% | −12,5% | −12,5% |
  | referência r4 | −50,4% | **+5,4%** | −10,4% |
  | referência r5 (até 15:50) | −45,5% | −13,3% | −13,3% |
  | `maduro` r2 | +8,2% | +6,4% | +8,2% |

  - O stop do dia corta o estrago dos dias ruins.
  - O alvo de 5% só ajudou quando o dia começou bem (r4).
  - A média por trade não muda. Os limites não criam vantagem, só mudam a forma da perda.
- **Decisão do autor:** testar 10/5 lado a lado com a versão sem limite e gravar o termômetro e os links sociais (ADR 0027). Tudo entra na rodada 6, em `config/lab.rodada6.yaml`, sem mexer na rodada 5.

#### Análise parcial 1 (30/10, 12:41 — 1 h de dados, 94 trades fechados)

| Estratégia | Tokens | Acerto | Média por token | IC 95% | P&L SOL |
| --- | --- | --- | --- | --- | --- |
| padre_soon_fast_exit | 64 | 22/64 | −10,1% | [−18,3; −1,7] | −1,643 |
| soon_maduro | 15 | 4/15 | −14,4% | [−29,0; −0,7] | −0,550 |
| soon_maduro_alvo_1_5 | 15 | 3/15 | −11,8% | [−30,4; +8,0] | −0,451 |

Só a referência passou de 50 tokens. Os `maduro` têm 15 tokens, e isso ainda não permite conclusão. Nenhum token repetiu dentro da mesma estratégia. Os símbolos repetidos (`odds` ×4, `UBER` ×3, `Chutou` ×3) são cópias com mints diferentes.

- **A referência perdeu com o IC inteiro abaixo de zero.** O teto de 80% não bastou: abaixo de 80%, ela fez −4,3% na rodada 2, −6,1% na rodada 3 e −10,1% agora.
- **Assimetria da saída é o problema estrutural:**
  - os alvos renderam +17,7% em média;
  - os stops renderam −26,3% em média (59 stops no total, média −26,7%, pior −81%).

  Para empatar, seria preciso acertar ~60%. A referência acerta 34%.
- **Alvo com prejuízo:** em 3 dos 21 alvos, o preço cruzou 1,3x e despejou antes de a venda sair, 1 s depois:
  - CMI: −70%. Foi de 1,43x a 0,29x em 600 ms.
  - Chutou: −70%.
  - YOBS: −20%.

  Todos tinham menos de 20 s de vida. É o mesmo gap do C4, agora do lado do ganho.
- **Duração mediana:** 9 s na referência, 42 s no `maduro` e 78 s no `alvo_1_5`.
- **Por hora (A3):** a referência fez +3,4% às 11h (23 tokens) e −17,7% às 12h (41 tokens). Mudou de novo dentro da mesma sessão.
- **Pareado `maduro` × referência (A1):** nos 15 tokens em comum, o `maduro` ficou 6,8 pontos pior, IC [−17,0; +1,1]. Isso vai contra o A1.
- **Alvo 1,5x × 1,3x (A2):** os dois entraram nos mesmos 15 tokens:
  - 1,5x: −11,8%;
  - 1,3x: −14,4%.

  A diferença está dentro do ruído. No `whatif` com os 83 caminhos, as melhores linhas são de alvo 1,2x, e todas são negativas (a melhor deu −7,2%). A calibração bateu: −9,7% estimado contra −10,1% real.
- **Top 10 (A4):** o efeito saiu invertido.
  - Top 10 ≥ 30%: −6,9% (33 tokens).
  - Top 10 < 30%: −13,4% (31 tokens).
- **Indícios novos na referência:**
  - **Idade:** abaixo de 60 s deu −13,9% (49 tokens), e 60 s ou mais deu +2,5% (15 tokens). Nas rodadas 2 e 3 esse corte não separou: −3,1% contra −7,9%, e −4,9% contra −12,1%. Não é robusto.
  - **Queda desde o pico:** 10% ou mais deu +4,5% (17 tokens), menos de 10% deu −15,4%.
  - **Mcap:** acima de $15k deu +42,6%, mas são só 4 tokens.
  - **Curva:** abaixo de 50% deu +44,7%, mas são só 3 tokens.

  Todos esses números vêm da mesma amostra. São só candidatos para testar com dados novos.
- **Decisão:** manter a rodada rodando hoje sem mudanças. O autor deixou o bot rodando.

## 6. Conhecimento consolidado

### Confirmado (repetiu com dados novos)

| # | Achado | Evidência | Aplicado em |
| --- | --- | --- | --- |
| C1 | Comprar na aprovação do screener (migrados) perde muito | backtest de 21/10, −62% | serviço `paper` desligado na prática |
| C2 | Segurar posição depois da parcial perde: o despejo vai ao piso num bloco só | rodadas 1 e 2 | saída rápida, vendendo tudo no alvo |
| C3 | Curva ≥ 80% na entrada é armadilha | rodada 2 (−15%/token) e rodada 3 (−43%/token) | `max_progress_pct: 80` desde a rodada 4 |
| C4 | O stop realizado sai bem pior que o configurado (gap) | todas as rodadas: −15% virou −22% em média. Na rodada 4: −28,6% em 139 stops, e 3 dos 50 alvos saíram com prejuízo | considerar nas contas de expectativa: com stop real de ~−28% e alvo de ~+25%, é preciso acertar ~53%; acertamos 20–34% |
| C5 | Entrar na aba *soon* do pump.fun com o filtro do padre perde, mesmo com a curva < 80% | referência abaixo de 80%: −4% (r2), −6% (r3), −10,4% na r4 com IC [−17,6; −3,4] e 95 tokens | não insistir em variações de entrada nessa aba sem uma mudança estrutural |

### Refutado ou sem efeito

| Hipótese | Resultado |
| --- | --- |
| `soon_maduro` (idade ≥ 3 min) é lucrativo | +9,4% na rodada 2, −27,6% na rodada 3 e −12,3% na rodada 4 (55 tokens, IC [−20,1; −4,0]) |
| A1: entrar depois da primeira chacoalhada (`maduro` × referência) | rodada 4: +1,7 ponto pareado, IC [−10; +14]; sem efeito |
| A2: alvo de 1,5x é melhor que 1,3x | rodada 4, mesmos 55 tokens: −13,4% contra −12,3%; o `whatif` prefere 1,2x |
| A4: top 10 > 30% piora | rodada 4: sem diferença na referência, pior no `maduro`; sem efeito estável |
| A6: queda ≥ 10% desde o pico / mcap ≥ $15k | bons na rodada 4, mas com sinal trocado em outra rodada cada um |
| Esperar uma correção desde o pico (`pullback`) | −9,9% na rodada 2 |
| Curva perto da migração (80–95%) | −10,3% na rodada 2, e confirmado ruim pelo C3 |
| Esperar 1 min de vida | o pior da rodada 1 (−17,8%) |
| Alvo menor (1,2x) | rodada 1: pior que o 1,3x |
| Mudar só a saída resolve | `whatif` da rodada 3: nenhuma saída fica positiva |

### Em aberto (indícios, sem confirmação)

| # | Hipótese | Indício | Como testar |
| --- | --- | --- | --- |
| A3 | O resultado depende do horário e do momento do mercado | rodadas 2 e 3 opostas em sequência; só 1 hora positiva em 8 (r4 11h, +3,4%) | rodada 6: dividir o resultado pelas faixas do termômetro (`mercado_*`) e validar com dados novos |
| A5 | H1 (migrados: alta ≥ 25% + volume) | não executada | rodada 5: `migrated_h1` (ADR 0026) |
| A8 | Limites do dia (stop 10%, alvo 5%) melhoram o resultado acumulado | simulação: cortam os dias ruins (−50% → −10%), mas a média por trade não muda | rodada 6: `padre_soon_limite_dia` e `migrated_h1_limite_dia` contra as versões sem limite, por vários dias |
| A9 | Links sociais (twitter, site, twitter não reutilizado) separam ganhadores | ideia do autor (narrativa); ~25% dos tokens usam metadata de ferramentas de lançamento | rodada 6: dividir o resultado por `tem_twitter`, `twitter_reutilizado` e `metadata_host` |
| A7 | A latência de 1 s mais o despejo em bloco criam a assimetria da saída (C4) | 3 alvos que viraram −20% a −70% em menos de 1 s; stop médio de −28,6% | `whatif`: latência só na venda não muda (−10,5% → −9,2% em 0 ms). Rodada 5: `padre_soon_300ms` e `padre_soon_0ms`, pareado com a referência |

## 7. Arquivos e comandos

| O quê | Onde |
| --- | --- |
| Estratégias ativas | `config/lab.yaml` (o comentário do topo diz a rodada) |
| Trades da rodada atual | `data/lab.sqlite` |
| Rodadas anteriores | `data/lab.sqlite_v1_madurovenceu` (rodada 2), `data/lab.sqlite_v2_piorrodada` (rodada 3) |
| Log detalhado | `data/lab.log` |
| Relatório | `uv run python -m botsolana.lab report` |
| Outras saídas | `uv run python -m botsolana.lab whatif [estratégia]` |
| Ler um banco de rodada antiga | `sqlite3 "file:data/<arquivo>?immutable=1"` |

## 8. Modelo para registrar uma rodada

Copie para a seção 5 ao fechar cada rodada:

```markdown
### Rodada N — <tema> (<data>, <início>–<fim>) · `data/<arquivo>`

- **Estratégias:** <nomes, o que muda em cada uma, commit do lab.yaml>
- **Perguntas:** <o que a rodada quer responder>
- **Amostra:** <trades>, <tokens diferentes>, <quedas do feed e duração>

| Estratégia | Trades | Acerto | Média | IC 95% | P&L SOL |
| --- | --- | --- | --- | --- | --- |

- **Achados:** <dividir por token; comparação pareada; whatif com a calibração>
- **O que mudou no conhecimento consolidado:** <C/A promovidos, refutados ou novos>
- **Decisão do autor:** <o que muda para a rodada N+1>
```

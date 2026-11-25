# Estudo da estratégia — diário do laboratório

> **Documento vivo e fonte de verdade do estudo.** Consulte antes de propor ou mudar qualquer estratégia, filtro ou saída. Atualize ao fim de cada rodada (modelo na seção 8). Regras de uso: CLAUDE.md §8.

Última atualização: 25/11/2026. **Estudo encerrado** junto com o projeto ([ADR 0032](../adr/0032-encerramento-do-projeto.md)); conclusão na seção 6. A rodada 7 rodou, mas não foi analisada.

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

### Rodada 5 — latência (A7) e H1 na aba migrated (30/10, 14:35–16:46) · `data/lab.sqlite_v4_rodada5`

- **Estratégias:**
  - `padre_soon_fast_exit`: a referência, sem mudança;
  - `padre_soon_300ms` e `padre_soon_0ms`: a referência com outra latência;
  - `migrated_h1`: a H1 adaptada ao laboratório.

  Commit desta preparação, com o ADR 0026.
- **Perguntas desta rodada:**
  1. **A7:** com 300 ms ou 0 ms, a referência fica positiva nos mesmos tokens? Análise pareada contra a de 1000 ms.
  2. **A5/H1:** com ≥ 30 tokens, a média por token passa de +5%, com o IC acima de zero?
- **Resultado:** encerrada às 16:46 (2 h 11 min). 207 trades fechados.

#### Análise final (31/10)

| Estratégia | Tokens | Acerto | Média por token | IC 95% | P(>0) | P&L SOL |
| --- | --- | --- | --- | --- | --- | --- |
| padre_soon_fast_exit (1000 ms) | 55 | 11/55 | −18,0% | [−27,7; −6,9] | 0% | −2,521 |
| padre_soon_300ms | 67 | 16/67 | −15,0% | [−22,3; −7,5] | 0% | −2,553 |
| padre_soon_0ms | 79 | 26/79 | −6,5% | [−13,6; +0,8] | 4% | −1,315 |
| migrated_h1 | 6 | 2/6 | −29,8% | [−59,4; −2,8] | 1% | −0,455 |

- **Stop da carteira:** a referência parou às 15:55 e a de 300 ms às 16:13. Por isso a de 0 ms tem mais tokens. Só ela operou às 16h, com +2,6% (21 tokens).
- **A7, pareado nos mesmos tokens:**
  - 300 ms × 1000 ms (55 tokens): +1,1 ponto, IC [−5,4; +7,4]. Sem efeito;
  - 0 ms × 1000 ms (55 tokens): +7,4 pontos, IC [−1,7; +16,3], com −10,6% contra −18,0%;
  - 0 ms × 300 ms (67 tokens): +7,6 pontos, IC [+2,3; +13,2].

  A latência pesa uns 7 pontos, mas só no limite teórico de 0 ms, que não existe na prática. **Mesmo assim, a de 0 ms não ficou positiva.** A A7 está encerrada: a latência não explica a perda da aba *soon*.
- **Saídas:** alvos de +30% a +41% em média, stops de −26% a −32%. É o C4 de novo.
- **H1 (6 tokens, abaixo dos 30 do critério):** 2 terminaram no stop na entrada (+7,7% e +12,6%), 2 por tempo (−23% e −34%) e 2 no stop (−47% e −94%). A OPTIMISM caiu de 1,10x para −94% sem passar pelo stop de −40%: é o gap do C4 também no pool.
- **Cópias (mesmo símbolo, mint diferente):** de 30% a 40% das entradas. Na referência, a cópia depois de uma perda deu −31,2% (14) e a cópia depois de um ganho deu +4,9% (5). Na rodada 4 foi −19,0% (19) contra +6,6% (9). Virou a A10.
- **Termômetro pelos nossos resultados:** testei nas rodadas 2 a 5 se a média dos últimos 5 ou 10 trades da referência prevê o próximo. Não prevê. Nas rodadas 2 e 3, o "quente" (média ≥ 0) foi **pior**: −14,3% contra +3,3%, e −36,5% contra −6,4%. Na rodada 4 foi um pouco melhor (−5,3% contra −12,9%). Na rodada 5 houve poucos casos.
- **Incidente (erro do Claude, 31/10 10:06):** `python -m botsolana.lab --help` ligou o bot por cerca de 1 min, porque o comando não tratava argumentos desconhecidos. Ele gravou 5 trades do `padre_soon_0ms` no banco da rodada 5 (31/10 13:06–13:07 UTC, 1 posição aberta). **Eles estão fora de todos os números acima** (corte em `opened_at < 2026-10-31`). Continuam no arquivo, então qualquer análise nova desse banco precisa aplicar o mesmo corte. O CLI foi corrigido (ADR 0028).
- **O que mudou no conhecimento consolidado:**
  - A7 foi refutada;
  - a A3 ganhou um resultado negativo, porque os nossos resultados recentes não servem de termômetro;
  - surgiu a A10 (cópias).
- **Decisão do autor (31/10):**
  - o motivo principal é o momento do mercado, e é preciso filtrar mercados ruins com estratégias por regime (quente → soon, frio → migrated). Isso depende de uma análise profunda;
  - no máximo 2 entradas por token, priorizando o ganho;
  - limites do dia de 10% e 5%;
  - escolheu cópia só depois de ganho, tirar as duas latências, desligar o stop da carteira nos controles e deixar o filtro de mercado para a rodada 7.

### Rodada 6 — medir o mercado, limites do dia e cópias (31/10–01/11) · `data/lab.sqlite_v5` e `data/lab.sqlite_v6`

- **Estratégias** (`config/lab.yaml`, ADR 0028):

  | Estratégia | O que é |
  | --- | --- |
  | `padre_soon_fast_exit` | controle da aba *soon*: sem limite do dia, sem stop da carteira, entra em todas as cópias |
  | `padre_soon_principal` | a mesma entrada e saída + limites do dia 10/5 + no máximo 2 por nome no dia, a 2ª só depois de ganho |
  | `migrated_h1` | controle da H1: sem stop da carteira; espera 1 min depois da migração |
  | `migrated_h1_principal` | H1 + limites do dia 10/5 + regra de cópias |

  Todas gravam o termômetro (`mercado_*`) e os links sociais em cada entrada (ADR 0027).
- **Duração:** pelo menos 2 dias, de manhã e à tarde.
- **Perguntas desta rodada:**
  1. **A3:** alguma faixa do termômetro separa os bons e os maus momentos na referência e na H1? Rodar `lab regime`, pré-registrar uma regra e validá-la na rodada 7.
  2. **A5/H1:** com ≥ 30 tokens, a média por token passa de +5%, com o IC acima de zero?
  3. **A8:** com vários dias, os limites 10/5 melhoram o acumulado da "principal" em relação ao controle?
  4. **A10:** com dados novos, a cópia depois de ganho continua melhor que a cópia depois de perda? Medir no controle, que entra em todas.
  5. **A9:** os links sociais (`tem_twitter`, `twitter_reutilizado`) separam os ganhadores?
- **Resultado:** encerrada em 01/11 às 20:49. Os dados estão em dois arquivos, um por dia:
  - `data/lab.sqlite_v5`: 31/10, entradas das 12:48 às 15:41;
  - `data/lab.sqlite_v6`: 01/11, entradas das 09:37 às 14:50 e uma às 20:49.

  As entradas da manhã de 31/10, antes do reinício das 12:46, não estão em nenhum dos dois. Os números delas estão na nota parcial abaixo. Depois das 20:50 de 01/11, o autor religou com a mesma configuração num banco novo (`data/lab.sqlite`, que vira `lab.sqlite_v7`).

#### Análise final (01/11, 381 tokens no controle soon)

| Estratégia | Dia | Tokens | Acerto | Média por token | IC 95% | P(>0) | Banca |
| --- | --- | --- | --- | --- | --- | --- | --- |
| padre_soon_fast_exit | 31/10 | 170 | 39% | −7,7% | [−13,2; −1,9] | 0% | −65,7% |
| padre_soon_fast_exit | 01/11 | 211 | 42% | **+0,1%** | [−4,6; +4,7] | 51% | +0,6% |
| padre_soon_principal | 31/10 | 7 | 14% | −15,8% | — | — | −5,5% |
| padre_soon_principal | 01/11 | 15 | 40% | +10,4% | [−9,0; +34,2] | 81% | **+7,8%** (alvo do dia) |
| migrated_h1 | 31/10 | 18 | 61% | −3,4% | [−29,2; +27,3] | 37% | −3,1% |
| migrated_h1 | 01/11 | 14 | 50% | −22,1% | [−43,4; −2,0] | 2% | −15,5% |
| migrated_h1_principal | 31/10 | 6 | 67% | +16,2% | — | — | +4,9% |
| migrated_h1_principal | 01/11 | 5 | 20% | −43,9% | — | — | −11,0% |

- **01/11 foi o melhor dia da referência até hoje, e mesmo assim deu zero a zero.** A diferença entre os dois dias (≈ 8 pontos) é do tamanho de tudo o que já se tentou com filtros.
- **Saídas:**
  - referência: alvos de +30% a +34%, stops de −23% a −32% (C4 de novo);
  - H1: stops de −58% a −66% com o stop configurado em −40%.
- **Por hora (referência):**

  | Dia | 9h | 10h | 11h | 12h | 13h | 14h | 15h |
  | --- | --- | --- | --- | --- | --- | --- | --- |
  | 31/10 | — | — | — | −11% (16) | −7% (59) | −6% (70) | −11% (25) |
  | 01/11 | **+14% (20)** | **+5% (42)** | −2% (50) | +2% (31) | −1% (32) | −10% (34) | — |

  É a primeira manhã positiva com amostra razoável: 62 tokens entre 9h e 10h. Nas rodadas 2 e 3, as 10h foram negativas. Continua sendo só indício (A3).
- **Divisão por métrica, com o corte do 31/10 conferido no 01/11.** Mais de 35 métricas foram divididas em tercis, com os cortes do dia 31/10 aplicados ao dia 01/11. **Nenhuma separou nos dois dias com folga.** A distribuição das métricas mudou de um dia para o outro: no dia 01/11, a maior parte dos tokens caiu no tercil de volume alto do dia 31/10. Exemplos de sinal trocado:
  - volume de 5 min / mcap: o alto foi melhor em 31/10 (+0,8% contra −18,6%) e pior em 01/11 (−5,0% contra +12,2%);
  - mcap e variação de 2 min: o alto foi o pior em 31/10 e o melhor em 01/11.
- **Dev ainda segura tokens (`dev_pct > 0`): o sinal troca de lado.**

  | Rodada | dev > 0 | dev = 0 |
  | --- | --- | --- |
  | r4 | −19,7% (41) | −3,4% (54) |
  | r5 | −24,8% (22) | −13,4% (33) |
  | 31/10 | −0,7% (57) | −11,3% (113) |
  | 01/11 | +7,1% (77) | −4,0% (134) |

  Nos dois dias, ter conferido com as rodadas antigas evitou um filtro que já tinha falhado.
- **Meta de 5% na aba soon (pergunta do autor), com 367 caminhos de preço:**
  - a ida e volta custa **3,26%**. Um alvo de 1,05x no preço rende só +1,54% líquido; para ter +5% líquido, o preço precisa chegar a ~1,085x;
  - a chance de tocar 1,05x antes de cair 10% é de 48% (31/10) e 52% (01/11), um cara ou coroa: o preço anda 5% num trade só;
  - no `whatif`, com alvos de 1,05x, 1,08x e 1,10x e stops de 5%, 10% e 15%, todas as combinações ficaram negativas: de −8,7% a −9,3% em 31/10 e de −2,0% a −3,3% em 01/11. Nem com 0 ms de latência ficou positivo.

  Alvo pequeno aumenta a quantidade de trades, não a qualidade. Virou o C6.
- **Registros da ADR 0029:**
  - **DexScreener:** 0 de 381 entradas da aba soon tinham perfil pago ou boost, porque o token é novo demais. O campo só serve na aba migrated;
  - **twitter reutilizado:** pior nos dois dias (−16,6% em 11 tokens e −38,9% em 2), mas poucos casos. Em 01/11, uma mesma conta lançou 16 tokens, com resultado de ±70% cada;
  - **onda de narrativa** (`narrativa_*`): nenhuma faixa separou nos dois dias.
- **Termômetro (`mercado_*`):** nenhuma faixa separou nos dois dias.
- **Buracos do feed:** não houve trades entre 15:41 de 31/10 e 09:37 de 01/11, nem entre 14:50 e 20:49 de 01/11, e o log está vazio nesses intervalos. O bot provavelmente ficou parado. O autor decidiu não mexer na operação (sem vigia e sem retomada do estado); os buracos ficam anotados.
- **A8 (limites do dia):** a "principal" perdeu 5,5% da banca em 31/10 e ganhou 7,8% em 01/11, contra −65,7% e +0,6% do controle. Em todos os dias medidos até aqui, o stop do dia cortou o estrago. Ainda falta separar a sorte, porque são poucos dias.
- **A10 (cópias)** e **A5 (H1, agora com 32 tokens):** a H1 ficou negativa nos dois dias; o IC do 01/11 está inteiro abaixo de zero.
- **O que mudou no conhecimento consolidado:**
  - C6 novo: alvo ≤ 1,10x na aba soon perde;
  - refutados: `dev_pct > 0` como filtro e DexScreener na aba soon;
  - A3 ganhou a primeira manhã positiva com amostra.
- **Decisão do autor (01/11):** ver a rodada 7.

#### Nota parcial (31/10, 12:40, cerca de 2 h de dados)

| Estratégia | Trades | Acerto | Média | Banca |
| --- | --- | --- | --- | --- |
| padre_soon_fast_exit (controle) | 119 | 45% | −6,1% (IC [−13,3; +1,0]) | −37,1% |
| padre_soon_principal | 42 | 40% | −5,6% | −11,9%, stop do dia às 11:23 |
| migrated_h1 (controle) | 16 | 50% | −21,2% | −17,3% |
| migrated_h1_principal | 12 | 58% | −17,6% | −10,7%, stop do dia às 12:20 |

- **O autor não gostou de as duas "principal" pararem no stop do dia.** Pelos números, o stop fez o seu papel: a referência perdeu 37% da banca sem ele e 12% com ele.
- **O melhor dia da referência até aqui** (45% de acerto) continua negativo por causa do C4:
  - alvos de +28% e stops de −36,6% em média, com o stop configurado em −15%;
  - na H1, stops de −55% com o stop configurado em −40%.
- **`report regime`, só como indício:**
  - nenhuma faixa do termômetro separa de forma consistente;
  - "resultado recente bom" voltou a vir antes de trades piores: −15,9% na faixa alta. É a 3ª rodada com esse sinal (r2, r3 e r6);
  - ter twitter não ajudou: −8,9% em 61 tokens;
  - twitter reutilizado foi melhor: +5,2% em 13 tokens;
  - 44% dos tokens têm metadata fora do IPFS, sem links.
- **Decisão do autor (31/10):**
  - deixar a rodada 6 rodando até 01/11 à tarde, sem mudanças, com o stop do dia em 10%;
  - para cruzar com a narrativa, implementar e **só gravar**, para a rodada 7:
    - A: o tipo do link do twitter (tweet, comunidade ou perfil);
    - B: a onda de narrativa, ou seja, quantos tokens com nome igual ou parecido foram criados nos 30 min antes da entrada;
    - C: se o dev pagou perfil ou boost no DexScreener.
  - a API do X (paga) fica de fora por enquanto.
- **Bot parado (31/10, 12:37):** o processo da rodada 6 parou, sem erro no log e por causa desconhecida (provavelmente o terminal). O autor decidiu religar às 12:46 já com os registros A, B e C, **no mesmo banco e com as mesmas estratégias**.
  - As entradas de antes das 12:46 não têm os campos `twitter_tipo`, `narrativa_*` e `dex_*`.
  - O reinício zera o dia: as duas "principal" voltam a operar em 31/10, com o dia contado a partir do reinício. Na análise do A8, 31/10 conta como dois "dias", antes e depois das 12:46.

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

### Rodada 7 — carteiras por mercado e carteiras vencedoras (desde 02/11, sem análise) · `data/lab.sqlite`

- **Pedido do autor (01/11):** os resultados variam muito. Ele quer subir o acerto, sair rápido com 5% e diversificar em várias carteiras, uma por tipo de mercado ("quantidade não é qualidade").
- **Decisão do autor (01/11), sobre a análise final da rodada 6:**
  - a meta de 5% vale como **lucro líquido** e só na carteira de pool fundo, onde 5% é um movimento de verdade. A aba soon mantém o alvo de 1,3x (C6);
  - 4 tipos de carteira lado a lado: Nascentes (soon), Recém-migrados (H1), **Estabelecidos** (nova) e **Carteiras vencedoras** (nova);
  - carteiras vencedoras: gravar **e já filtrar**. Para respeitar o §4, a regra é fixada antes da rodada e não muda durante ela, a pontuação usa só o que aconteceu antes de cada entrada, e o controle soon grava a mesma métrica sem filtrar, como referência pareada;
  - operação: não mexer (sem vigia e sem retomada do estado ao religar);
  - aprovou os parâmetros propostos (ADR 0030): pool ≥ 100 SOL; janela de 2 a 24 h depois da migração; queda ≥ 8% desde a máxima de 30 min; repique ≥ 2%; stop de −5%; 60 min; carteira vencedora = ≥ 5 tokens fechados em 24 h, acerto ≥ 60%, resultado > 0 e retenção mediana ≥ 20 s; entrada com ≥ 2 vencedoras nos 60 s anteriores.
- **Estratégias** (`config/lab.rodada7.yaml`):

  | Carteira | Mercado | Entrada | Saída |
  | --- | --- | --- | --- |
  | `padre_soon_fast_exit` | Nascentes, controle intacto | a de hoje | −15% / 1,3x / 5 min |
  | `padre_soon_principal` | Nascentes | + limites 10/5 + cópias | igual |
  | `migrated_h1` | Recém-migrados, controle | a de hoje | saída da H1 |
  | `estabelecidos` | pool ≥ 100 SOL, 2–24 h depois da migração | queda ≥ 8% desde a máxima de 30 min + repique ≥ 2% + volume de 5 min ≥ 5% do mcap | +5% líquido / −5% / 60 min, limites 10/5 |
  | `soon_vencedoras` | Nascentes | filtro do padre + ≥ 2 carteiras vencedoras em 60 s | igual ao controle (pareado) |

- **Perguntas desta rodada:**
  1. A `estabelecidos` chega a 50 tokens? Com o IC acima de zero?
  2. No pareado, a `soon_vencedoras` fica à frente do controle?
  3. A soma das carteiras varia menos por dia que cada uma sozinha (`report dias`)?
  4. Com 3 dias ou mais, a H1 passa de 30 tokens com o IC acima de zero?
- **Correção de rumo (erro do Claude, 01/11):** o plano e o ADR 0030 dizem que o pool do PumpSwap cobra ~0,3% e que, por isso, o custo da `estabelecidos` seria menor. Os fills reais da `migrated_h1` em 31/10 e 01/11 mostram outra coisa:

  | Market cap (SOL) | Taxa por lado |
  | --- | --- |
  | < ~380 | 1,235% |
  | ~380 a ~1.400 | 1,186% |
  | > ~1.400 | 1,137% |

  A ida e volta no pool custa ~3,2%, quase o mesmo que na curva. Para +5% líquido, o preço precisa chegar a ~1,085x. O motor não muda, porque o alvo líquido usa a taxa real de cada evento. O que muda é a premissa: a hipótese A12 passa a depender só de o preço oscilar menos por trade num pool fundo, e não de um custo menor.
  - **Decisão do autor (01/11):** a correção fica só neste diário, sem um ADR 0031. O ADR 0030 segue como foi aceito.
- **Ferramentas novas:**
  - `report dias [arquivos]`: resultado por dia e de portfólio;
  - o `whatif` usa a taxa de cada trade e testa alvos líquidos de 3%, 5% e 8%. Calibração com os dados de 01/11: +2,0% estimado contra +0,8% real (o `whatif` é ~1 ponto otimista).
- **Portfólio da rodada 6 (`report dias`, 31/10 e 01/11):**

  | Carteira | 31/10 | 01/11 | Desvio diário |
  | --- | --- | --- | --- |
  | controle soon | −66,9% | +0,7% | 33,8% |
  | soon principal | −5,6% | +8,0% | 6,8% |
  | migrated_h1 | −3,2% | −15,7% | 6,3% |
  | migrated_h1 principal | +5,0% | −11,2% | 8,1% |
  | **portfólio** | −17,7% | −4,6% | 6,6% |

  O portfólio variou menos que o controle soon, mas a média continuou negativa. Diversificar entre carteiras sem vantagem só reduz a variação; não cria vantagem.
- **Início:** ligada em 02/11 à noite (commit `4f7fe55`), depois de arquivar o banco da v7 como `data/lab.sqlite_v7`. A cópia foi feita com `cp`, e por isso sobrou o `config/lab.rodada7.yaml` duplicado, removido no encerramento.
- **Resultado:** a rodada rodou, mas **não foi analisada**. Não há registro da data de fim nem da amostra. Os bancos ficaram na máquina onde rodaram, fora do repositório (`data/` não é versionada).
- **Perguntas sem resposta:** as 4 acima. A A11 (carteiras vencedoras) e a A12 (pool fundo) continuam sem teste com dados.
- **O que mudou no conhecimento consolidado:** nada.
- **Decisão do autor (02/11 e 25/11):** encerrar a Fase 2 sem gate (02/11) e encerrar o estudo e o projeto sem analisar a rodada 7 (25/11; ADR 0032).

## 6. Conhecimento consolidado

### Conclusão do estudo (25/11/2026)

**Nenhuma regra de entrada e saída testada teve expectativa positiva depois dos custos com confiança.** Em seis rodadas analisadas, nenhuma estratégia teve média por token > 0 com o IC 95% acima de zero. A pergunta da seção 1 tem resposta negativa para tudo o que foi testado, e por isso não se opera com dinheiro real (ADR 0032).

O que explica a perda, pelos achados confirmados:

1. **"Passou no filtro anti-golpe" não é sinal de compra** (C1). O screener tira o golpe evidente, mas os tokens que sobram também caem.
2. **A queda vem num bloco só** (C2, C4). O stop realizado sai bem pior que o configurado: −15% virou de −22% a −37% em média na aba *soon*, e −40% virou de −55% a −66% na H1. Com isso, é preciso acertar ~53% para empatar, e a referência da aba *soon* acertou de 20% a 45%.
3. **O custo come os alvos pequenos** (C6). A ida e volta custa ~3,3%, na curva e no pool.
4. **O resultado muda com o dia, e nada medido antes da entrada previu isso.** Mais de 35 métricas, termômetro de mercado, narrativa, links sociais e os nossos próprios resultados recentes trocaram de sinal de um dia para o outro.

Ficaram sem teste: A3 com mais dias, A5 (H1) com ≥ 30 tokens e IC acima de zero, A8 e A10 com mais dias, A11 (carteiras vencedoras) e A12 (pool fundo). Retomar qualquer uma delas exige um ADR novo que substitua o 0032.

### Confirmado (repetiu com dados novos)

| # | Achado | Evidência | Aplicado em |
| --- | --- | --- | --- |
| C1 | Comprar na aprovação do screener (migrados) perde muito | backtest de 21/10, −62% | serviço `paper` desligado na prática |
| C2 | Segurar posição depois da parcial perde: o despejo vai ao piso num bloco só | rodadas 1 e 2 | saída rápida, vendendo tudo no alvo |
| C3 | Curva ≥ 80% na entrada é armadilha | rodada 2 (−15%/token) e rodada 3 (−43%/token) | `max_progress_pct: 80` desde a rodada 4 |
| C4 | O stop realizado sai bem pior que o configurado (gap) | todas as rodadas: −15% virou −22% em média. Na rodada 4: −28,6% em 139 stops, e 3 dos 50 alvos saíram com prejuízo | considerar nas contas de expectativa: com stop real de ~−28% e alvo de ~+25%, é preciso acertar ~53%; acertamos 20–34% |
| C5 | Entrar na aba *soon* do pump.fun com o filtro do padre perde, mesmo com a curva < 80% | referência abaixo de 80%: −4% (r2), −6% (r3), −10,4% na r4 com IC [−17,6; −3,4] e 95 tokens | não insistir em variações de entrada nessa aba sem uma mudança estrutural |
| C6 | Alvo pequeno (≤ 1,10x) na aba *soon* perde: a ida e volta custa 3,26%, então 1,05x rende +1,5% líquido, e tocar 1,05x antes de −10% é cara ou coroa (48–52%) | rodada 6, `whatif` em 163 (31/10) e 204 (01/11) caminhos: todas as combinações de 1,05x a 1,10x negativas, mesmo com 0 ms | meta de 5% líquido só em pool fundo (rodada 7, `estabelecidos`); a aba *soon* mantém o alvo de 1,3x |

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
| A7: a latência explica a perda da aba *soon* | rodada 5: 300 ms empatou com 1000 ms (+1,1 ponto); 0 ms ganhou 7 pontos e ficou em −6,5% (79 tokens, IC [−13,6; +0,8]) |
| Dev ainda segura tokens (`dev_pct > 0`) | melhor em 31/10 (−0,7% contra −11,3%) e 01/11 (+7,1% contra −4,0%), mas pior na r4 (−19,7% contra −3,4%) e na r5 (−24,8% contra −13,4%): o sinal troca com o dia |
| DexScreener (perfil pago, boosts) na aba *soon* | rodada 6: 0 de 381 entradas tinham perfil pago ou boost; o token é novo demais |
| Cortes de métrica de um dia valem no dia seguinte | rodada 6: mais de 35 métricas, com os tercis de 31/10 aplicados em 01/11; nenhuma separou nos dois dias (volume/mcap, mcap e variação de 2 min trocaram de sinal) |
| Usar os nossos últimos resultados como termômetro | rodadas 2 a 5: depois de uma sequência boa, o próximo trade não foi melhor (nas rodadas 2 e 3, foi pior) |

### Em aberto (indícios, sem confirmação)

| # | Hipótese | Indício | Como testar |
| --- | --- | --- | --- |
| A3 | O resultado depende do horário e do momento do mercado | rodadas 2 e 3 opostas em sequência; só 2 horas positivas (r4 11h, +3,4%; r5 16h no 0 ms, +2,6%). Os nossos últimos resultados **não** servem de termômetro (r2 a r5) | r6: nenhuma faixa do `mercado_*` separou nos dois dias. Primeira manhã positiva com amostra: 01/11, 9h +14% (20) e 10h +5% (42). Rodada 7: `report dias` por dia e por hora |
| A5 | H1 (migrados: alta ≥ 25% + volume) | r5: 6 tokens, −29,8%. r6: 32 tokens, −3,4% (31/10) e −22,1% (01/11, IC [−43; −2]) | rodada 7: `migrated_h1`, controle, até passar de 30 tokens com dias diferentes |
| A8 | Limites do dia (stop 10%, alvo 5%) melhoram o resultado acumulado | simulação: cortam os dias ruins (−50% → −10%), mas a média por trade não muda. r6: a principal fez −5,5% e +7,8% contra −65,7% e +0,6% do controle | rodada 7: continuar contando dias |
| A9 | Links sociais (twitter, site, twitter não reutilizado) separam ganhadores | ideia do autor (narrativa); ~25% dos tokens usam metadata de ferramentas de lançamento | r6: ter twitter não separa; twitter reutilizado foi pior nos dois dias, mas são 13 tokens | continuar gravando |
| A10 | Cópias (mesmo símbolo, mint diferente): depois de um ganho, a cópia vai bem; depois de uma perda, vai mal | depois de perda: −19,0% (r4, 19) e −31,2% (r5, 14); depois de ganho: +6,6% (r4, 9) e +4,9% (r5, 5). Achado nos mesmos dados | rodada 6: `padre_soon_principal` (2 por nome no dia, a 2ª só depois de ganho); medir as duas no controle, que entra em todas |
| A11 | Carteiras vencedoras: entrar quando carteiras com histórico de lucro (medido no próprio feed) compram | ideia nova (01/11), estruturalmente diferente do filtro do padre (C5) | rodada 7: `soon_vencedoras` (≥ 2 vencedoras em 60 s), pareada com o controle, que grava a mesma métrica |
| A12 | Em pool fundo (≥ 100 SOL, 2–24 h depois da migração), um alvo de 5% líquido com stop curto ganha | o custo é menor e 5% é um movimento de verdade nesse mercado (C6) | rodada 7: `estabelecidos` |

## 7. Arquivos e comandos

| O quê | Onde |
| --- | --- |
| Estratégias ativas | `config/lab.yaml` (o comentário do topo diz a rodada) |
| Trades da rodada atual | `data/lab.sqlite` |
| Rodadas anteriores | `data/lab.sqlite_v1_madurovenceu` (rodada 2), `data/lab.sqlite_v2_piorrodada` (rodada 3), `data/lab.sqlite_v3_rodada4` (rodada 4), `data/lab.sqlite_v4_rodada5` (rodada 5, cortar em `opened_at < 2026-10-31`), `data/lab.sqlite_v5` (rodada 6, 31/10), `data/lab.sqlite_v6` (rodada 6, 01/11), `data/lab.sqlite_v7` (01/11 à noite, mesma config da rodada 6) |
| Log detalhado | `data/lab.log` |
| Relatório | `uv run python -m botsolana.lab report` |
| Outras saídas | `uv run python -m botsolana.lab whatif [estratégia]` |
| Resultado por faixa do mercado e por link social | `uv run python -m botsolana.lab regime [estratégia]` |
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

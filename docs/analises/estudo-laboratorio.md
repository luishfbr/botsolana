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
- **Resultado:** *em andamento.*

## 6. Conhecimento consolidado

### Confirmado (repetiu com dados novos)

| # | Achado | Evidência | Aplicado em |
| --- | --- | --- | --- |
| C1 | Comprar na aprovação do screener (migrados) perde muito | backtest de 21/10, −62% | serviço `paper` desligado na prática |
| C2 | Segurar posição depois da parcial perde: o despejo vai ao piso num bloco só | rodadas 1 e 2 | saída rápida, vendendo tudo no alvo |
| C3 | Curva ≥ 80% na entrada é armadilha | rodada 2 (−15%/token) e rodada 3 (−43%/token) | `max_progress_pct: 80` desde a rodada 4 |
| C4 | O stop realizado sai bem pior que o configurado (gap) | todas as rodadas: −15% virou −22% em média | considerar nas contas de expectativa |

### Refutado ou sem efeito

| Hipótese | Resultado |
| --- | --- |
| `soon_maduro` (idade ≥ 3 min) é lucrativo | +9,4% na rodada 2 e −27,6% na rodada 3: não se sustentou sozinho |
| Esperar uma correção desde o pico (`pullback`) | −9,9% na rodada 2 |
| Curva perto da migração (80–95%) | −10,3% na rodada 2, e confirmado ruim pelo C3 |
| Esperar 1 min de vida | o pior da rodada 1 (−17,8%) |
| Alvo menor (1,2x) | rodada 1: pior que o 1,3x |
| Mudar só a saída resolve | `whatif` da rodada 3: nenhuma saída fica positiva |

### Em aberto (indícios, sem confirmação)

| # | Hipótese | Indício | Como testar |
| --- | --- | --- | --- |
| A1 | Entrar depois da primeira chacoalhada ajuda (efeito de alternância) | pareado na rodada 2: −1,7% contra +13,3% | rodada 4, pareado `maduro` × referência |
| A2 | Alvo de 1,5x é melhor que 1,3x | maiores vitórias na rodada 3 (+42%, +47%) | rodada 4 + `whatif` |
| A3 | O resultado depende do horário e do momento do mercado | rodadas 2 e 3 opostas em sequência | rodada 4, dividida por hora |
| A4 | Top 10 > 30% piora | rodada 2: −5,9% contra −1,6% | rodada 4, dividida por token |
| A5 | H1 (migrados: alta ≥ 25% + volume) | não executada | rodar o teste pré-registrado ou a aba *migrated* no lab |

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

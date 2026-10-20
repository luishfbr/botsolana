# ADR 0006 — Coleta em janelas (modelo híbrido)

- **Status:** aceito
- **Data:** 2026-10-20
- **Decisores:** Luis Henrique
- **Substitui em parte:** ADR 0004 (orçamento da Helius distribuído pelo mês) e ADR 0005 (coleta contínua)

## Contexto

O ADR 0004 colocou holders e autoridades na Helius gratuita (1M créditos/mês) com um orçamento que reduz a frequência sozinho quando os créditos apertam. Espalhado por 30 dias, esse orçamento rende dados de holders pobres justamente nas primeiras horas, que são as que importam para o screener e para as entradas.

O autor prefere o princípio "quantidade não é qualidade": concentrar o orçamento em poucos dias de alta resolução em vez de espalhá-lo pelo mês. Isso também combina com a hospedagem das Fases 0 a 2 num PC local, que não fica ligado o tempo todo.

Ao mesmo tempo, o ADR 0003 acompanha cada token até a morte para evitar viés de sobrevivência. Pausar tudo fora da janela quebraria essa garantia.

Estimativa de consumo da Helius (~500 tokens migrados/dia, a confirmar com dados reais):

| Holders e autoridades | Créditos/dia | Dias de janela com 1M/mês |
| --- | --- | --- |
| 1 min nas 2h, 15 min até 48h | ~150 mil | ~6 |
| **1 min nas 2h, 1h até 48h** | ~85 mil | ~11 |
| 5 min nas 2h, 1h até 48h | ~35 mil | ~25 |

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| Coleta contínua (ADRs 0004/0005) | Mais dias de dados | Holders em baixa resolução nas primeiras horas |
| Janelas puras: tudo para fora da janela | Máxima economia | Mortes fora da janela só aparecem na próxima; viés de sobrevivência |
| **Híbrido (escolhida)** | Alta resolução onde importa; o acompanhamento até a morte continua | Duas faixas de comportamento no coletor |

## Decisão

### 1. O que depende da janela

Uma **janela de coleta** é um bloco contínuo de dias por mês, definido em `config/config.yaml` (início e fim em UTC). Dentro dela:

- a detecção de migrações (PumpPortal) fica ligada;
- os snapshots seguem o RF1.3 completo;
- holders, top holders e autoridades são consultados na Helius a cada 1 min nas primeiras 2h e a cada 1h até 48h;
- o orçamento diário da Helius é o orçamento mensal dividido pelos dias de janela.

### 2. O que continua fora da janela

- Snapshots de mercado dos tokens já detectados, que custam pouco e vêm do DexScreener: a cauda de 1h até 7 dias e a checagem diária até a morte (ADR 0003).
- **Não continuam:** a detecção de tokens novos e as consultas à Helius.

Se o PC estiver desligado, os snapshots atrasados são retomados quando ele voltar, como já acontece hoje.

### 3. Encerramento da janela

- A detecção para **48h antes do fim da janela**, para que todo token detectado tenha as primeiras 48h completas em alta resolução.
- O paper trading não abre posições nas **últimas 6h** da janela. Com a saída por tempo de 6h, toda posição fecha pelas regras normais.

### 4. Pausa planejada não é falha

- O período fora da janela é gravado em `collector_gaps` com o motivo `planned_pause`. A coluna `reason` já é texto livre, então não há mudança de schema.
- O gate da Fase 0 (72h seguidas) acontece dentro de uma janela.
- O critério "dias sem falha do coletor ≥ 90%" conta só os dias de janela e ignora as lacunas `planned_pause`.
- O prazo de revisão da Fase 2 passa de "4 semanas" para **20 dias de janela**. Com no máximo 5 trades por dia, 50 trades exigem no mínimo 10 dias de operação.

## Consequências

- A Fase 2 deve levar de 2 a 3 meses de calendário.
- O `docs/requisitos.md` muda em RF1.1, RF1.5, no critério de sucesso e no prazo da Fase 2, e ganha o RF1.6. A cópia no claude.ai precisa da mesma mudança.
- `config.yaml` ganha `collector.windows` (lista de janelas) e `collector.window_rules`: as 48h de corte da detecção e as 6h sem entradas.
- A duração da primeira janela é definida depois de medir o consumo real de créditos nos primeiros dias. Se o consumo passar da estimativa, a janela fica mais curta. A frequência de coleta não muda.

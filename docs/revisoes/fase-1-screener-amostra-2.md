# Revisão do screener — amostra 2 (versão 2)

- **Data da revisão:** 22/10/2026
- **Revisor:** Claude, a pedido de Luis Henrique. Conferência do autor: confirmada em 22/10/2026
- **Amostra:** `/screener/sample.csv?seed=1`, com 20 aprovados e 20 nunca aprovados, baixada às 15:19 (Brasília). A amostra só sorteia tokens da versão atual, então não repete a amostra 1.
- **Versão do screener:** `2+1191b5cc` (liquidez pelo SOL do pool, ADR 0016), no ar desde 22/10 09:47 (Brasília)
- **Tokens avaliados até a data:** 222 pela versão 2 (113 aprovados ao menos uma vez), contados às 15:27 (Brasília). Gate: ≥ 200.

## Método

Para cada aprovado, o preço do snapshot usado na primeira aprovação foi comparado com todos os snapshots seguintes do próprio coletor (1 por minuto). Para cada reprovado, foram contados os critérios que falharam em todas as avaliações. A janela vai da aprovação até 15:19 (Brasília): de 20 min a 5h30, conforme o token.

A regra de veredito foi fixada antes de olhar os casos e aplicada igual a todos:

- **Aprovado errou** se acontecer qualquer uma destas três coisas:
  - o preço caiu a 0,2x ou menos sem antes chegar a 2x (o alvo de saída parcial das Regras de negócio), ou seja, colapso sem chance de saída;
  - o RugCheck marcou rede de insiders depois da aprovação;
  - a aprovação usou um snapshot com 5 min ou mais.
- **Aprovado acertou** nos outros casos, inclusive quando o token subiu 2x ou mais e morreu depois. Esse é o ciclo comum de memecoin, e a regra de saída teria realizado parte do ganho.
- **Nunca aprovado acertou** se ao menos um critério falhou de fato (não só `unknown`), mesmo que o token tenha subido depois.

## Resultado

| Grupo | Acertou | Errou | Taxa de acerto |
| --- | --- | --- | --- |
| Aprovados (falso positivo = errou) | 4 | 16 | 20% |
| Nunca aprovados (falso negativo = errou) | 20 | 0 | 100% |

Os acertos foram SpaceXSI (3,3x e de pé), 1SHARE `yNeP…` (4,1x e de pé), LASTCALL (12x em 80 min e depois a zero) e DECOY (−29%, sem colapso).

## Erros encontrados

| Mint | Símbolo | O que aconteceu | Critério envolvido |
| --- | --- | --- | --- |
| `EomV…` | NVIDIA | 94 SOL no pool; a 0,2x em 1 min | nenhum (colapso entre snapshots) |
| `cXU1…` | 1SHARE | 39 SOL no pool; a 0,2x em 1 min | nenhum |
| `kxVs…` | COINBASE | 224 SOL no pool; a 0,2x em 3 min | nenhum |
| `6RKK…` | watchfomo | pico 1,6x; a 0,2x em 7 min | nenhum |
| `4AP2…` | HOPETOBER | 205 SOL no pool; a 0,2x em 11 min; uma reaprovação com snapshot de 5,6 min | idade do snapshot |
| `3iCW…` | Attention | a 0,2x em 12 min | nenhum |
| `p6gL…` | Claude AI | 270 SOL no pool; a 0,2x em 26 min | nenhum |
| `8Tig…` | Speed | pico 1,95x aos 42 min; pool de 280 a 0,3 SOL em 1 min | nenhum |
| `CnrP…` | Speed | aprovado às 14:16 com snapshot de 14:08 (repouso do PC), quando já tinha despencado | idade do snapshot; redes de insiders (+6 min) |
| `42S1…` | VECTOR | a 0,2x em 7 min | redes de insiders (+5 min) |
| `8iVf…` | Pumuckel | a 0,2x em 5 min | redes de insiders (+5 min) |
| `ApVS…` | SpaceX | pico 1,7x; a 0,2x em 32 min | redes de insiders (+5 min) |
| `BamA…` | Neura | pico 1,5x; a 0,2x em 10 min | redes de insiders (+10 min) |
| `CjNt…` | FAZ | pico 1,8x; a 0,2x em 10 min | redes de insiders (+12 min) |
| `2aKw…` | Gemini | 265 SOL no pool; a 0,2x em 11 min | redes de insiders (+13 min) |
| `6613…` | JAMESON | pico 4,8x aos 11 min; a 0,2x em 29 min | redes de insiders (+29 min) |

Outros pontos:

- **A versão 2 corrigiu o erro da amostra 1, mas não a taxa de acerto.** Nenhum aprovado estava morto na aprovação (o menor pool foi 13 SOL), mas o número de erros é o mesmo da amostra 1 (16 de 20). Agora o erro é outro: o pool é esvaziado em minutos depois da aprovação, quase sempre entre dois snapshots.
- **Redes de insiders chegam atrasadas.** Em 8 dos 16 erros, o RugCheck marcou a rede de 5 a 29 min depois da aprovação. É o mesmo atraso visto no backtest preliminar (mediana de 11 min).
- **Snapshot velho.** O screener avalia o snapshot mais recente sem olhar a idade dele. Duas aprovações da amostra usaram snapshots com 5,6 e 7,7 min, uma delas de antes do repouso do PC.
- **Reprovados também morrem.** Dos 20 nunca aprovados, 3 subiram 3x ou mais depois (tinfoilcat `FdaB…` 10x, crypto boy 3x, $WATERGI 34x por 2 min). Todos tinham um critério com falha real: redes de insiders, ou liquidez com pool zerado.
- **Sem preço na primeira avaliação:** 10 dos 20 reprovados não tinham preço no snapshot da primeira avaliação. Isso não muda o veredito, que veio dos critérios.

## Conclusões e ajustes propostos

1. **Idade máxima do snapshot:** decidida no ADR 0020. Snapshot com mais de 180 s na hora da decisão reprova (versão 3 das regras).
2. **O screener filtra golpes evidentes, mas não é sinal de entrada.** Isso confirma o backtest preliminar. Um sinal de entrada (hipótese H1 e o que vier dela) é pré-requisito da Fase 2, não um ajuste de limite do screener.
3. **A decidir antes da Fase 2:** esperar o RugCheck antes de aprovar. Nos 8 erros com rede de insiders, a marcação veio em até 30 min. O backtest preliminar, porém, mostrou que atrasar a entrada de 15 a 60 min não melhora o resultado (de −50% a −63%), porque os outros tokens morrem durante a espera. Por isso a espera entra no estudo do sinal de entrada, não como ajuste isolado. Qualquer mudança de regra exige decisão do autor e ADR.
4. **Continua pendente da amostra 1:** o critério de queda a partir do pico.
5. Nenhum limite do `config.yaml` muda por esta revisão.

O CSV com o veredito e o comentário de cada token (`revisao-screener-semente1-v2-preenchida.csv`) está com o autor.

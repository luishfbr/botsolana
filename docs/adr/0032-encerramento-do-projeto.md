# ADR 0032 — Encerramento do projeto como estudo

- **Status:** aceito
- **Data:** 2026-11-25 (a decisão de encerrar a Fase 2 é de 02/11/2026)
- **Decisores:** Luis Henrique
- **Substitui em parte:** ADR 0006 (janelas mensais), ADR 0018 (janela 2) e ADR 0021 (teste da H1 e alertas na Fase 3)

## Contexto

O objetivo do projeto era "aprender e medir com honestidade se a estratégia tem expectativa positiva após custos" (`docs/requisitos.md`). A Fase 3, com dinheiro real, só começaria depois do gate da Fase 2: ≥ 50 operações, expectativa > 0 após custos e drawdown ≤ 30%.

O que os dados mostraram (`docs/analises/estudo-laboratorio.md`):

- **Comprar na aprovação do screener perde muito** (C1): −62% por trade no backtest de 21/10. A revisão da Fase 1 já tinha mostrado que o screener filtra golpe evidente, mas não é sinal de entrada.
- **No laboratório, nenhuma estratégia teve média por token > 0 com o IC 95% acima de zero**, em seis rodadas e centenas de tokens. Exemplos:
  - referência da aba *soon* na rodada 4: −10,4%, IC [−17,6; −3,4], 95 tokens;
  - mesmo com latência zero (rodada 5): −6,5%, IC [−13,6; +0,8];
  - o melhor dia (01/11): +0,1%, IC [−4,6; +4,7].
- **Os motivos se repetiram em todas as rodadas:** o stop realizado sai bem pior que o configurado (C4), a ida e volta custa ~3,3% (C6), e nenhum corte de métrica separou bons e maus momentos em dois dias seguidos.

Em 02/11/2026, o autor encerrou a Fase 2 sem o gate cumprido. O PR #17 foi mesclado e a tag `v0.3.0` registra "encerrada por decisão do autor, gate não cumprido". Nenhum documento registrava essa decisão até este ADR.

Na mesma noite, a rodada 7 do laboratório foi ligada (commit `4f7fe55`). Ela rodou, mas os dados não foram analisados e não serão.

O `docs/requisitos.md` diz que, sem o gate, "a estratégia é revisada e o paper trading recomeça". O autor decidiu não recomeçar.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| Revisar a estratégia e recomeçar o paper trading | Segue o texto dos requisitos | Seis rodadas sem sinal; mais rodadas do mesmo tipo têm pouca chance de mudar a conclusão |
| Pausar o projeto | Deixa a Fase 3 em aberto | Mantém pendências e janelas de coleta sem dono |
| **Encerrar como estudo (escolhida)** | O objetivo de aprender foi cumprido, e a resposta foi "não operar com dinheiro real"; o repositório vira referência | As funções da Fase 3 nunca existirão |

## Decisão

1. **O projeto está encerrado como estudo.** A conclusão é: com os dados e as estratégias testadas, não há expectativa positiva depois dos custos, então **não se opera com dinheiro real**.
2. **A Fase 2 fica encerrada sem gate** (tag `v0.3.0`). **A Fase 3 não acontece:** RF4 (execução real), RF4.6 (kill switch), a carteira do bot e a VPS ficam fora.
3. **A janela 2 de coleta (21–29/11/2026) está cancelada.** O `config/config.yaml` fica só com a janela 1, e nenhuma janela futura foi definida. Quem quiser coletar de novo define a sua janela e usa a sua própria chave da Helius (`docs/runbooks/janelas-de-coleta.md`).
4. **A rodada 7 rodou e não foi analisada**, por decisão do autor. O `config/lab.yaml` continua com a configuração dela. A cópia duplicada `config/lab.rodada7.yaml` foi removida.
5. **Pendências fechadas como "não serão feitas":**

   | Pendência | Origem |
   | --- | --- |
   | Teste da H1 nos tokens de 22 a 25/10, com custos de 3% e 6% | ADR 0021, ADR 0022 |
   | Pesos da pontuação do screener (a coluna `score` continua vazia) | ADR 0012 |
   | Critério de token morto com `pool_sol` (`dead_liquidity_sol` continua `"0"`) | ADR 0016 |
   | Critério de queda a partir do pico e espera pelo RugCheck | revisões da Fase 1 |
   | GeckoTerminal como provedor reserva | ADR 0004 |
   | Alertas no Telegram (RF5) e alerta de container parado | ADR 0011, 0017, 0021 |
   | Comparação simulado × real (RF6.3) e contador fiscal (RF6.4, RFI1–RFI5) | ADR 0008, requisitos |
   | Backup diário automático (o script manual `scripts/backup_db.sh` continua) | requisitos |
   | Corte de 6h antes do fim da janela no `paper` (`entries_allowed` existe e é testado, mas nunca foi chamado) | ADR 0006 |
   | Conferir a exclusão do pool e os `excluded_owners` Raydium no top 10 | runbook de janelas |
   | Decodificadores LaunchLab/bonk e Meteora DBC no laboratório | ADR 0025 |
   | Vigia do feed e retomada do estado do laboratório | ADR 0030 |

6. **O ADR 0007 não é reavaliado.** O projeto vai ser enviado a outra pessoa como pacote `.zip` (`docs/runbooks/empacotar-zip.md`), sem acesso ao repositório. O fluxo de Git continua só com o autor.
7. **O que continua funcionando:**
   - coletor, screener, paper e painel sobem com `docker compose`;
   - o laboratório roda sem chave (`python -m botsolana.lab`);
   - o CI e o Dependabot seguem ativos para manter as dependências seguras.

## Erratas dos ADRs anteriores

ADRs aceitos não são editados (CLAUDE.md §5). Estes erros ficam registrados aqui:

| ADR | Erro | Correto |
| --- | --- | --- |
| 0003 | "Oito tabelas" | São 11: o ADR 0008 acrescentou `service_heartbeats`, `provider_usage` e `wallet_transactions` (migração 0002). A `alert_outbox` do ADR 0011 nunca foi criada |
| 0005 | "Sem tabela de heartbeat" | O ADR 0008 criou `service_heartbeats`, sem registrar a substituição |
| 0008 | Painel publicado em `127.0.0.1:8080` | No host é `127.0.0.1:8090`; 8080 é a porta dentro do container (`docker-compose.yml`) |
| 0012, 0016 | Deploy depois do gate de 72h | O gate da Fase 0 passou a ser de 4h (ADR 0019) |
| 0026 | Diz que o ADR 0025 previa a aba *migrated* com DexScreener e RugCheck | O ADR 0025 não prevê isso |
| 0028, 0029 | Comando `report regime` | O comando é `python -m botsolana.lab regime [estratégia]` |
| 0030 | Taxa do pool do PumpSwap de ~0,3% | De 1,137% a 1,235% por lado; correção já registrada no diário, rodada 7 |

## Consequências

- README, requisitos, diário do estudo, runbooks e `CLAUDE.md` passam a refletir o encerramento.
- Os parâmetros de risco do `config/config.yaml` ficam como estavam. Eles valem para o serviço `paper`, que continua funcional para quem quiser estudar o código.
- Retomar o projeto exige um ADR novo que substitua este, com uma estratégia nova e o gate da Fase 2 refeito do zero.
- A cópia do documento de requisitos no claude.ai precisa da mesma nota de encerramento.

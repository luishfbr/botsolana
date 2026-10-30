# ADR 0025 — Laboratório de paper trading rápido

- **Status:** aceito
- **Data:** 2026-10-30
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0021 a ADR 0024 (paper trading da Fase 2), que continuam valendo para o serviço `paper`

## Contexto

O serviço `paper` (ADR 0024) depende do coletor, e o coletor só detecta tokens novos dentro da janela da Helius (ADR 0006 e ADR 0018). A janela 1 terminou em 27/10 e a janela 2 começa em 21/11. Entre as duas, nenhum trade entra. Além disso:

- o ciclo é lento (snapshot de 60 s, ciclo de 30 s, Jupiter a 30 cotações/min). O backtest de 21/10 mostrou que a queda vem inteira entre dois snapshots;
- cada mudança de estratégia passa por um ADR;
- o gate pede 20 dias de janela, o que leva até cerca de janeiro de 2027.

O autor quer aprender rápido. Isso pede um laboratório que rode agora, com várias estratégias em paralelo, ajustável sem parar, e que imite como ele opera manualmente no padre.gg (abas *soon* e *migrated*).

## Opções consideradas

1. **Acelerar o serviço `paper` atual.** Continua preso à janela da Helius e ao ciclo por snapshots.
2. **DexScreener em lote.** Grátis, mas tem atraso de dezenas de segundos e não mostra holders nem fees por trade.
3. **Stream de trades pago do PumpPortal.** Simples, mas exige chave de API ligada a uma carteira com SOL de verdade e só cobre pump.fun e bonk.
4. **RPC pública da Solana (`logsSubscribe`).** Grátis e sem chave. Lê os eventos de cada trade direto da blockchain.

## Decisões

1. **Fonte: RPC pública da Solana (opção 4).** Um WebSocket com `logsSubscribe` (`mentions`) no programa de cada launchpad. Os eventos Anchor (`Program data:`) são decodificados localmente. No teste de 30/10, o pump.fun gerou cerca de 135 notificações/s, sem corte, das quais ~60% são transações que falharam e são descartadas.
2. **Processo único, sem Docker e sem Postgres.** Roda com `python -m botsolana.lab`. O estado fica em memória e os trades vão para um SQLite local (`data/lab.sqlite`, fora do Git). O log JSON vai para `data/lab.log`, e o terminal mostra um resumo.
3. **Métricas no estilo do padre, calculadas a partir dos trades:**
   - volume em USD;
   - market cap em USD;
   - idade;
   - holders (carteiras com saldo líquido positivo);
   - top 10 e % do dev;
   - fees pagas ao protocolo e ao criador;
   - progresso da curva;
   - variação de preço e compras × vendas numa janela.

   Só entram tokens vistos **desde a criação**: um token que já existia quando o laboratório ligou não tem histórico completo e nunca é operado.
4. **Estratégias em `config/lab.yaml`, recarregadas com o processo rodando.** Cada estratégia tem a sua carteira fictícia. Mudar uma estratégia não exige ADR, porque o laboratório não opera dinheiro. Um arquivo inválido é recusado e a versão anterior continua valendo. Uma posição aberta segue as regras de saída com que entrou.
5. **Carteira por estratégia (decisão do autor em 30/10):** 5 SOL fictícios, 0,25 SOL por trade e até 5 posições. A carteira para de entrar quando o patrimônio fica abaixo do stop configurado. Uma entrada por token e por estratégia.
6. **Execução simulada:**
   - a ordem é executada depois de um atraso configurável (padrão de 1 s), com as reservas do próximo evento do token, e não com as do evento que gerou a decisão. Isso evita olhar o futuro e imita a latência real;
   - o preço sai da fórmula exata da curva (produto constante sobre as reservas virtuais), com as taxas lidas do próprio evento. Os custos do ADR 0022 entram por lado: taxa de rede, prioridade e penalidade de slippage de 1%;
   - o trade simulado não altera as reservas reais.
7. **Migração.** Quando um token com posição aberta migra para o PumpSwap, o laboratório assina os logs do pool daquele token (`mentions: [pool]`) e passa a precificar pelas reservas do pool.
8. **Primeiro launchpad: pump.fun.** Os decodificadores do LaunchLab/bonk e do Meteora DBC (jup, bags) e a aba *migrated* vêm depois. Só tokens com quote em SOL.
9. **Sem gate e sem segredos.** O laboratório não lê, gera nem pede chave privada, carteira ou segredo, e não usa nem altera os tetos de `core/limits.py`. A Fase 3 (dinheiro real) continua exigindo gate, ADR e esses tetos. O serviço `paper` fica parado, mas não é apagado.

## Consequências

- O autor vê resultados em horas, sem depender da janela da Helius, e pode testar variações lado a lado.
- **Limitações conhecidas:**
  - holders e top 10 contam só compras e vendas na curva; transferências diretas entre carteiras não aparecem;
  - as "fees" são as do protocolo e do criador. Taxa de prioridade e gorjetas de Jito, que o padre pode somar, não entram;
  - a RPC pública pode limitar ou cair sem aviso. O laboratório reconecta com backoff e mostra o atraso do feed. Se o corte virar rotina, a troca de fonte (Helius ou PumpPortal pago) volta ao autor;
  - a simulação não sofre MEV nem disputa de bloco além da penalidade fixa. Resultados positivos aqui são necessários, mas não suficientes, para a Fase 3.

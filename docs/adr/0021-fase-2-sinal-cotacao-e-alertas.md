# ADR 0021 — Fase 2: sinal de entrada plugável, cotação pelo Jupiter e alertas adiados

- **Status:** aceito
- **Data:** 2026-10-22
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0003 (modelo de dados e parâmetros de risco), ADR 0006 (janelas) e ADR 0017 (alertas adiados)

## Contexto

A Fase 2 constrói o motor de paper trading (RF3). Três decisões vinham pendentes:

1. **Regra de entrada.** O documento manda entrar em todo token aprovado pelo screener. O backtest preliminar (`docs/analises/2026-10-21-backtest-preliminar.md`) e as duas revisões do screener mostram que isso perde cerca de 60% por trade: o screener filtra golpes evidentes, mas não é sinal de entrada. A hipótese H1 (momentum e volume) tem o teste pré-registrado com tokens detectados até 25/10 00:00 UTC.
2. **Fonte da cotação (RF3.2).** É preciso preço efetivo, impacto e rota do agregador, sem executar.
3. **Alertas (RF5).** O ADR 0017 pediu decidir antes da Fase 2.

Calendário: na janela 1, a detecção de tokens novos para em 25/10 00:00 UTC (48h antes do fim). O paper trading de verdade começa na janela 2 (21/11 a 29/11).

## Opções e decisão

| Tema | Opções | Decisão |
| --- | --- | --- |
| Entrada | Só o screener; esperar a H1 para começar; **motor com sinal plugável** | Motor com o sinal como etapa separada e configurável |
| Cotação | **Jupiter**; cálculo pelas reservas do pool | Jupiter, endpoint `GET https://api.jup.ag/swap/v2/order` sem `taker` |
| Alertas | **Seguir adiado**; Telegram já na Fase 2 | Adiados para a Fase 3 |

1. **Entrada.** A entrada passa a ter duas etapas: (a) as regras de entrada do documento (screener aprovado, capital livre, limites, impacto ≤ máximo, sem posição no token) e (b) um **sinal de entrada** escolhido no `config.yaml`. O motor nasce com o sinal `screener_only`, que é o documento como está. Em 25/10 a H1 roda nos dados de teste:
   - se cumprir o critério aceito em 21/10 (≥ 30 trades e média > +5% depois de 3% de custos), vira o sinal padrão por um novo ADR;
   - se não cumprir, o autor decide antes da janela 2.
2. **Cotação.** Usar o Jupiter, o mesmo agregador que a Fase 3 vai usar para executar.
   - Sem `taker`, o `/order` devolve só a cotação (`transaction: null`): `inAmount`, `outAmount`, `priceImpactPct`, `routePlan`, `feeBps` e `router`.
   - `priceImpactPct` é uma fração, e negativo significa perda (1 SOL num pool de ~250 SOL deu −0,061). O motor grava o impacto como percentual positivo de perda, na mesma unidade de `entry.max_price_impact_pct`.
   - Testado sem chave em 22/10: funciona. Começamos sem chave, com limite de taxa conservador no `config.yaml`. Se o limite sem chave não bastar, a chave gratuita do portal do Jupiter entra como Docker secret (`secrets/`), com um novo ADR.
   - Sem `taker`, a cotação vem com taxa de prioridade e aluguel zerados. Esses custos vêm do modelo de custos do RF3.3, num ADR próprio.
   - Num teste de ida e volta com 0,019 SOL num token do pump.fun (SpaceXSI), o custo foi de cerca de 2,9% (taxa do pool mais 0,1% do Jupiter). Bate com os 3% de custo usados na H1.
3. **Alertas.** O paper trading fica só no painel. O Telegram (desenho do ADR 0011) entra na Fase 3, junto com o kill switch (RF4.6).

## Consequências

- Serviço externo novo: `api.jup.ag`. Só o serviço `paper` fala com ele. Toda chamada tem timeout, retentativas e limite de taxa (`providers/http.py`), e a resposta é validada com Pydantic.
- Nenhum segredo novo por enquanto.
- O gate da Fase 2 continua o mesmo (≥ 50 operações, expectativa > 0 depois dos custos, drawdown ≤ 30%). A diferença é que o sinal de entrada usado fica registrado em cada trade (`entry_reason`).
- Sem alertas, as entradas e saídas do paper trading só aparecem no painel.
- O `docs/requisitos.md` muda: a regra de entrada 1 passa a citar o sinal de entrada (ADR 0021), e o RF5 fica marcado como adiado para a Fase 3. A cópia no claude.ai precisa da mesma mudança.

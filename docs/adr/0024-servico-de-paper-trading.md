# ADR 0024 — Serviço de paper trading: dados, papel no banco e contabilidade da banca

- **Status:** aceito
- **Data:** 2026-10-22
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0021 (sinal e cotação), ADR 0022 (custos) e ADR 0023 (regras do motor)

## Contexto

As regras do motor (`paper/rules.py`) e os custos (`paper/costs.py`) são funções puras. Falta o serviço que junta as aprovações do screener, as cotações do Jupiter e o estado da banca, decide e grava. Os serviços só se comunicam pelo banco, e cada um entra com um papel próprio, com o mínimo de permissões (CLAUDE.md §3 e §6).

## Decisões

1. **Container `paper`** (`python -m botsolana.paper`), com o papel `botsolana_paper` e a senha em `secrets/db_paper_password`. Ele fica nas redes `backend` e `egress`; a saída é só para o Jupiter e a cotação SOL/BRL (Binance, CoinGecko). Não expõe porta e não tem chave privada, porque a Fase 2 não tem carteira.
2. **Permissões do papel** (migração 0005), sem `DELETE`:

   | Tabela | Permissão |
   | --- | --- |
   | `tokens`, `token_snapshots`, `screener_results` | `SELECT` |
   | `trades` | `SELECT, INSERT, UPDATE` (fechar a posição) |
   | `trade_fills`, `trade_costs`, `bankroll_events` | `SELECT, INSERT` |
   | `service_heartbeats` | `SELECT, INSERT, UPDATE` |

3. **Gatilho de entrada.** Abre posição quando aparece a **primeira aprovação** de um token pela versão atual do screener, desde que:
   - a aprovação tenha no máximo `paper.max_approval_age_seconds` (60 s), para um reinício do serviço não entrar em aprovações velhas;
   - o token nunca tenha tido posição no modo `paper`, ou seja, não há reentrada. É o mesmo gatilho do backtest preliminar e da H1, o que mantém os resultados comparáveis. Confirmado pelo autor em 22/10/2026: depois de uma saída, o token quase sempre já caiu 40% ou mais, e as reaprovações de tokens mortos gastariam as 5 vagas do dia.

   Depois disso vêm o sinal de entrada configurado (`paper.entry_signal`, hoje só `screener_only`; ADR 0021) e as regras de entrada 2 a 5.
4. **Ciclo de 30 s** (`paper.tick_seconds`; ADR 0023). Em cada ciclo, o serviço faz duas coisas:
   - cota a venda de cada posição aberta e aplica as saídas;
   - procura aprovações novas e aplica as entradas.
5. **Banca em SOL.** Na primeira execução, o serviço grava um evento `initial` com o capital de trade (R$ 180 = banca menos reserva), convertido pela cotação do momento. Depois disso, a banca só muda por eventos:
   - `buy` (−SOL da compra), `sell` (+SOL da venda) e `cost` (cada custo estimado, com a devolução do aluguel positiva);
   - `stop`, sem movimento, quando o capital fica abaixo do stop da banca. Com o stop registrado, nenhuma entrada nova acontece. As posições abertas continuam saindo pelas regras.

   Na simulação, os custos saem do capital de trade e não da reserva. É conservador: a reserva existe para a carteira real.
6. **Execução simulada.** Preço cotado e preço efetivo são o mesmo, o da cotação. A divergência entre os dois só existe na Fase 3. A cotação SOL/BRL de cada execução vem do mesmo cliente do coletor (`SolBrlRate`, com cache de 60 s).
7. **Unidades.** As quantidades do Jupiter vêm em unidades brutas e são convertidas pelos `decimals` do token. O preço é SOL por token, em unidades inteiras.
8. **Venda parcial.** Na realização parcial, o serviço cota de novo a quantidade exata a vender antes de gravar.
9. O painel passa a esperar o batimento do serviço `paper`.

## Consequências

- Mais um papel e mais um segredo. Num banco que já existe, o papel é criado uma única vez com `scripts/create_db_role.sh paper` (runbook `papeis-do-banco.md`).
- O P&L Simulado do painel passa a ter dados assim que a primeira posição fechar.
- Fora da janela de coleta, não há aprovações novas e o serviço só acompanha as posições abertas.

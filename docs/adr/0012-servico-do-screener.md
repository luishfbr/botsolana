# ADR 0012 — Serviço do screener: supply, pontuação, papel do banco e falhas

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Substitui:** o item 2 do ADR 0010 (origem do supply no % do criador)
- **Complementa:** ADR 0010 (critérios) e ADR 0008 (batimento dos serviços)

## Contexto

O screener vira um serviço próprio (container e papel de banco). Quatro pontos não estavam decididos:

1. O ADR 0010 manda calcular o % do criador com o supply da Helius. Só que o coletor usa esse supply apenas em memória: ele não fica no banco.
2. Os critérios de pontuação (idade, crescimento de holders, volume em relação à liquidez, score externo) não têm pesos, e ainda não há dados para calibrá-los.
3. Os papéis do banco são criados por `docker/postgres/initdb.d/01-roles.sh`, que só roda na criação do volume. O dono do schema não pode criar papéis (`NOCREATEROLE`), então uma migração também não pode.
4. Uma falha do screener (ex.: RugCheck fora do ar) não pode se misturar às lacunas do coletor, que alimentam os gates da Fase 0 e da Fase 2.

## Decisão

1. **Supply do relatório do RugCheck.** % do criador = `creatorBalance` / `token.supply` do mesmo relatório. Os dois números vêm da mesma leitura e são consistentes entre si, e o schema não muda. Sem supply no relatório, o critério fica `unknown`.
2. **Pontuação: só os dados brutos por enquanto.** Cada avaliação grava em `criteria`, sob a chave `ranking`, os valores brutos (idade em minutos, holders, volume de 1h e de 5 min sobre a liquidez, `score_normalised` e riscos do RugCheck). A coluna `score` fica vazia. Os pesos serão decididos depois da revisão manual da Fase 1, num ADR próprio.
3. **Papel `botsolana_screener`.** Lê `tokens`, `token_snapshots` e `screener_results`; insere em `screener_results`; lê, insere e atualiza `service_heartbeats`. A senha fica no segredo `db_screener_password`.
   - Instalações novas: o `01-roles.sh` cria o papel.
   - Bancos que já existem: `scripts/create_db_role.sh`, rodado uma vez com o superusuário (runbook `docs/runbooks/papeis-do-banco.md`).
   - As permissões são dadas numa migração. Como nas anteriores, ela não falha se o papel ainda não existir.
4. **Falhas do screener:** o serviço grava o próprio batimento em `service_heartbeats` (o painel já mostra se o serviço está vivo). Se o RugCheck falhar, os critérios de criador e insiders ficam `unknown` e o token é reprovado naquela avaliação; o motivo vai para o log. Nada é gravado em `collector_gaps`.
5. **Healthcheck e batimento compartilhados:** `health.py` e `heartbeat.py` saem de `collector/` e vão para `core/`, parametrizados pelo nome do serviço.

## Consequências

- O % do criador depende do RugCheck estar no ar. Isso já era verdade para o saldo do criador, então não há dependência nova.
- Instalar o papel no banco atual exige um passo manual único. Ele está documentado no runbook.
- O container do screener só sobe depois do gate de 72h da Fase 0, porque precisa da migração e de uma imagem nova.
- Enquanto não houver pesos, os aprovados não têm ranking: o alerta de aprovação sai na ordem em que os tokens são aprovados.

# ADR 0015 — Repouso do PC: lacuna registrada e gate zerado

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Substitui:** o item 2 do ADR 0014, só na parte do batimento atrasado
- **Complementa:** RF1.5 ("lacunas quando o PC desliga são registradas")

## Contexto

Em 21/10, o Mac, na bateria, entrou em repouso das 11:49 às 13:42 (Brasília). O processo do coletor não caiu: ficou congelado e voltou sozinho. Duas consequências:

1. Só o detector registrou lacuna, porque a conexão com o PumpPortal caiu. Os dados de mercado e on-chain simplesmente pararam, sem registro, o que viola o RF1.5.
2. O gate de 72h (ADR 0014) conta desde o início do processo. Com o batimento atrasado, a contagem só ficou parada enquanto o PC dormia. Quando ele acordou, voltou a contar desde o início do processo, como se as quase 2h paradas tivessem sido de coleta.

## Decisão

1. O coletor ganha um vigia (`SuspendWatcher`) que lê o relógio a cada 30 s. Um salto maior que 90 s (`MAX_AGE_SECONDS` do healthcheck) só acontece se o processo ficou congelado. Nesse caso, ele grava uma lacuna **encerrada**, do último sinal de vida até agora, em cada componente, com o motivo `PC suspenso (repouso): coletor congelado`.
2. O gate de 72h passa a contar do mais recente entre o início do processo e o fim da última lacuna de suspensão. Repouso do PC zera o gate, como um reinício.
3. Lacunas de provedor continuam sem zerar o gate (ADR 0014).

## Consequências

- O PC precisa ficar acordado durante a coleta: na tomada e com `caffeinate -dims`, ou "evitar repouso automático quando conectado à energia". O runbook do painel registra isso.
- O repouso das 11:49 às 13:42 de 21/10 aconteceu antes do vigia existir. Ele só ficou registrado como lacuna do detector. O gate recomeça com o deploy desta correção.
- Um congelamento curto (menos de 90 s) não é detectado. É uma margem aceitável diante do intervalo de 60 s dos snapshots.

# ADR 0028 — Cópias e stop da carteira por estratégia no laboratório

- **Status:** aceito
- **Data:** 2026-10-31
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0025, ADR 0026 e ADR 0027 (laboratório)

## Contexto

Ao fim da rodada 5, o autor apontou três motivos para nenhuma estratégia ficar positiva:

1. o momento do mercado;
2. várias entradas no mesmo token;
3. a falta de limites diários.

Ele pediu no máximo 2 entradas por token, "priorizando sempre o ganho".

Cada estratégia já entrava uma vez só por mint. As entradas repetidas que o autor viu eram **cópias**: tokens com o mesmo símbolo e mint diferente, como `Shithouse` ×2 e `odds` ×4. Elas foram de 30% a 40% das entradas da referência nas rodadas 4 e 5.

Separando as cópias pelo resultado da entrada anterior com o mesmo nome:

| Rodada | 1ª do nome | Cópia depois de perda | Cópia depois de ganho |
| --- | --- | --- | --- |
| r4, referência | −10,3% (67) | −19,0% (19) | +6,6% (9) |
| r5, referência | −16,0% (36) | −31,2% (14) | +4,9% (5) |
| r5, 0 ms | −9,1% (56) | −10,1% (9) | +6,1% (14) |

As rodadas 2 e 3 tiveram poucas cópias e mostraram sinais trocados. O padrão foi achado nos mesmos dados em que foi medido, então é só um candidato (A10 do estudo).

Outro problema: o stop da carteira (patrimônio < 2,5 SOL) parou a referência depois de cerca de 1h20 nas rodadas 4 e 5. Num teste de muitas horas, o controle some e o termômetro (ADR 0027) fica sem dados no resto do dia.

## Opções consideradas

- **Cópias:**
  - a 2ª entrada só depois de uma perda na 1ª (a formulação literal do autor);
  - **a 2ª só depois de um ganho na 1ª (escolhida pelo autor)**, que é o que os dados das rodadas 4 e 5 sugerem;
  - uma entrada por nome.
- **Janela do nome:**
  - a rodada inteira, mas nomes genéricos (BTC, PEPE) voltam em dias diferentes sem relação;
  - **o dia de Brasília (escolhida)**, o mesmo dos limites do dia.
- **Stop da carteira:**
  - manter 2,5 SOL em todas;
  - **permitir um valor por estratégia, com `"0"` nos controles (escolhida)**. É dinheiro fictício, e o stop diário de 10% já é testado nas estratégias "principal".

## Decisões

### Cópias
- Novos campos opcionais na estratégia: `max_entries_per_name` e `name_reentry_after` (`win`, `loss` ou `any`).
- O nome é o símbolo do token sem espaços nas pontas e sem diferenciar maiúsculas. Um símbolo vazio não tem regra.
- Uma cópia não entra:
  - se a entrada anterior do nome ainda está aberta;
  - se há uma compra pendente de outro token com o mesmo nome (as cópias costumam disparar no mesmo segundo).
- O registro é remontado das posições do SQLite ao reiniciar. Não muda o schema.
- Rodada 6: `max_entries_per_name: 2` e `name_reentry_after: win` nas estratégias "principal". Os controles continuam entrando em todas as cópias, para que outras regras possam ser simuladas depois sobre os trades deles.

### Stop da carteira
- `stop_below_sol` na estratégia substitui o `wallet.stop_below_sol` só para ela, e precisa ser menor que `initial_sol`.
- O stop passa a ser conferido pelo motor, ao iniciar e depois de cada venda, com o valor da estratégia.
- Rodada 6: `"0"` nos dois controles (`padre_soon_fast_exit` e `migrated_h1`). As "principal" ficam com os 2,5 SOL gerais.

### Análise
- Novo comando `report regime`: resultado por token em tercis de cada `mercado_*` e por link social, com IC 95% por bootstrap e semente fixa.
- É exploratório. O filtro de mercado só entra na rodada 7, decidido sobre os dados da rodada 6 e validado com dados novos.

### CLI
- Qualquer argumento desconhecido, inclusive `--help`, só mostra o uso. Em 31/10, um `--help` ligou o bot por 1 min e gravou 5 trades no banco da rodada 5.

## Consequências

- Os controles operam o dia todo e podem perder toda a banca fictícia. O P&L da carteira deles deixa de ter significado como banca. Vale a média por token.
- A regra de cópias e os limites do dia ficam juntos na "principal". O efeito de cada um é separado na análise, simulando cada regra sobre os trades do controle.
- Na operação real (Fase 3), os limites de banca continuam os de `core/limits.py`. Nada daqui vale lá sem um ADR próprio.

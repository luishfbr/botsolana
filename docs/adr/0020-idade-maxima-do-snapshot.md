# ADR 0020 — RF2.9: idade máxima do snapshot na avaliação

- **Status:** aceito
- **Data:** 2026-10-22
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0010 (critérios do screener) e ADR 0016 (liquidez pelo SOL do pool)

## Contexto

O screener avalia o snapshot de mercado mais recente que ainda não avaliou, sem olhar a idade dele (`ScreenerRepository.candidates`). Na revisão da amostra 2 (`docs/revisoes/fase-1-screener-amostra-2.md`), duas aprovações usaram snapshots velhos:

- Speed (`CnrP…`) foi aprovado às 17:16 UTC com o snapshot das 17:08, tirado antes de o PC entrar em repouso. Às 17:16 o token já tinha despencado: o pool tinha ido de 264 SOL para menos de 1 SOL.
- HOPETOBER (`4AP2…`) foi reaprovado com um snapshot de 5,6 min.

O coletor grava 1 snapshot por minuto nas 2h em que o screener avalia. Na versão 2 das regras (13.697 avaliações), a idade do snapshot na hora da decisão teve mediana de 15 s, p90 de 64 s e p99 de 187 s. As idades acima disso vêm de repouso do PC, de atraso do coletor ou de um ciclo lento do RugCheck. Na Fase 2, uma aprovação vira entrada. Aprovar com um dado de minutos atrás é comprar sem saber o estado do pool.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| Pular o snapshot velho, sem gravar avaliação | Não muda as regras nem a versão | A decisão some do registro (contraria o RF2.7); o motivo não aparece no painel |
| **Critério novo que reprova (escolhida)** | Mesmo padrão dos outros critérios: gravado, com valor e limite, visível no painel e no log | Muda a versão das regras para 3 |
| Limite de 120 s | Mais rigoroso | Reprova ~3% das avaliações; um snapshot perdido já reprova |
| **Limite de 180 s (escolhido)** | 3 ciclos do coletor; reprova ~1,1% das avaliações da versão 2 e pega os dois casos da amostra | Ainda aceita um dado de até 3 min |
| Limite de 300 s | Mais tolerante (~0,5%) | Deixaria passar quase igual o caso de 5,6 min |

## Decisão

1. Novo critério eliminatório, **RF2.9**: a idade do snapshot na hora da decisão não passa de `screener.max_snapshot_age_seconds` = **180 s**. Um teste trava o valor.
2. A idade é medida do horário do snapshot até o horário da avaliação, depois da consulta ao RugCheck, porque a decisão acontece nesse instante.
3. Valor no limite passa. Acima dele, o critério fica `fail`, com a idade em segundos como valor.
4. `RULES_VERSION` passa para 3. As avaliações antigas não têm o critério e aparecem com "—" no painel.

## Consequências

- Depois de um repouso do PC ou de uma falha do coletor, nenhum token é aprovado até chegar um snapshot novo.
- As aprovações da versão 3 são um subconjunto das que a versão 2 faria com os mesmos dados. Por isso, a revisão da amostra 2 continua valendo para o gate da Fase 1.
- O `docs/requisitos.md` ganha o RF2.9. A cópia no claude.ai precisa da mesma mudança.
- O deploy só acontece depois do gate da Fase 0, para não reiniciar o coletor no meio da contagem.

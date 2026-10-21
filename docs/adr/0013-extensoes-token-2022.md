# ADR 0013 — Critério RF2.8: extensões Token-2022 só de uma lista permitida

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0010 (critérios do screener)

## Contexto

Na simulação do screener com os 107 tokens da primeira janela, dois tokens vindos de pools pump-amm **não eram do pump.fun** (`launchpad` vazio no RugCheck). Eram Token-2022 com extensões que permitem golpe:

- `permanentDelegate`: um endereço pode mover ou queimar os tokens de qualquer holder;
- `transferHook` e `transferFeeConfig`: código ou taxa em toda transferência, que podem impedir a venda;
- `defaultAccountState`: contas novas nascem congeladas;
- `pausableConfig`: as transferências podem ser pausadas.

Os dois foram reprovados porque também tinham as autoridades ativas. Mas os critérios RF2.1 a RF2.6 não pegam um token que revogou as autoridades e manteve essas extensões.

Os tokens do pump.fun também são Token-2022, só que com extensões de metadados (`metadataPointer` e `tokenMetadata`). Então rejeitar Token-2022 em si reprovaria todo o universo.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| **Lista de extensões permitidas (escolhida)** | Uma extensão nova ou desconhecida também reprova | Se o pump.fun passar a usar outra extensão inofensiva, todos os tokens reprovam até a lista ser atualizada |
| Lista de extensões proibidas | Não reprova extensões novas inofensivas | Deixa passar uma extensão perigosa que ainda não está na lista |
| Exigir `launchpad = pump_fun` | Simples | Depende de uma classificação do RugCheck; não pega extensões perigosas num token do pump.fun |

## Decisão

1. Novo critério eliminatório **RF2.8**: o token reprova se tiver alguma extensão Token-2022 ativa fora de `screener.allowed_token_extensions` no `config.yaml`. A lista inicial é `metadataPointer` e `tokenMetadata`.
2. As extensões ativas vêm do relatório do RugCheck (`token_extensions`, considerando só as que têm valor). Sem relatório, o critério fica `unknown` e o token reprova, como os outros (ADR 0010).
3. O valor gravado em `criteria` lista as extensões que reprovaram, para a revisão manual.
4. Não exigir `launchpad = pump_fun` por enquanto. Pode virar critério depois, se a revisão manual mostrar tokens de fora passando.

## Consequências

- O `docs/requisitos.md` ganha o RF2.8. A cópia no claude.ai precisa da mesma mudança.
- Se o pump.fun adotar uma extensão nova, o screener reprova tudo, e o log mostra qual extensão foi. Basta incluí-la na lista depois de conferir o que ela faz.
- A lista permitida entra no hash da `screener_version`.

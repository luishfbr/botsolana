# ADR 0014 — Gate das 72h: mede o tempo de pé do coletor, não as quedas de provedor

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Substitui:** a regra de contagem do gate de 72h descrita no ADR 0008 (`dashboard/status.py`) e o item 3 do ADR 0009, que ela engloba

## Contexto

O gate da Fase 0 diz: "coletor rodando 72h seguidas com lacunas registradas". O painel contava as 72h desde o fim da última lacuna de falha, de qualquer componente. Em 21/10, duas quedas de 15 a 30 s da Helius ("account index service overloaded", erro `-32603`) zeraram a contagem. Quedas curtas como essas parecem comuns no plano gratuito. Com essa regra, as 72h seguidas podem não fechar dentro de uma janela de coleta.

A expressão "com lacunas registradas" indica que as lacunas são esperadas, e que o gate exige que elas fiquem registradas, não que não existam.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| **Só queda do coletor zera (escolhida)** | Leitura literal do requisito; mede o que o gate quer provar (o coletor fica de pé e registra o que acontece) | Uma queda longa de provedor não zera o gate |
| Queda do coletor ou lacuna acima de X min | Pega quedas longas de provedor | Mais um parâmetro; o limite seria arbitrário |
| Qualquer lacuna de falha zera (anterior) | Mais rigoroso | O gate pode nunca fechar por causa de solavancos do provedor |

## Decisão

1. A contagem das 72h é o tempo desde o início do processo do coletor (`started_at` do batimento).
2. Ela zera quando o coletor reinicia (por qualquer motivo, inclusive parada inesperada) e fica parada enquanto o batimento estiver atrasado.
3. Lacunas de provedor e pausas planejadas **não** zeram a contagem. Elas continuam:
   - registradas em `collector_gaps` (RF1.5);
   - visíveis na aba Operação;
   - contando no critério "dias sem falha do coletor ≥ 90%" do gate da Fase 2.

## Consequências

- Quem fecha o gate também precisa olhar a lista de lacunas no painel, porque um provedor fora do ar por horas não aparece na barra de progresso.
- Qualquer deploy que recrie o container do coletor zera a contagem. Por isso, durante o gate, os serviços novos sobem com `docker compose up -d --no-deps <serviço>`.

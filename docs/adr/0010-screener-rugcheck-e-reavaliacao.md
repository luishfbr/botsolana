# ADR 0010 — Screener: fonte dos dados de criador e bundle, e momento da avaliação

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0003 (`screener_results` com critérios em JSONB e versão) e ADR 0004 (provedores)

## Contexto

O RF2 tem seis critérios eliminatórios. Os quatro primeiros (autoridades, liquidez e top 10 ajustado) já têm dados no coletor. Os outros dois, não:

- **RF2.5, carteira do criador:** a coluna `tokens.creator` está vazia em 100% dos tokens. O evento de migração do PumpPortal não informa o criador.
- **RF2.6, bundle:** a definição é "poucas carteiras novas comprando no mesmo bloco do lançamento". O lançamento acontece na curva de bonding, antes da migração, que é quando o coletor começa a acompanhar o token.

Dados da primeira janela (21/10, cerca de 13h de detecção): 73 tokens detectados (5 a 6 por hora). Em 70 dos 72 checados, a mint e a freeze authority já estavam revogadas, o que é o padrão do pump.fun.

## Opções

**Fonte de criador e bundle**

| Opção | Prós | Contras |
| --- | --- | --- |
| **RugCheck (escolhida)** | API pública e sem chave; um relatório por token traz criador, saldo do criador, insiders, riscos e score (que também serve para o critério de pontuação "ferramenta externa") | Serviço externo novo; limite de taxa não documentado; insider não é exatamente "compra no bloco de lançamento" |
| Histórico do mint pela Helius | Sem serviço novo; definição literal | Paginar até a primeira transação de um token ativo gasta muitos créditos do plano gratuito |
| PumpPortal `subscribeNewToken` | Criador em tempo real | Dezenas de milhares de tokens por dia que nunca migram; não resolve bundle |
| Adiar RF2.5 e RF2.6 | Rápido | Checklist incompleto no gate |

**Momento da avaliação**

| Opção | Prós | Contras |
| --- | --- | --- |
| **Reavaliar a cada snapshot até uma idade máxima (escolhida)** | Um token reprovado no início pode ser aprovado depois; todas as avaliações ficam gravadas (RF2.7) | Mais linhas em `screener_results` e mais consultas ao RugCheck |
| Uma vez, X minutos após a migração | Simples e barato | Perde tokens que melhoram depois do primeiro momento |

## Decisão

1. **RugCheck** (`GET https://api.rugcheck.xyz/v1/tokens/{mint}/report`) passa a ser um provedor, atrás de uma interface em `providers/`, com timeout, retentativas com backoff e limite de taxa conservador no `config.yaml`. A resposta é validada com Pydantic e só os campos usados são lidos. O relatório de cada token fica em cache e é reaproveitado por um intervalo configurável.
2. **RF2.5:** % do supply com o criador = `creatorBalance` / supply. O supply vem do coletor (Helius) e é conferido com o do relatório.
3. **RF2.6 passa a ser "sem indício de bundle ou rede de insiders"**: o token reprova se o RugCheck detectar uma rede de insiders (`graphInsidersDetected > 0`) ou se os top holders marcados como `insider` somarem acima de um limite configurável. É uma aproximação da definição original ("compras no bloco de lançamento"): as duas apontam para carteiras coordenadas segurando o supply. O `docs/requisitos.md` muda no RF2.6, e a cópia no claude.ai precisa da mesma mudança.
4. **Pontuação externa:** `score_normalised` e a lista de `risks` são gravados no JSONB de critérios. Eles entram no ranking, não na eliminação.
5. **Momento:** o screener avalia o token sempre que existir um snapshot novo, até a idade máxima `screener.max_age_minutes` do `config.yaml`. Cada avaliação vira uma linha em `screener_results`. O alerta de aprovação sai só na **primeira** aprovação de cada token.
6. **Dados incompletos reprovam:** sem liquidez, sem top 10 ajustado ou sem relatório do RugCheck, o critério fica como `unknown` e o token não é aprovado naquela avaliação. Nunca se aprova por falta de dado.
7. Os limites numéricos (liquidez mínima, top 10 máximo, % do criador, % de insiders, idade máxima) são parâmetros de risco. Eles são decididos pelo autor e registrados no `config.yaml` com justificativa.

## Consequências

- Dependência de um serviço externo gratuito, sem garantia de disponibilidade nem de limite. Uma falha do RugCheck vira lacuna do componente `screener` e deixa os critérios RF2.5 e RF2.6 como `unknown`, reprovando o token.
- A Fase 1 ganha o serviço `screener` (um container, com um usuário de banco próprio: lê tokens e snapshots e insere em `screener_results`).
- O RF2.6 deixa de seguir a definição literal. Se o paper trading mostrar bundles passando, a definição literal (via Helius) volta como opção num novo ADR.
- O cálculo do % do criador depende do supply coletado pela Helius, que só existe dentro da janela de coleta. Fora da janela, o critério fica `unknown`.

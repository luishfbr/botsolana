# ADR 0011 — Alertas: Telegram pela Bot API e fila de saída no banco

- **Status:** aceito
- **Data:** 2026-10-21
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0001 (serviços conversam só pelo banco) e ADR 0010 (screener)

## Contexto

O RF5 pede alertas no Telegram. Na Fase 1 entram os que não dependem de posições: token aprovado no screener (RF5.1) e falhas do coletor (parte do RF5.4). Os demais (entrada e saída, liquidez de posição aberta, limites, resumo diário) vêm com o paper trading.

Como os serviços só se comunicam pelo banco, o alerta precisa ir de quem o gera (screener, coletor) para quem o envia (serviço `alerts`) sem se perder nem ser repetido num reinício.

## Opções

**Cliente do Telegram**

| Opção | Prós | Contras |
| --- | --- | --- |
| **`httpx` direto na Bot API (escolhida)** | Sem dependência nova; na Fase 1 só é preciso `sendMessage` | Comandos (kill switch, Fase 3) vão exigir mais código ou outra decisão |
| `python-telegram-bot` | Completa, popular e com comandos prontos | Dependência grande para só enviar mensagens |

**Entrega**

| Opção | Prós | Contras |
| --- | --- | --- |
| **Tabela `alert_outbox` (escolhida)** | Nenhum alerta perdido ou repetido em reinícios; um formato só para todos os tipos | Mudança de schema |
| Ler as tabelas de origem | Sem tabela nova | Frágil em reinícios; uma consulta por tipo de alerta |

## Decisão

1. **Tabela `alert_outbox`:** `id`, `kind` (ex.: `screener_approved`, `collector_gap`), `dedup_key` (único: impede o mesmo alerta duas vezes, ex.: `screener_approved:<mint>`), `payload` (JSONB), `created_at`, `sent_at`, `attempts` e `last_error`. Migração Alembic com grants:
   - o `screener` e o `collector` só **inserem**;
   - o `alerts` lê e atualiza `sent_at`, `attempts` e `last_error`;
   - o painel só lê.
2. **Serviço `alerts`:** um container e um usuário de banco próprios. Ele lê os pendentes em ordem, envia, marca como enviado e tenta de novo com backoff, até um máximo configurável de tentativas. Mensagens em português, horários em Brasília, valores em SOL e R$.
3. **Telegram:** `httpx` com `POST https://api.telegram.org/bot<token>/sendMessage`, timeout, retentativas e respeito ao `retry_after` em caso de HTTP 429.
   - O token fica em `secrets/telegram_bot_token` (Docker secret). Como ele vai na URL, a URL nunca aparece em log nem em mensagem de erro, como já é feito com a Helius.
   - Os destinos são uma lista de chat IDs autorizados no `config.yaml`. Na Fase 1 o bot **só envia**; não lê mensagens nem aceita comandos.
4. Falhas do coletor: o coletor insere um alerta quando abre uma lacuna de falha (nunca para `planned_pause`) e outro quando a fecha, com a duração.

## Consequências

- Mudança de schema e dois serviços novos (`screener` e `alerts`), cada um com usuário de banco e permissões mínimas.
- O kill switch pelo Telegram (RF4.6) vai exigir receber comandos de uma lista de chat IDs, com confirmação. Ele entra num ADR próprio na Fase 3, que pode reavaliar a biblioteca.
- O autor precisa criar o bot no @BotFather, guardar o token em `secrets/` e informar o próprio chat ID.

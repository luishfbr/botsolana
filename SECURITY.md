# Política de segurança

Este repositório controla um bot de coleta e simulação. Ele foi encerrado como estudo antes da Fase 3 (ADR 0032), então não movimenta dinheiro real nem guarda chave de carteira. As regras abaixo continuam valendo para quem rodar o projeto. Segurança tem prioridade sobre velocidade de entrega.

## Reportando um problema

Este é um repositório privado de um único operador. Se você encontrou uma vulnerabilidade ou um segredo exposto:

1. **Não** abra uma issue pública nem descreva o problema num commit.
2. Use o recurso **Security → Report a vulnerability** do GitHub (advisory privado) ou fale diretamente com o mantenedor.

## Se um segredo vazar

Qualquer segredo que chegou a um commit, log, print ou mensagem é considerado comprometido, mesmo que o commit seja apagado.

1. **Revogar e trocar** o segredo imediatamente (token de API, token do Telegram, senha do banco ou do painel).
2. Se for a chave da carteira do bot: transferir o saldo para uma carteira nova e descartar a antiga.
3. Só depois, limpar o histórico do Git (`git filter-repo`) e forçar a atualização das branches afetadas.
4. Registrar o incidente em [`docs/incidentes/`](docs/incidentes/README.md).

## Regras permanentes

- Nenhuma chave privada no sistema nas Fases 0 a 2.
- Segredos só em arquivos dentro de `secrets/`, montados como Docker secrets. Nunca no código, no Git, em variáveis do `docker-compose.yml` ou em logs.
- Nenhuma porta de banco exposta. Painel só em `127.0.0.1`, acessado por VPN ou túnel.
- Carteira do bot exclusiva, com saldo limitado à banca.

As regras completas estão na seção 6 do `CLAUDE.md`.

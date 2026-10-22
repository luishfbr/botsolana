# Runbook — Papéis do banco

Cada serviço entra no banco com um papel próprio, com o mínimo de permissões (CLAUDE.md §6):

| Papel | Serviço | Pode |
| --- | --- | --- |
| `botsolana_owner` | migrações | Dono do schema; só o Alembic usa |
| `botsolana_collector` | `collector` | Gravar tokens, snapshots, lacunas, batimento, uso dos provedores e carteira de teste |
| `botsolana_dashboard` | `dashboard` | Só ler |
| `botsolana_screener` | `screener` | Ler tokens e snapshots; gravar avaliações e o próprio batimento (ADR 0012) |
| `botsolana_paper` | `paper` | Ler tokens, snapshots e avaliações; gravar posições, execuções, custos, eventos da banca e o próprio batimento; fechar posições (ADR 0024) |

Nenhum papel tem `DELETE`: o histórico nunca é apagado (RF1.4).

## Onde cada coisa é definida

- **Criação do papel e senha:** `docker/postgres/initdb.d/01-roles.sh`. Ele roda **uma única vez**, quando o volume do banco é criado.
- **Permissões por tabela:** nas migrações (`migrations/versions/`), aplicadas pelo serviço `migrate` a cada `docker compose up`.
- **Senhas:** `secrets/db_<serviço>_password`, geradas por `uv run python scripts/generate_secrets.py`.

## Adicionar um papel num banco que já existe

O `01-roles.sh` não roda de novo num volume existente, e o dono do schema não pode criar papéis. Por isso, um papel novo exige um passo manual único. Exemplo para o screener:

```bash
uv run python scripts/generate_secrets.py   # cria secrets/db_screener_password (não mexe nos que existem)
sh scripts/create_db_role.sh screener       # cria o papel no banco atual (o container db precisa estar no ar)
docker compose up migrate                   # aplica as permissões por tabela
```

Saída esperada do segundo comando: `Papel botsolana_screener criado.` Se ele rodar de novo, responde `já existe; nada mudou` e não altera nada, nem a senha.

O script lê a senha do arquivo e a manda para o `psql` pela entrada padrão, dentro do container. Ela nunca aparece na linha de comando, no log ou na tela. A senha de administração só existe no ambiente do `psql` enquanto o comando roda, dentro do container `db`.

## Trocar a senha de um papel

Não há script para isso ainda. Se uma senha vazar, trate como comprometida (CLAUDE.md §6): gere outra, aplique com `ALTER ROLE ... PASSWORD` como superusuário e recrie o serviço que usa o papel.

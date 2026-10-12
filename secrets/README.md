# secrets/

Arquivos de segredo locais, montados nos containers como Docker secrets em `/run/secrets/<nome>`.

**Nada nesta pasta é versionado**, exceto este README e o `.gitkeep`. Cada arquivo contém apenas o valor do segredo, sem quebra de linha no final.

Os segredos necessários em cada fase serão listados aqui conforme forem criados. Nas Fases 0 a 2 nunca existe chave privada de carteira.

## Segredos atuais

Gerados por `uv run python scripts/generate_secrets.py`:

| Arquivo | Usado por | Para quê |
| --- | --- | --- |
| `db_admin_password` | `db` | Superusuário `postgres` (só administração) |
| `db_owner_password` | migrações | Papel `botsolana_owner`, dono do schema |
| `db_collector_password` | `collector` | Papel `botsolana_collector` |
| `db_dashboard_password` | `dashboard` | Papel `botsolana_dashboard` (só leitura) |

As senhas do banco são lidas **só na criação do volume**. Se você trocar um arquivo depois, troque também a senha no Postgres (`ALTER ROLE ... PASSWORD`) ou recrie o volume.

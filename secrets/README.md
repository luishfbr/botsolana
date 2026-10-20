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

Criado à mão (não é gerado pelo script):

| Arquivo | Usado por | Para quê |
| --- | --- | --- |
| `helius_api_key` | `collector` | Chave da API da Helius (plano gratuito), para holders e autoridades (ADR 0006) |

Para criar: copie a chave do painel da Helius (dashboard.helius.dev → API Keys) e grave só o valor, sem quebra de linha:

```bash
printf '%s' 'SUA_CHAVE' > secrets/helius_api_key && chmod 600 secrets/helius_api_key
```

Se a chave vazar, revogue no painel da Helius e crie outra (ver SECURITY.md).

As senhas do banco são lidas **só na criação do volume**. Se você trocar um arquivo depois, troque também a senha no Postgres (`ALTER ROLE ... PASSWORD`) ou recrie o volume.

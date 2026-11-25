# secrets/

Arquivos de segredo locais, montados nos containers como Docker secrets em `/run/secrets/<nome>`.

**Nada nesta pasta é versionado**, exceto este README e o `.gitkeep`. Cada arquivo contém apenas o valor do segredo, sem quebra de linha no final.

Cada pessoa que roda o projeto gera os próprios segredos: eles nunca são copiados de outra máquina nem enviados junto com o código. O projeto foi encerrado antes da Fase 3 (ADR 0032), então nunca existe chave privada de carteira.

## Segredos atuais

Gerados por `uv run python scripts/generate_secrets.py`:

| Arquivo | Usado por | Para quê |
| --- | --- | --- |
| `db_admin_password` | `db` | Superusuário `postgres` (só administração) |
| `db_owner_password` | migrações | Papel `botsolana_owner`, dono do schema |
| `db_collector_password` | `collector` | Papel `botsolana_collector` |
| `db_dashboard_password` | `dashboard` | Papel `botsolana_dashboard` (só leitura) |
| `db_screener_password` | `screener` | Papel `botsolana_screener` (ADR 0012). Banco já existente: ver `docs/runbooks/papeis-do-banco.md` |
| `db_paper_password` | `paper` | Papel `botsolana_paper` (ADR 0024). Banco já existente: ver `docs/runbooks/papeis-do-banco.md` |

Criado à mão (não é gerado pelo script):

| Arquivo | Usado por | Para quê |
| --- | --- | --- |
| `helius_api_key` | `collector` | Chave da API da Helius (plano gratuito), para holders e autoridades (ADR 0006) |
| `dashboard_password_hash` | `dashboard` | Hash Argon2 da senha do painel (ADR 0008); nunca a senha em si |

Para criar: copie a chave do painel da Helius (dashboard.helius.dev → API Keys) e grave direto da área de transferência, para que ela não fique no histórico do terminal:

```bash
pbpaste > secrets/helius_api_key && chmod 600 secrets/helius_api_key   # macOS
xclip -o -selection clipboard > secrets/helius_api_key && chmod 600 secrets/helius_api_key   # Linux
```

```powershell
# Windows (PowerShell): grava sem quebra de linha e em UTF-8 sem BOM
[IO.File]::WriteAllText("$PWD\secrets\helius_api_key", (Get-Clipboard -Raw).Trim())
```

Ou crie o arquivo num editor, sem quebra de linha no final. Nunca cole a chave em chats, issues ou commits. Se isso acontecer, revogue e gere outra.

Para testar (gasta 1 crédito; a resposta esperada contém `"result":"ok"`; no Windows, rode no Git Bash ou no WSL):

```bash
curl -s "https://mainnet.helius-rpc.com/?api-key=$(cat secrets/helius_api_key)" \
  -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"getHealth"}'
```

Se a chave vazar, revogue no painel da Helius e crie outra (ver SECURITY.md).

As senhas do banco são lidas **só na criação do volume**. Se você trocar um arquivo depois, troque também a senha no Postgres (`ALTER ROLE ... PASSWORD`) ou recrie o volume.

## Senha do painel

Crie ou troque com o script abaixo. Ele pede a senha sem mostrar na tela, exige no mínimo 16 caracteres e grava só o hash Argon2:

```bash
uv run python scripts/set_dashboard_password.py
```

A senha em si não fica em lugar nenhum do sistema. Guarde-a num gerenciador de senhas. Se esquecer, rode o script de novo.

#!/bin/sh
# Cria o papel de um serviço novo num banco que JÁ EXISTE (ADR 0012).
#
# Uso:  sh scripts/create_db_role.sh screener|paper
#
# Num banco novo isto não é necessário: docker/postgres/initdb.d/01-roles.sh cria
# todos os papéis. Mas esse script só roda na criação do volume, e o dono do
# schema não pode criar papéis (NOCREATEROLE), então uma migração também não pode.
#
# - Cria `botsolana_<serviço>` com a senha de secrets/db_<serviço>_password, com
#   os mesmos atributos e acessos de base do 01-roles.sh. As permissões por
#   tabela vêm das migrações (rode `docker compose up migrate` depois).
# - Idempotente: se o papel já existe, não muda nada (nem a senha).
# - A senha vai pela entrada padrão do psql, dentro do container: nunca na linha de
#   comando, em variável de ambiente ou na tela.
# - Rode da raiz do repositório, com o container `db` no ar.
set -eu

service="${1:-}"
case "$service" in
    screener|paper) ;;
    *) echo "uso: sh scripts/create_db_role.sh screener|paper" >&2; exit 2 ;;
esac

role="botsolana_${service}"
secret="secrets/db_${service}_password"

if [ ! -s "$secret" ]; then
    echo "ERRO: $secret ausente ou vazio. Rode: uv run python scripts/generate_secrets.py" >&2
    exit 1
fi
# Senhas do generate_secrets.py são token_urlsafe: só [A-Za-z0-9_-]. Qualquer outro
# caractere é recusado, para a senha nunca precisar de escape dentro do SQL.
if LC_ALL=C grep -q '[^A-Za-z0-9_-]' "$secret"; then
    echo "ERRO: $secret tem caracteres fora de [A-Za-z0-9_-]; gere outra senha" >&2
    exit 1
fi

{
    printf "\\set ON_ERROR_STOP 1\n"
    printf "\\set role_pw '%s'\n" "$(cat "$secret")"
    cat <<SQL
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${role}') AS create_role \\gset
\\if :create_role
CREATE ROLE ${role} LOGIN PASSWORD :'role_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
\\echo 'Papel ${role} criado.'
\\else
\\echo 'Papel ${role} já existe; nada mudou.'
\\endif
\\unset role_pw
GRANT CONNECT ON DATABASE botsolana TO ${role};
GRANT USAGE ON SCHEMA botsolana TO ${role};
ALTER ROLE ${role} SET search_path = botsolana;
SQL
} | docker compose exec -T db sh -c \
    'PGPASSWORD="$(cat /run/secrets/db_admin_password)" psql -q -h 127.0.0.1 -U postgres -d botsolana'

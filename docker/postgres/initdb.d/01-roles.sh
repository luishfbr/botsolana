#!/bin/sh
# Executado UMA vez, na criação do volume do banco (docker-entrypoint-initdb.d).
#
# Cria um papel por serviço, com o mínimo de privilégios (CLAUDE.md §6):
#   postgres             superusuário, só para administração (nenhum serviço usa)
#   botsolana_owner      dono do schema; usado só pelas migrações (Alembic)
#   botsolana_collector  grava tokens, snapshots, lacunas, batimentos, uso dos
#                        provedores e a carteira de teste (grants nas migrações)
#   botsolana_dashboard  somente leitura
#   botsolana_screener   lê tokens e snapshots, grava avaliações (ADR 0012)
#   botsolana_paper      lê aprovações, grava posições e a banca simulada (ADR 0024)
#
# Banco que já existia antes de um papel novo: scripts/create_db_role.sh
# (docs/runbooks/papeis-do-banco.md).
#
# As senhas vêm dos Docker secrets e são lidas pelo próprio psql (\set com
# crase), para não aparecerem na linha de comando nem em variáveis de ambiente.
set -eu

for name in db_owner_password db_collector_password db_dashboard_password db_screener_password db_paper_password; do
    if [ ! -s "/run/secrets/$name" ]; then
        echo "ERRO: segredo '$name' ausente ou vazio em /run/secrets" >&2
        exit 1
    fi
done

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\set owner_pw `cat /run/secrets/db_owner_password`
\set collector_pw `cat /run/secrets/db_collector_password`
\set dashboard_pw `cat /run/secrets/db_dashboard_password`
\set screener_pw `cat /run/secrets/db_screener_password`
\set paper_pw `cat /run/secrets/db_paper_password`

-- Ninguém além dos papéis explícitos acessa o banco ou cria objetos.
REVOKE ALL ON DATABASE :"DBNAME" FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

CREATE ROLE botsolana_owner     LOGIN PASSWORD :'owner_pw'     NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE botsolana_collector LOGIN PASSWORD :'collector_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE botsolana_dashboard LOGIN PASSWORD :'dashboard_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE botsolana_screener  LOGIN PASSWORD :'screener_pw'  NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE botsolana_paper     LOGIN PASSWORD :'paper_pw'     NOSUPERUSER NOCREATEDB NOCREATEROLE;

\unset owner_pw
\unset collector_pw
\unset dashboard_pw
\unset screener_pw
\unset paper_pw

CREATE SCHEMA botsolana AUTHORIZATION botsolana_owner;

GRANT CONNECT ON DATABASE :"DBNAME" TO botsolana_owner, botsolana_collector, botsolana_dashboard, botsolana_screener, botsolana_paper;
GRANT USAGE ON SCHEMA botsolana TO botsolana_collector, botsolana_dashboard, botsolana_screener, botsolana_paper;

ALTER ROLE botsolana_owner     SET search_path = botsolana;
ALTER ROLE botsolana_collector SET search_path = botsolana;
ALTER ROLE botsolana_dashboard SET search_path = botsolana;
ALTER ROLE botsolana_screener  SET search_path = botsolana;
ALTER ROLE botsolana_paper     SET search_path = botsolana;

-- Tudo que o dono criar no schema fica legível pelo painel automaticamente.
-- Permissões de escrita são concedidas tabela a tabela, nas migrações.
ALTER DEFAULT PRIVILEGES FOR ROLE botsolana_owner IN SCHEMA botsolana
    GRANT SELECT ON TABLES TO botsolana_dashboard;
SQL

echo "Papéis do botsolana criados."

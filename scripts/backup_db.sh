#!/bin/sh
# Backup do banco com pg_dump (formato custom, comprimido) em backups/.
#
# Uso:  sh scripts/backup_db.sh
#
# - Roda da raiz do repositório, com o container `db` no ar. Não para nenhum
#   serviço: o pg_dump lê uma foto consistente sem bloquear as gravações.
# - A senha de administração só existe dentro do container, no ambiente do
#   pg_dump: nunca na linha de comando do host, em variável do compose ou na tela.
# - Grava primeiro em .partial e só renomeia depois de o pg_restore conseguir ler
#   o arquivo: um backup interrompido nunca parece completo.
# - Não apaga backups antigos. Restauração: docs/runbooks/backup.md.
set -eu

dir="backups"
mkdir -p "$dir"
name="botsolana-$(date -u +%Y%m%dT%H%M%SZ).dump"
partial="$dir/$name.partial"
trap 'rm -f "$partial"' EXIT

docker compose exec -T db sh -c \
    'PGPASSWORD="$(cat /run/secrets/db_admin_password)" pg_dump -h 127.0.0.1 -U postgres -d botsolana -Fc' \
    > "$partial"

# Confere o arquivo: o pg_restore do próprio container lista o conteúdo.
tables=$(docker compose exec -T db pg_restore --list < "$partial" | grep -c "TABLE DATA" || true)
if [ "$tables" -eq 0 ]; then
    echo "ERRO: backup sem dados de tabela; arquivo descartado" >&2
    exit 1
fi

mv "$partial" "$dir/$name"
trap - EXIT
echo "Backup: $dir/$name ($(du -h "$dir/$name" | cut -f1), $tables tabelas com dados)"

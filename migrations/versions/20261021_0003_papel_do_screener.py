"""papel do screener

Permissões do papel botsolana_screener (ADR 0012): lê tokens e snapshots, grava
avaliações em screener_results e o próprio batimento. Sem mudança de tabelas.

O papel é criado fora das migrações (01-roles.sh ou scripts/create_db_role.sh),
porque o dono do schema não pode criar papéis.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-21 18:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLE = "botsolana_screener"
# Mesmo padrão das anteriores: mínimo por serviço, nenhum DELETE, papel pode não existir.
GRANTS: dict[str, str] = {
    "tokens": "SELECT",
    "token_snapshots": "SELECT",
    "screener_results": "SELECT, INSERT",
    "service_heartbeats": "SELECT, INSERT, UPDATE",
}


def _if_role_exists(statement: str) -> None:
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') "  # noqa: S608 - só constantes deste arquivo
        f"THEN {statement}; END IF; END $$"
    )


def upgrade() -> None:
    for table, privileges in GRANTS.items():
        _if_role_exists(f"GRANT {privileges} ON botsolana.{table} TO {ROLE}")


def downgrade() -> None:
    for table, privileges in GRANTS.items():
        _if_role_exists(f"REVOKE {privileges} ON botsolana.{table} FROM {ROLE}")

"""papel do paper trading

Permissões do papel botsolana_paper (ADR 0024): lê tokens, snapshots e avaliações
do screener; grava posições, execuções, custos, eventos da banca e o próprio
batimento. Só fecha posições (UPDATE em trades). Sem mudança de tabelas.

O papel é criado fora das migrações (01-roles.sh ou scripts/create_db_role.sh),
porque o dono do schema não pode criar papéis.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-22 22:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLE = "botsolana_paper"
# Mesmo padrão das anteriores: mínimo por serviço, nenhum DELETE, papel pode não existir.
GRANTS: dict[str, str] = {
    "tokens": "SELECT",
    "token_snapshots": "SELECT",
    "screener_results": "SELECT",
    "trades": "SELECT, INSERT, UPDATE",
    "trade_fills": "SELECT, INSERT",
    "trade_costs": "SELECT, INSERT",
    "bankroll_events": "SELECT, INSERT",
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

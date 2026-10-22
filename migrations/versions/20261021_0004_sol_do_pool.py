"""sol do pool

Coluna pool_sol em token_snapshots (ADR 0016): SOL de fato no pool, o lado
cotado do par. A liquidez do DexScreener soma o próprio token ao preço do
pool e não serve de filtro: token morto continua com ~18 SOL.

Os papéis já têm permissão na tabela inteira; nada muda nos GRANTs.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-21 19:30:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "token_snapshots",
        sa.Column(
            "pool_sol",
            sa.Numeric(precision=30, scale=9),
            nullable=True,
            comment="SOL no pool: lado cotado do par (RF2.3; ADR 0016)",
        ),
        schema="botsolana",
    )
    op.create_check_constraint(
        op.f("ck_token_snapshots_pool_sol_non_negative"),
        "token_snapshots",
        "pool_sol IS NULL OR pool_sol >= 0",
        schema="botsolana",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_token_snapshots_pool_sol_non_negative"), "token_snapshots", schema="botsolana"
    )
    op.drop_column("token_snapshots", "pool_sol", schema="botsolana")

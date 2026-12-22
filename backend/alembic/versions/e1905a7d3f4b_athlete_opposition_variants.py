"""athlete opposition variants

Revision ID: e1905a7d3f4b
Revises: a3a874392e03
Create Date: 2026-12-22 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e1905a7d3f4b"
down_revision: Union[str, None] = "a3a874392e03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]


def upgrade() -> None:
    op.create_table(
        "athlete_opposition_variants",
        sa.Column("identity_hash", sa.String(length=64), nullable=False),
        sa.Column("opposition_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["opposition_id"], ["athlete_oppositions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("identity_hash"),
    )
    op.create_index(
        op.f("ix_athlete_opposition_variants_opposition_id"), "athlete_opposition_variants", ["opposition_id"]
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_athlete_opposition_variants_opposition_id"), table_name="athlete_opposition_variants"
    )
    op.drop_table("athlete_opposition_variants")

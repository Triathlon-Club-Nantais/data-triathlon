"""season goal calendar race id

Revision ID: 7cbce16ff77c
Revises: c2115a7e9d04
Create Date: 2026-12-25 18:15:58.745727
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7cbce16ff77c'
down_revision: Union[str, None] = 'c2115a7e9d04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]


def upgrade() -> None:
    with op.batch_alter_table('season_goals', schema=None) as batch_op:
        batch_op.add_column(sa.Column('calendar_race_id', sa.String(length=200), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('season_goals', schema=None) as batch_op:
        batch_op.drop_column('calendar_race_id')

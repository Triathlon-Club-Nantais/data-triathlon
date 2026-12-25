"""season goal shared with club

Revision ID: 9a41d0c7be52
Revises: 1f8c49946a4f
Create Date: 2026-12-25 21:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9a41d0c7be52'
down_revision: Union[str, None] = '1f8c49946a4f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]


def upgrade() -> None:
    with op.batch_alter_table('season_goals', schema=None) as batch_op:
        batch_op.add_column(sa.Column('shared_with_club', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('season_goals', schema=None) as batch_op:
        batch_op.drop_column('shared_with_club')

"""distance_km

Le reclassement des `event_type` joué ici en juin 2026 est retiré : toutes les bases l'ont passé (#1943).

Revision ID: e734b8c5c962
Revises: e4211f35a275
Create Date: 2026-06-11 20:39:42.245319
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e734b8c5c962"
down_revision: str | None = "e4211f35a275"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]


def upgrade() -> None:
    op.add_column("courses", sa.Column("distance_km", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("courses", "distance_km")

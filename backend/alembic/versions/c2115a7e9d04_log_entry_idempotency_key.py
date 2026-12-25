"""idempotency key of a youth log entry (#2115)

Revision ID: c2115a7e9d04
Revises: b1898c4d2a7f
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c2115a7e9d04"
down_revision: Union[str, None] = "b1898c4d2a7f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]


def upgrade() -> None:
    op.add_column("profile_log_entries", sa.Column("idempotency_key", sa.String(36), nullable=True))
    op.create_index(
        "uq_profile_log_entries_idempotency_key",
        "profile_log_entries",
        ["profile_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_profile_log_entries_idempotency_key", table_name="profile_log_entries")
    with op.batch_alter_table("profile_log_entries") as batch_op:
        batch_op.drop_column("idempotency_key")

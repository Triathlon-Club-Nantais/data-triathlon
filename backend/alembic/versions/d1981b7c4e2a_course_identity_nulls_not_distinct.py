"""undated courses are identical in uq_course_identity (#1981)

Revision ID: d1981b7c4e2a
Revises: a3a874392e03
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d1981b7c4e2a"
down_revision: Union[str, None] = "a3a874392e03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]

_COLUMNS = ["name", "event_date", "event_type", "is_relay"]

_DUPLICATES = sa.text(
    "SELECT array_agg(id ORDER BY id) FROM courses WHERE event_date IS NULL "
    "GROUP BY name, event_type, is_relay HAVING count(*) > 1"
)


def _replace_constraint(*, nulls_not_distinct: bool) -> None:
    op.drop_constraint("uq_course_identity", "courses", type_="unique")
    op.create_unique_constraint(
        "uq_course_identity", "courses", _COLUMNS, postgresql_nulls_not_distinct=nulls_not_distinct
    )


def upgrade() -> None:
    # SQLite n'a pas `NULLS NOT DISTINCT` : rien à changer.
    if op.get_bind().dialect.name != "postgresql":
        return
    duplicates = op.get_bind().execute(_DUPLICATES).scalars().all()
    if duplicates:
        raise RuntimeError(
            "Migration refusée : des épreuves sans date sont en double (identifiants : "
            f"{'; '.join(str(ids) for ids in duplicates)}). Fusionnez-les ou datez-les, "
            "puis relancez. Rien n'a été modifié."
        )
    _replace_constraint(nulls_not_distinct=True)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _replace_constraint(nulls_not_distinct=False)

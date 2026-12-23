"""published identity of courses corrected by an admin (#1898)

Revision ID: b1898c4d2a7f
Revises: d1981b7c4e2a
Create Date: 2026-12-23
"""
import logging
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b1898c4d2a7f"
down_revision: Union[str, None] = "d1981b7c4e2a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]

logger = logging.getLogger("alembic.runtime.migration")

_FIELDS = ("name", "event_date", "event_type", "is_relay")

_courses = sa.table(
    "courses",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("event_date", sa.Date),
    sa.column("event_type", sa.String),
    sa.column("is_relay", sa.Boolean),
)
_sources = sa.table("course_sources", sa.column("course_id", sa.Integer), sa.column("url", sa.String))
_log = sa.table(
    "admin_action_log",
    sa.column("id", sa.Integer),
    sa.column("action", sa.String),
    sa.column("entity_type", sa.String),
    sa.column("entity_id", sa.Integer),
    sa.column("payload", sa.JSON),
)


def upgrade() -> None:
    table = op.create_table(
        "course_published_identities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=True),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("is_relay", sa.Boolean(), nullable=False),
        sa.Column("corrected_fields", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "url", "name", "event_date", "event_type", "is_relay",
            name="uq_course_published_identity",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        "ix_course_published_identities_course_id", "course_published_identities", ["course_id"]
    )
    op.create_index("ix_course_published_identities_name", "course_published_identities", ["name"])
    created_at = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = [row | {"created_at": created_at} for row in _from_log(op.get_bind())]
    if rows:
        op.bulk_insert(table, rows)
    logger.info("Published identities recovered from the admin log: %d", len(rows))


def _from_log(bind) -> list[dict]:
    """Reprise des corrections `course.update` encore au journal (purgé à 12 mois).

    Une entrée illisible ou une épreuve supprimée est passée : la migration tourne
    au démarrage de la production et ne doit pas le bloquer.
    """
    published: dict[int, dict] = {}
    query = (
        sa.select(_log.c.entity_id, _log.c.payload)
        .where(_log.c.action == "course.update", _log.c.entity_type == "course")
        .order_by(_log.c.id)
    )
    for course_id, payload in bind.execute(query):
        try:
            before, after = payload["before"], payload["after"]
            changed = {field: before[field] for field in _FIELDS if before[field] != after[field]}
            if changed.get("event_date"):
                changed["event_date"] = date.fromisoformat(changed["event_date"])
        except (KeyError, TypeError, ValueError):
            logger.warning("Unreadable course.update entry for course %s", course_id)
            continue
        # La première valeur vue d'un champ est la plus proche de celle publiée.
        published[course_id] = changed | published.get(course_id, {})

    claims: defaultdict[tuple, list[dict]] = defaultdict(list)
    for course in bind.execute(sa.select(_courses)).mappings():
        first = published.get(course["id"])
        if not first:
            continue
        corrected = sorted(field for field, value in first.items() if value != course[field])
        if not corrected:
            continue
        identity = {field: first.get(field, course[field]) for field in _FIELDS}
        urls = bind.execute(sa.select(_sources.c.url).where(_sources.c.course_id == course["id"]))
        for url in set(urls.scalars()):
            row = {"course_id": course["id"], "url": url, "corrected_fields": corrected, **identity}
            claims[(url, *identity.values())].append(row)
    # Deux épreuves qui revendiquent la même identité : aucune n'est devinée.
    return [rows[0] for rows in claims.values() if len(rows) == 1]


def downgrade() -> None:
    op.drop_table("course_published_identities")

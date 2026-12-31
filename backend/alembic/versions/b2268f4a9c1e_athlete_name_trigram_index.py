"""index trigramme sur le nom et le prénom des athlètes (#2268)

Revision ID: b2268f4a9c1e
Revises: 9a41d0c7be52
Create Date: 2026-12-31 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b2268f4a9c1e"
down_revision: Union[str, None] = "9a41d0c7be52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Contrat lu par réflexion par Alembic (cf. `script.py.mako`), jamais référencé ici.
__all__ = ["revision", "down_revision", "branch_labels", "depends_on", "upgrade", "downgrade"]

# `unaccent` n'est que STABLE, donc refusée dans un index. PL/pgSQL et non SQL : une
# fonction SQL non inlinable coûte bien plus par ligne sur un parcours complet. Le
# schéma de l'extension (`extensions` sur Supabase) est lu en base et écrit en dur,
# PostgreSQL 17 construisant les index sous un `search_path` restreint.
_CREATE_F_UNACCENT = """
DO $do$
DECLARE target text;
BEGIN
    SELECT quote_ident(nspname) INTO target FROM pg_extension e
    JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'unaccent';
    EXECUTE 'CREATE OR REPLACE FUNCTION f_unaccent(text) RETURNS text '
        || 'LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE AS $f$ BEGIN RETURN '
        || target || '.unaccent(''' || target || '.unaccent''::regdictionary, $1); END $f$';
END $do$
"""


def upgrade() -> None:
    # SQLite n'a pas d'index trigramme : `f_unaccent` y est une fonction applicative
    # enregistrée à la connexion (`core/database.py`).
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(_CREATE_F_UNACCENT)
    # Bloque les écritures sur `athletes`, pas les lectures, le temps de la construction.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_athletes_name_trgm ON athletes USING gin "
        "(f_unaccent(lower(nom)) gin_trgm_ops, f_unaccent(lower(prenom)) gin_trgm_ops)"
    )
    # Les statistiques d'une expression n'existent qu'après un ANALYZE ; sans elles
    # le planificateur estime le filtre au jugé jusqu'au prochain autovacuum.
    op.execute("ANALYZE athletes")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_athletes_name_trgm")
    op.execute("DROP FUNCTION IF EXISTS f_unaccent(text)")

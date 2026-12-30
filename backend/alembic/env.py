"""Environnement Alembic — branché sur Settings et Base.metadata de l'application."""
import gc
import importlib
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, make_url, pool

from app.core.config import get_settings
from app.core.database import POSTGRES_CONNECT_TIMEOUT_SECONDS, Base

config = context.config

# Chargement pour l'effet de bord seul : le package `app.models` enregistre toutes
# les tables sur `Base.metadata`, dont `--autogenerate` et `check` se servent pour
# comparer le modèle au schéma en base. `alembic upgrade`, joué à chaque démarrage
# du service, ne compare rien et s'en passe (#2132). Tout autre appel, y compris
# par `alembic.command` (sans `cmd_opts`), les charge. `import_module` : aucun
# symbole n'est utilisé ici, ce qu'un `import app.models` ferait signaler.
_command = getattr(config.cmd_opts, "cmd", None)
if not _command or _command[0].__name__ != "upgrade":
    importlib.import_module("app.models")

config.set_main_option("sqlalchemy.url", get_settings().database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# PostgreSQL réécrit l'expression de ces index dans son catalogue (casts, `TRIM(BOTH
# FROM ...)`) : la comparaison textuelle d'Alembic ne converge jamais (#1023).
# PostgreSQL relit `last_name_key || first_name_key` avec des casts `::text` qu'Alembic ne
# sait pas dépouiller symétriquement : comparés, ces index paraîtraient toujours à recréer.
_UNCOMPARABLE_EXPRESSION_INDEXES = {
    "ix_participations_club_normalized",
    "ix_athletes_identity_last_first",
    "ix_athletes_identity_first_last",
}
# Déclarés au modèle avec `ddl_if(dialect="postgresql")` : absents ailleurs, à dessein.
_POSTGRESQL_ONLY_INDEXES = {"ix_courses_name_trgm"}
_IS_POSTGRESQL = make_url(get_settings().database_url).get_backend_name() == "postgresql"


def include_object(object_, name, type_, reflected, compare_to) -> bool:
    if type_ != "index":
        return True
    if name in _UNCOMPARABLE_EXPRESSION_INDEXES:
        return False
    return _IS_POSTGRESQL or name not in _POSTGRESQL_ONLY_INDEXES


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,  # nécessaire pour ALTER sous SQLite
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        # Les valeurs liées portent des noms d'athlètes : jamais dans un journal.
        hide_parameters=True,
        connect_args={"connect_timeout": POSTGRES_CONNECT_TIMEOUT_SECONDS}
        if _IS_POSTGRESQL
        else {},
    )
    with connectable.connect() as connection:
        if _IS_POSTGRESQL:
            # Sans borne, un `ALTER TABLE` attend derrière une longue transaction et
            # toutes les lectures de la table attendent derrière lui (#1983).
            connection.exec_driver_sql("SET lock_timeout = '5s'")
            # La limite par défaut du rôle (Supabase) couperait une reprise de données.
            connection.exec_driver_sql("SET statement_timeout = 0")
            # Sans ce commit, Alembic prendrait la transaction ouverte pour celle de
            # l'appelant et ne validerait pas les migrations.
            connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

# `alembic upgrade` exits right after: frozen objects spare it a full collection of
# everything it imported, on the way out (#2132). Never in a process that lives on.
if _command and _command[0].__name__ == "upgrade":
    gc.freeze()

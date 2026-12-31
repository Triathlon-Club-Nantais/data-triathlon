"""
Engine et session SQLAlchemy.

La création des tables est gérée par Alembic (plus de `create_all()` au démarrage).
"""
import contextlib
import sqlite3
from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import sql_observability
from app.core.config import get_settings
from app.core.text import deaccent

settings = get_settings()

# libpq attend 130 s par défaut, de quoi remplir le pool quand la base ne répond plus.
POSTGRES_CONNECT_TIMEOUT_SECONDS = 5
# Par instruction, pas par requête HTTP ni par transaction.
WEB_STATEMENT_TIMEOUT = "60s"


def _unicode_lower(value: str | None) -> str | None:
    return value.lower() if value is not None else None


def _unicode_upper(value: str | None) -> str | None:
    return value.upper() if value is not None else None


@event.listens_for(Engine, "connect")
def _register_sqlite_unicode_case(dbapi_connection, _connection_record) -> None:
    """Rend `lower()`/`upper()` sensibles aux accents sur SQLite (dev et tests).

    SQLite ne les applique qu'à l'ASCII : `lower('LEMÉE')` renvoie `'lemÉe'`.
    `get_by_identity` comparait donc cette valeur à `'lemée'` calculé en Python,
    ne retrouvait jamais un athlète au nom accentué et le recréait à chaque
    import. PostgreSQL (prod) est déjà Unicode-aware et n'est pas concerné :
    ce listener ne s'applique qu'aux connexions SQLite.
    """
    if isinstance(dbapi_connection, sqlite3.Connection):
        dbapi_connection.create_function("lower", 1, _unicode_lower, deterministic=True)
        dbapi_connection.create_function("upper", 1, _unicode_upper, deterministic=True)
        # `unaccent` est une **extension** côté PostgreSQL, une fonction
        # applicative ici : même nom des deux côtés pour que la requête de
        # recherche soit unique (#163). Attention, `lower()` Unicode-aware et
        # déaccentuation sont deux choses distinctes — `lower('LEMÉE')` rend
        # `lemée`, jamais `lemee`.
        dbapi_connection.create_function("unaccent", 1, deaccent, deterministic=True)
        dbapi_connection.create_function("f_unaccent", 1, deaccent, deterministic=True)
        # Dev multi-onglets : sans WAL, une lecture longue (le dashboard) bloque
        # tout `commit()` concurrent — le callback SSO échouait en
        # « database is locked ». WAL laisse lecteurs et écrivain cohabiter, et
        # le busy_timeout couvre le reste. Sans effet sur PostgreSQL (prod).
        dbapi_connection.execute("PRAGMA journal_mode=WAL")
        dbapi_connection.execute("PRAGMA busy_timeout=15000")

def _create_engine(settings) -> Engine:
    """Isolé pour être testable avec des `Settings` arbitraires (#585).

    Une SQLite **en mémoire** prend `StaticPool` : SQLAlchemy y choisirait
    `SingletonThreadPool`, qui refuse le dimensionnement (`TypeError` dès
    l'import du module), et chaque connexion d'un autre pool verrait sa propre
    base vide (#1069).
    """
    url = make_url(settings.database_url)
    if url.get_backend_name() == "sqlite" and url.database in (None, "", ":memory:"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False}
        if settings.is_sqlite
        else {"connect_timeout": POSTGRES_CONNECT_TIMEOUT_SECONDS},
        # Les valeurs liées portent des noms d'athlètes : jamais dans un journal.
        hide_parameters=True,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
    )
    if url.get_backend_name() == "sqlite":
        _begin_before_savepoint(engine)
    return engine


def _begin_before_savepoint(engine: Engine) -> None:
    """pysqlite n'ouvre la transaction qu'à la première écriture par DML : un
    SAVEPOINT posé avant vaut alors `COMMIT` à sa libération, et `rollback()`
    n'annule plus rien.

    Le `BEGIN` n'est posé qu'à cet endroit : l'ouvrir à chaque transaction fige la
    lecture avant un long scrape, et l'écriture qui suit échoue en
    « database is locked » si un autre a écrit entre-temps (#1898).
    """

    @event.listens_for(engine, "savepoint")
    def _begin(connection, _name):
        if not connection.connection.dbapi_connection.in_transaction:
            connection.exec_driver_sql("BEGIN")


def bound_statement_duration(engine: Engine, timeout: str = WEB_STATEMENT_TIMEOUT) -> None:
    """Fait interrompre par PostgreSQL toute instruction plus longue que `timeout`.

    Posé par l'API seule : la CLI de batch garde la limite du serveur. Un `SET`
    après connexion, et non le paramètre de démarrage `options`, qu'un pooler
    peut refuser ; il tient pour la session, donc en pooler de mode session.
    """
    if engine.dialect.name != "postgresql":
        return

    @event.listens_for(engine, "connect")
    def _set_statement_timeout(dbapi_connection, _connection_record) -> None:
        dbapi_connection.execute(f"SET statement_timeout = '{timeout}'")
        dbapi_connection.commit()


engine = _create_engine(settings)

# Observabilité SQL (#89) : seuil de lenteur toujours actif, bilan agrégé
# activable. Les deux réglages à zéro/False → aucun listener posé.
sql_observability.install(
    engine,
    slow_query_ms=settings.sql_slow_query_ms,
    collect_stats=settings.sql_query_stats,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Dépendance FastAPI : fournit une session, la ferme en fin de requête."""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ping(db: Session) -> None:
    """Lève si la base est injoignable (sonde `/health`)."""
    db.execute(text("SELECT 1"))


@contextlib.contextmanager
def session_scope() -> Iterator[Session]:
    """Ouvre une Session hors requête HTTP (CLI, scripts) et la ferme à la sortie."""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()

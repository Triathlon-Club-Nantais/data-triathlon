"""Dimensionnement du pool de connexions de l'engine (#585)."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import _create_engine


def test_engine_reprend_le_dimensionnement_des_reglages(tmp_path):
    """`pool_size`/`max_overflow`/`pool_timeout` viennent de `Settings`, pas des
    défauts muets de SQLAlchemy — condition pour pouvoir les aligner un jour sur
    le plafond réel de la base (#585)."""
    db_path = tmp_path / "pool_check.db"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        db_pool_size=7,
        db_max_overflow=3,
        db_pool_timeout_seconds=12,
    )

    engine = _create_engine(settings)
    with engine.connect():
        pass

    assert engine.pool.size() == 7
    assert engine.pool._max_overflow == 3
    assert engine.pool._timeout == 12


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:"])
def test_an_in_memory_sqlite_engine_builds_and_shares_one_database(url):
    """`SingletonThreadPool` refused the pool sizing arguments (#1069)."""
    engine = _create_engine(Settings(database_url=url))

    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (x INTEGER)"))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM t")).scalar() == 0


def test_a_rollback_undoes_a_savepoint_taken_as_first_write_on_dev_sqlite(tmp_path):
    """pysqlite alone would commit on releasing that SAVEPOINT."""
    engine = _create_engine(Settings(database_url=f"sqlite:///{tmp_path / 'dev.db'}"))
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (x INTEGER)")
    with Session(engine) as session:
        with session.begin_nested():
            session.execute(text("INSERT INTO t VALUES (1)"))
        session.rollback()
        assert session.execute(text("SELECT count(*) FROM t")).scalar() == 0
    engine.dispose()


def test_a_write_after_a_long_read_is_not_locked_out_on_dev_sqlite(tmp_path):
    """An admin rescrape reads, scrapes for long, then writes."""
    engine = _create_engine(Settings(database_url=f"sqlite:///{tmp_path / 'dev.db'}"))
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (x INTEGER)")
    with Session(engine) as scraping, Session(engine) as other:
        scraping.execute(text("SELECT count(*) FROM t"))
        other.execute(text("INSERT INTO t VALUES (1)"))
        other.commit()
        with scraping.begin_nested():
            scraping.execute(text("INSERT INTO t VALUES (2)"))
        scraping.commit()
        assert scraping.execute(text("SELECT count(*) FROM t")).scalar() == 2
    engine.dispose()

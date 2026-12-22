"""PostgreSQL time limits (#1983), run by the `backend-postgres` CI job."""
import threading

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings


@pytest.fixture
def url(db_session):
    if db_session.get_bind().dialect.name != "postgresql":
        pytest.skip("PostgreSQL only")
    return db_session.get_bind().url.render_as_string(hide_password=False)


def test_a_migration_gives_up_on_a_held_lock(url, db_session, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    holder = db_session.get_bind().connect()
    try:
        with db_session.get_bind().begin() as connection:
            connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        holder.exec_driver_sql("LOCK TABLE alembic_version IN ACCESS EXCLUSIVE MODE")
        # Safety net: without a lock timeout the upgrade would hang forever.
        release = threading.Timer(20, holder.rollback)
        release.start()
        try:
            with pytest.raises(OperationalError, match="lock timeout"):
                command.upgrade(Config("alembic.ini"), "head")
        finally:
            release.cancel()
    finally:
        holder.close()
        with db_session.get_bind().begin() as connection:
            connection.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
        get_settings.cache_clear()

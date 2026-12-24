"""Aides communes aux tests de la CLI de batch.

`session_scope` est importé **par valeur** dans chaque module de commande
(`from app.core.database import session_scope`) : chaque module en tient donc sa
propre liaison, et brancher la base de test suppose de patcher le module visé,
pas la source. C'est pourquoi la fixture prend le module en argument — recopiée
à l'identique dans trois modules jusqu'à #590.
"""
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401 (enregistre toutes les tables sur Base.metadata)
from app.core.database import Base
from tests.conftest import enforce_foreign_keys


@pytest.fixture
def brancher_session(monkeypatch, db_session):
    """Fait rendre la session de test au `session_scope` du module de commande."""

    def _brancher(module) -> None:
        @contextmanager
        def _session():
            yield db_session

        monkeypatch.setattr(module, "session_scope", _session)

    return _brancher


@pytest.fixture
def base_fichier(monkeypatch, tmp_path):
    """Une vraie base et une session neuve par `session_scope` : ce que la commande
    n'a pas commité, une autre session ne le voit pas."""
    engine = create_engine(f"sqlite:///{tmp_path}/cli.db")
    # Sans ce contournement pysqlite, un SAVEPOINT relâché commiterait de
    # lui-même, ce que PostgreSQL ne fait pas.
    event.listen(engine, "connect", lambda connection, _: setattr(connection, "isolation_level", None))
    event.listen(engine, "begin", lambda connection: connection.exec_driver_sql("BEGIN"))
    enforce_foreign_keys(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def _brancher(module) -> sessionmaker:
        monkeypatch.setattr(module, "session_scope", factory)
        return factory

    yield _brancher
    engine.dispose()

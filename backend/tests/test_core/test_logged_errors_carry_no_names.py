"""Batch logs are public: a database error must not print the row's values."""
import io
import logging
import os
import sys

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core import logging as app_logging
from app.core.config import Settings
from app.core.database import _create_engine
from app.core.logging import _RedactingFormatter, redact


def _formatted(message: str) -> str:
    try:
        raise RuntimeError(message)
    except RuntimeError:
        return _RedactingFormatter().format(
            logging.LogRecord("x", logging.ERROR, "", 0, "rollback", None, sys.exc_info())
        )


def test_a_statement_error_hides_its_parameters(tmp_path):
    engine = _create_engine(Settings(database_url=f"sqlite:///{tmp_path / 'x.db'}"))

    with engine.connect() as connection, pytest.raises(OperationalError) as raised:
        connection.execute(text("INSERT INTO missing VALUES (:nom)"), {"nom": "LEMÉE"})

    assert "LEMÉE" not in str(raised.value)


def test_a_logged_postgresql_detail_hides_the_row():
    output = _formatted("duplicate key\nDETAIL:  Key (nom)=(LEMÉE) already exists.\nHINT: none")

    assert "LEMÉE" not in output
    assert "duplicate key" in output and "HINT: none" in output


def test_a_logged_deadlock_keeps_its_detail():
    assert "Process 12 waits" in _formatted("deadlock detected\nDETAIL:  Process 12 waits for ShareLock")


#: Kept in a variable: a traceback quotes the source lines, literals included.
_NAME = "LEMÉE"


def _violate_uniqueness(url: str) -> Exception:
    """A real violation: PostgreSQL under `TEST_POSTGRES_URL`, SQLite otherwise."""
    engine = _create_engine(Settings(database_url=url))
    insert = text("INSERT INTO dup (nom) VALUES (:nom)")
    try:
        with engine.connect() as connection, pytest.raises(IntegrityError) as raised:
            connection.execute(text("CREATE TEMPORARY TABLE dup (nom text UNIQUE)"))
            connection.execute(insert, {"nom": _NAME})
            connection.execute(insert, {"nom": _NAME})
    finally:
        engine.dispose()
    return raised.value


@pytest.fixture
def violation(tmp_path):
    return _violate_uniqueness(os.environ.get("TEST_POSTGRES_URL") or f"sqlite:///{tmp_path / 'dup.db'}")


def test_a_unique_violation_logged_as_a_message_hides_the_row(violation):
    record = logging.LogRecord("x", logging.WARNING, "", 0, "Échec : %s", (violation,), None)

    assert "LEMÉE" not in _RedactingFormatter().format(record)
    assert "LEMÉE" not in redact(str(violation))


def test_uvicorn_handlers_redact_and_keep_their_format(monkeypatch, violation):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("uvicorn| %(message)s"))
    uvicorn_logger, root = logging.getLogger("uvicorn"), logging.getLogger()
    monkeypatch.setattr(uvicorn_logger, "handlers", [handler])
    monkeypatch.setattr(uvicorn_logger, "propagate", False)
    monkeypatch.setattr(root, "handlers", list(root.handlers))
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr(app_logging._state, "configured", False)

    app_logging.setup_logging(stream=io.StringIO())
    logging.getLogger("uvicorn.error").error(
        "Exception in ASGI application\nDETAIL:  Key (nom)=(LEMÉE) already exists.", exc_info=violation
    )

    assert stream.getvalue().startswith("uvicorn| Exception")
    assert "LEMÉE" not in stream.getvalue()

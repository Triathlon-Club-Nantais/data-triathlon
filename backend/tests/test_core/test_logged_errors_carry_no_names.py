"""Batch logs are public: a database error must not print the row's values."""
import logging
import sys

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.database import _create_engine
from app.core.logging import _RedactingFormatter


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

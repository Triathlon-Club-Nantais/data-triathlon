"""Batch logs are public: a database error must not print the row's values."""
import io
import logging
import os
import sys

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from uvicorn.logging import AccessFormatter

from app import cli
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


def test_a_detail_spread_over_lines_is_hidden_and_the_rest_of_the_trace_kept():
    for terminator in ("HINT:  none", "CONTEXT:  line 1", "[SQL: INSERT]", "(Background on this error at: x)", ""):
        text_ = f"duplicate key\nDETAIL:  Failing row contains (1, Jean\nSECRET).\n{terminator}\nTraceback (most recent call last):"

        output = redact(text_)

        assert "SECRET" not in output and "Traceback" in output and terminator in output
    assert "SECRET" not in redact("DETAIL:  Failing row contains (Jean\nSECRET).")


def test_a_command_that_fails_on_the_database_exits_1_without_the_row(monkeypatch, capsys, caplog):
    def _fail():
        raise SQLAlchemyError(f"duplicate key\nDETAIL:  Key (nom)=({_NAME}) already exists.")

    monkeypatch.setattr(cli, "load_counter_scope", lambda: None)
    monkeypatch.setattr(cli, "app", _fail)

    with pytest.raises(SystemExit) as raised:
        cli.run()

    assert raised.value.code == 1
    assert capsys.readouterr().out == ""
    assert _NAME not in _RedactingFormatter().format(caplog.records[-1])


def test_the_access_log_drops_the_query_string(monkeypatch):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter('%(client_addr)s "%(request_line)s" %(status_code)s', use_colors=False))
    access, root = logging.getLogger("uvicorn.access"), logging.getLogger()
    for name, value in (("handlers", [handler]), ("filters", []), ("propagate", False), ("level", logging.INFO), ("disabled", False)):
        monkeypatch.setattr(access, name, value)
    monkeypatch.setattr(root, "handlers", list(root.handlers))
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr(app_logging._state, "configured", False)

    app_logging.setup_logging(stream=io.StringIO())
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/v1/athletes?name=Zorglub", "1.1", 200)

    assert stream.getvalue() == '127.0.0.1:1 "GET /api/v1/athletes HTTP/1.1" 200 OK\n'


@pytest.mark.parametrize("args", [(), ("a",), ({"a": 1},), ("a", "b", None, "d", 200)])
def test_the_access_filter_accepts_any_record_shape(args):
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "m", args, None)
    before = record.args

    assert app_logging._drop_query_string(record) is True
    assert record.args == before

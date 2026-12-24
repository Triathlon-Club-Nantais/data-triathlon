"""Un interblocage ou une attente de verrou expirée invite à réessayer, jamais un 500."""
import psycopg.errors
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.main import create_app


def _client(error):
    app = create_app()

    @app.get("/boom")
    def boom():
        raise OperationalError("UPDATE courses", {}, error)

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("error", [psycopg.errors.DeadlockDetected, psycopg.errors.LockNotAvailable])
def test_a_lock_conflict_answers_409_and_asks_to_retry(error):
    response = _client(error()).get("/boom")

    assert response.status_code == 409
    assert "Réessayez" in response.json()["detail"]
    assert response.json()["code"] == "lock_conflict"


def test_another_database_failure_stays_a_500():
    assert _client(psycopg.errors.DiskFull()).get("/boom").status_code == 500

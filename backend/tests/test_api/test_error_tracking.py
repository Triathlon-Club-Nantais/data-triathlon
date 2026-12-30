"""#1932 : une exception non gérée part à PostHog sans donnée, et la réponse 500 ne change pas."""
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from posthog import Posthog
from starlette.requests import ClientDisconnect

from app.core import analytics
from app.main import create_app

SECRET = "jean.dupont@exemple.fr"


@pytest.fixture
def posthog(monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(analytics, "posthog_client", fake)
    return fake


@pytest.fixture
def crashing_client():
    app = create_app()

    @app.post("/boom")
    def boom(body: dict):
        try:
            raise KeyError(body["email"])
        except KeyError as exc:
            raise ValueError(f"INSERT failed, parameters: {body['email']}") from exc

    @app.post("/gone")
    def gone():
        raise ClientDisconnect()

    return TestClient(app, raise_server_exceptions=False)


def test_unhandled_exception_is_sent_without_any_value(crashing_client, posthog):
    response = crashing_client.post("/boom", json={"email": SECRET})

    assert (response.status_code, response.text) == (500, "Internal Server Error")
    (sent,), kwargs = posthog.capture_exception.call_args
    assert type(sent).__name__ == "ValueError"
    assert str(sent) == ""
    assert sent.__cause__ is None and sent.__context__ is None
    assert sent.__traceback__ is not None
    assert kwargs == {
        "distinct_id": analytics.ANONYMOUS_DISTINCT_ID,
        "properties": {"$process_person_profile": False},
    }


def test_nothing_personal_reaches_the_sdk_payload(crashing_client, monkeypatch):
    sent: list[dict] = []
    client = Posthog(
        project_api_key="phc_fake", host="http://127.0.0.1:9",
        before_send=lambda event: sent.append(event),
    )
    monkeypatch.setattr(analytics, "posthog_client", client)
    try:
        crashing_client.post("/boom", json={"email": SECRET})
    finally:
        client.shutdown()

    assert [event["event"] for event in sent] == ["$exception"]
    assert SECRET not in json.dumps(sent, default=str)


def test_posthog_failure_does_not_replace_the_original_exception(crashing_client, posthog):
    posthog.capture_exception.side_effect = RuntimeError("PostHog down")
    raising = TestClient(crashing_client.app, raise_server_exceptions=True)

    with pytest.raises(ValueError, match="INSERT failed"):
        raising.post("/boom", json={"email": SECRET})

    posthog.capture_exception.assert_called_once()


def test_a_client_that_left_is_not_an_error(crashing_client, posthog):
    crashing_client.post("/gone")

    posthog.capture_exception.assert_not_called()

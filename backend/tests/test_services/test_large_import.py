"""Aiguillage des gros imports vers le batch (#2001)."""
import base64
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core import http
from app.core.config import get_settings
from app.core.exceptions import DeferralFailedError, ImportDeferredError
from app.models.course import Course
from app.services import batch_runs, import_dispatch, import_service, large_import

EVENT = "https://www.klikego.com/resultats/marathon-test/123"


@pytest.fixture
def klikego(monkeypatch):
    """Un événement Klikego simulé : `heats` = {slug: nombre d'inscrits}."""
    heats: dict[str, int] = {}
    details: list[str] = []

    def row(i):
        return f"{i}||{i}|{i}|NOM{chr(65 + i)} Jean|SEH|M|{i}|||01:00:0{i}|01:00:0{i}||"

    def handler(request):
        parsed = urlsplit(str(request.url))
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if "resultat-participant" in parsed.path:
            details.append(query["dossard"])
            return httpx.Response(200, text="<html></html>")
        if "course-result" in parsed.path:
            rows = "\n".join(row(i) for i in range(1, heats[query["heat"]] + 1))
            data = base64.b64encode(bytes(b ^ ord("K") for b in rows.encode())).decode()
            return httpx.Response(200, text=f'<script id="data">{data}</script>')
        options = "".join(f'<el-option value="{h}"><span>{h}</span></el-option>' for h in heats)
        return httpx.Response(200, text=(
            "<title>Marathon Test - 44000 - Nantes - Résultats | Klikego</title>"
            '<h1 class="event-header-title">Marathon Test</h1>'
            f'<el-select name="heat">{options}</el-select>'
        ))

    monkeypatch.setattr(http.httpx, "HTTPTransport", lambda **_: httpx.MockTransport(handler))
    monkeypatch.setattr(http, "_resolve", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr(large_import, "MAX_WEB_PARTICIPANTS", 3)
    monkeypatch.setattr(large_import, "_dispatched", {})
    # La sonde du fan-out ouvre sa propre Session, hors de la base du test.
    monkeypatch.setattr(import_dispatch, "_make_cache_probe", lambda db, settings: lambda url: False)
    return heats, details


@pytest.fixture
def dispatched(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(batch_runs, "ensure_idle", lambda settings: None)
    monkeypatch.setattr(batch_runs, "dispatch_batch", lambda settings, **kw: calls.append(kw))
    return calls


def _stream(db, url=EVENT, **kwargs):
    kwargs.setdefault("defer_large", True)
    return list(import_service.iter_import_event(db, url, get_settings(), **kwargs))[-1]


def _blocking(db, url=EVENT, **kwargs):
    return import_service.import_event(db, url, get_settings(), defer_large=True, **kwargs)


def test_at_threshold_the_web_process_imports(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 3})

    assert _stream(db_session)["imported"] == 3
    assert dispatched == []


def test_above_threshold_the_batch_imports(db_session, klikego, dispatched):
    heats, details = klikego
    heats["marathon"] = 4

    event = _stream(db_session)

    assert (event["phase"], event["error_kind"]) == ("error", "deferred")
    assert "disponible plus tard" in event["message"]
    assert dispatched == [{"mode": "urls", "urls": [EVENT], "single_heat": False}]
    assert details == [], "aucune page de détail ne doit être demandée"
    assert db_session.query(Course).count() == 0


def test_threshold_counts_the_whole_event(db_session, klikego, dispatched):
    klikego[0].update({"court": 2, "long": 2})

    with pytest.raises(ImportDeferredError):
        _blocking(db_session)
    assert len(dispatched) == 1
    assert db_session.query(Course).count() == 0


def test_a_single_heat_request_stays_single_heat(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    _stream(db_session, f"{EVENT}?heat=marathon", single_heat=True)

    assert dispatched[0]["single_heat"] is True


def test_resubmission_neither_rereads_nor_redispatches(db_session, klikego, dispatched):
    heats, _ = klikego
    heats["marathon"] = 4
    _stream(db_session)
    heats.clear()  # une relecture lèverait

    for url in (EVENT, f"{EVENT}?heat=marathon"):
        assert _stream(db_session, url)["error_kind"] == "deferred"
    assert len(dispatched) == 1


def test_the_batch_itself_is_never_limited(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    assert _stream(db_session, defer_large=False, force=True)["imported"] == 4
    assert dispatched == []


@pytest.mark.parametrize(
    ("failing", "error", "expected"),
    [
        ("dispatch_batch", batch_runs.BatchPlatformError(), "Réessayez plus tard"),
        ("dispatch_batch", batch_runs.BatchNotConfiguredError(), "administrateur"),
        ("ensure_idle", batch_runs.BatchAlreadyRunningError(), "autre traitement"),
    ],
)
def test_failed_dispatch_imports_nothing_and_allows_a_retry(
    db_session, klikego, dispatched, monkeypatch, failing, error, expected,
):
    klikego[0].update({"marathon": 4})

    def fail(*args, **kwargs):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(batch_runs, failing, fail)
        event = _stream(db_session)
    assert event["error_kind"] == "deferral_failed"
    assert expected in event["message"]
    assert db_session.query(Course).count() == 0

    assert _stream(db_session)["error_kind"] == "deferred"
    assert len(dispatched) == 1


def test_an_address_holding_a_second_line_is_never_sent(klikego, dispatched):
    with pytest.raises(DeferralFailedError):
        large_import.defer(f"{EVENT}?a=1\nhttps://evil.test", get_settings(), single_heat=False)
    assert dispatched == []

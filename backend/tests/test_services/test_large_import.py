"""Aiguillage des gros imports vers le batch (#2001)."""
import base64
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core import http
from app.core.config import get_settings
from app.core.exceptions import DeferralFailedError, ImportDeferredError
from app.core.time import utcnow
from app.models.course import Course, CourseSource
from app.services import batch_runs, import_dispatch, import_service, large_import

EVENT = "https://www.klikego.com/resultats/marathon-test/123"
_REAL_CACHE_PROBE = import_dispatch._make_cache_probe
VISITOR = large_import.Caller("ip:192.0.2.1")
MEMBER = large_import.Caller("user:1", member=True, signed_in=True)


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
    monkeypatch.setattr(large_import, "_launches", [], raising=False)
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
    kwargs.setdefault("caller", VISITOR)
    return list(import_service.iter_import_event(db, url, get_settings(), **kwargs))[-1]


def _blocking(db, url=EVENT, **kwargs):
    return import_service.import_event(db, url, get_settings(), caller=VISITOR, **kwargs)


def test_at_threshold_the_web_process_imports(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 3})

    assert _stream(db_session)["imported"] == 3
    assert dispatched == []


def test_above_threshold_the_batch_imports(db_session, klikego, dispatched):
    heats, details = klikego
    heats["marathon"] = 4

    event = _stream(db_session)

    assert (event["phase"], event["error_kind"]) == ("error", "deferred")
    assert "page Résultats" in event["message"]
    assert dispatched == [
        {"mode": "urls", "urls": [EVENT], "single_heat": False, "correlation_prefix": "web-"},
    ]
    assert details == [], "aucune page de détail ne doit être demandée"
    assert db_session.query(Course).count() == 0


def test_threshold_counts_the_whole_event(db_session, klikego, dispatched):
    heats, details = klikego
    heats.update({"court": 2, "long": 2})

    with pytest.raises(ImportDeferredError):
        _blocking(db_session)
    assert len(dispatched) == 1
    assert details == [], "les listes se comptent toutes avant le premier détail"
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

    assert _stream(db_session, caller=None, force=True)["imported"] == 4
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


def test_an_address_holding_a_second_line_is_never_sent(db_session, klikego, dispatched):
    with pytest.raises(DeferralFailedError):
        large_import.defer(
            db_session, f"{EVENT}?a=1\nhttps://evil.test", get_settings(), single_heat=False, caller=VISITOR,
        )
    assert dispatched == []


def test_below_threshold_every_heat_gets_its_details(db_session, klikego, dispatched):
    heats, details = klikego
    heats.update({"court": 2, "long": 1})

    assert _stream(db_session)["imported"] == 3
    assert len(details) == 3


#: What the search box of the provider leaves in the address bar.
SEARCHED = f"{EVENT}?heat=marathon&search=DUPONT&city=&category=&sexe="
SECOND_EVENT = "https://www.klikego.com/resultats/autre-test/456"


def _run_batch(db, call):
    """What the workflow does with a dispatch: the CLI import, never limited."""
    return _stream(db, call["urls"][0], caller=None, force=True, single_heat=call["single_heat"])


def test_nothing_of_the_submitted_query_reaches_the_workflow(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    _stream(db_session, SEARCHED, single_heat=True)

    assert dispatched[0]["urls"] == [f"{EVENT}?heat=marathon"]


def test_neither_slug_nor_extra_parameter_bypasses_the_pending_event(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    for url in (SEARCHED, f"{EVENT}?heat=marathon&x=1", EVENT.replace("marathon-test", "x") + "?heat=marathon"):
        assert _stream(db_session, url, single_heat=True)["error_kind"] == "deferred"
    assert len(dispatched) == 1


@pytest.mark.parametrize("window_expired", [False, True])
@pytest.mark.parametrize(("url", "single_heat"), [(SEARCHED, True), (EVENT, False)])
def test_once_the_batch_is_done_the_event_is_no_longer_announced_later(
    db_session, klikego, dispatched, monkeypatch, url, single_heat, window_expired,
):
    # La sonde réelle, sur le chemin bloquant : un seul thread, la base du test.
    monkeypatch.setattr(import_dispatch, "_make_cache_probe", _REAL_CACHE_PROBE)
    klikego[0].update({"marathon": 4})
    with pytest.raises(ImportDeferredError):
        _blocking(db_session, url, single_heat=single_heat)
    assert _run_batch(db_session, dispatched[0])["imported"] == 4
    if window_expired:
        large_import._dispatched.clear()

    result = _blocking(db_session, url, single_heat=single_heat)

    assert result["courses"]
    assert len(dispatched) == 1


def test_another_event_waits_a_minute_after_a_launch(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})
    _stream(db_session)

    refused = _stream(db_session, SECOND_EVENT)

    assert refused["error_kind"] == "deferral_failed"
    assert "autre traitement" in refused["message"]
    _age_launches(61)
    assert _stream(db_session, SECOND_EVENT)["error_kind"] == "deferred"
    assert len(dispatched) == 2


def _age_launches(seconds):
    large_import._launches[:] = [(at - seconds, key) for at, key in large_import._launches]


def _spent(count, caller_key="ip:198.51.100.9", hours_ago=1):
    """`count` lancements déjà comptés à ce demandeur."""
    large_import._launches += [(time.monotonic() - hours_ago * 3600, caller_key)] * count


def _refusal(db, caller, url=EVENT):
    event = _stream(db, url, caller=caller)
    assert event["error_kind"] == "deferral_failed"
    return event["message"]


@pytest.mark.parametrize(("caller", "own"), [(VISITOR, 2), (MEMBER, 5)])
def test_a_caller_has_a_daily_quota(db_session, klikego, dispatched, caller, own):
    klikego[0].update({"marathon": 4})
    _spent(own - 1, caller.key)
    assert _stream(db_session, caller=caller)["error_kind"] == "deferred"
    _age_launches(61)

    message = _refusal(db_session, caller, SECOND_EVENT)

    assert f"limite de {own}" in message
    assert ("Connectez-vous" in message) is (not caller.signed_in)
    assert len(dispatched) == 1
    _age_launches(24 * 3600)
    assert _stream(db_session, SECOND_EVENT, caller=caller)["error_kind"] == "deferred"


def test_another_address_has_its_own_quota(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})
    _spent(2, VISITOR.key)

    assert _stream(db_session, caller=large_import.Caller("ip:192.0.2.2"))["error_kind"] == "deferred"


def test_the_site_total_stops_visitors_at_10_and_members_at_25(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})
    _spent(5, "user:2")
    _spent(5, "ip:198.51.100.9")

    message = _refusal(db_session, VISITOR)
    assert "site" in message and "10" in message
    assert "Connectez-vous" in message
    signed_in = large_import.Caller(VISITOR.key, signed_in=True)
    assert "Connectez-vous" not in _refusal(db_session, signed_in)
    assert dispatched == []

    _spent(14, "user:3")
    assert _stream(db_session, caller=MEMBER)["error_kind"] == "deferred"
    _age_launches(61)
    for caller in (large_import.Caller("user:4", member=True, signed_in=True), VISITOR):
        message = _refusal(db_session, caller, SECOND_EVENT)
        assert "site" in message and "Connectez-vous" not in message
    assert len(dispatched) == 1


def test_a_failed_launch_consumes_no_quota(db_session, klikego, dispatched, monkeypatch):
    klikego[0].update({"marathon": 4})

    def fail(*args, **kwargs):
        raise batch_runs.BatchPlatformError()

    monkeypatch.setattr(batch_runs, "dispatch_batch", fail)
    _refusal(db_session, VISITOR)

    assert large_import._launches == []


def _age(seconds):
    """Comme si le dernier lancement datait de `seconds`."""
    _age_launches(seconds)
    for key, launched in list(large_import._dispatched.items()):
        large_import._dispatched[key] = launched - seconds


def _stale(db):
    """Cache périmé, comme le jour de la course (10 minutes)."""
    for course in db.query(Course):
        course.scraped_at = utcnow() - timedelta(days=40)
    db.commit()


@pytest.mark.parametrize("passive", [False, True])
def test_an_online_event_is_served_then_updated_at_most_hourly(
    db_session, klikego, dispatched, passive,
):
    """Une épreuve en base n'est pas annoncée « plus tard », même connue par une source passive."""
    klikego[0].update({"marathon": 4})
    url = f"{EVENT}?heat=marathon"
    with pytest.raises(ImportDeferredError):
        _blocking(db_session, url, single_heat=True)
    _run_batch(db_session, dispatched[0])
    if passive:
        source = db_session.query(CourseSource).one()
        source.is_active = False
        db_session.add(CourseSource(
            course_id=source.course_id, url="https://chrono.example/x", provider="autre", is_active=True,
        ))
    _stale(db_session)

    _age(12 * 60)
    served = _blocking(db_session, url, single_heat=True)
    assert (served["cached"], len(served["courses"]), len(dispatched)) == (True, 1, 1)

    _age(60 * 60)
    updating = _stream(db_session, url, single_heat=True)
    assert (updating["error_kind"], len(dispatched)) == ("updating", 2)
    assert "restent consultables" in updating["message"]
    assert _stream(db_session, url, single_heat=True)["phase"] == "done"
    assert len(dispatched) == 2


def test_a_bare_address_asking_for_a_single_heat_imports_the_event(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    assert _stream(db_session, single_heat=True)["error_kind"] == "deferred"
    assert (dispatched[0]["urls"], dispatched[0]["single_heat"]) == ([EVENT], False)


def test_free_text_in_the_heat_never_reaches_the_workflow(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    _stream(db_session, f"{EVENT}?heat=marathon%26search%3DDUPONT", single_heat=True)

    assert dispatched[0]["urls"] == [EVENT]


def test_a_slug_holding_free_text_is_never_sent(db_session, klikego, dispatched):
    klikego[0].update({"marathon": 4})

    event = _stream(db_session, EVENT.replace("marathon-test", "Jean%20DUPONT"))

    assert event["error_kind"] == "deferral_failed"
    assert dispatched == []

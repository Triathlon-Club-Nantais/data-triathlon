"""Sport Innovation : une course en échec ne coûte ni les autres, ni la base existante (#1910).

Bout en bout sur le vrai scraper, client HTTP doublé.
"""
import httpx
import pytest

from app.models.course import Course
from app.repositories import course_repository
from app.scrapers import sportinnovation
from app.services import course_merge, course_rescrape_service, import_service
from tests.test_services.test_published_identity import _admin, _correct, _state
from tests.test_services.test_reidentification_on_import import _settings

URL = "https://results.sportinnovation.fr/ev"


@pytest.fixture
def event(monkeypatch):
    """L'API d'un événement : `event[slug] = (titre, dossards)` ; `dossards=None` = en échec."""
    races: dict[str, tuple[str, list[str] | None]] = {}

    def handler(request):
        path = request.url.path.removeprefix("/api")
        if path == "/events":
            return httpx.Response(200, json=[{"slug": "ev-1", "customUrl": "ev"}])
        if path == "/events/ev-1":
            return httpx.Response(200, json={"title": "Ev", "eventDate": "2025-06-20"})
        if path == "/events/ev-1/races":
            return httpx.Response(200, json=[{"slug": s, "title": t} for s, (t, _) in races.items()])
        slug = path.split("/")[2]
        bibs = races[slug][1]
        if bibs is None:
            raise httpx.ConnectTimeout("down", request=request)
        return httpx.Response(200, json=[
            {"lastName": f"NOM{slug}{bib}", "firstName": "Ana", "bib": bib, "officialTime": "01:20:00"}
            for bib in bibs
        ])

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(sportinnovation.http, "client", lambda **kw: httpx.Client(transport=transport))
    return races


def _import(db, *, force=False):
    return import_service.import_event(db, URL, _settings(), force=force)


def _course(db, name):
    return db.query(Course).filter(Course.name == name).one()


@pytest.mark.parametrize("force", [False, True])
def test_a_failed_race_is_reported_and_read_again(db_session, event, force):
    event.update({"s": ("Triathlon S", ["1"]), "m": ("Triathlon M", ["2"])})
    if force:  # base déjà complète et fraîche : l'échec vient d'un rescrape
        _import(db_session)
    event["m"] = ("Triathlon M", None)

    partial = _import(db_session, force=force)

    assert (partial["heats_failed"], partial["failures"][0]["heat_slug"]) == (1, "m")
    assert "Ev - Triathlon S" in _state(db_session)
    # Toujours visible d'un `rescrape-db --older-than`.
    assert course_repository.iter_all(db_session, older_than_days=30)

    event["m"] = ("Triathlon M", ["2", "3"])
    again = _import(db_session)

    assert not again.get("cached")
    assert _state(db_session) == {"Ev - Triathlon S": {"1"}, "Ev - Triathlon M": {"2", "3"}}
    assert _import(db_session)["cached"]


def _rename(db, admin):
    _correct(db, admin, _course(db, "Ev - Triathlon M"), name="Le M du club")


def _retype(db, admin):
    _correct(db, admin, _course(db, "Ev - Triathlon M"), event_type="triathlon-l")


def _merge(db, admin):
    course_merge.merge_courses(
        db, course_id=_course(db, "Ev - Triathlon S").id,
        absorbed_id=_course(db, "Ev - Triathlon M").id, user_id=admin,
    )
    db.commit()


@pytest.mark.parametrize("failing", ["s", "m", "l"])
@pytest.mark.parametrize("gesture", [None, _rename, _retype, _merge])
def test_an_existing_base_gains_no_duplicate(db_session, event, gesture, failing):
    races = {"s": ("Triathlon S", ["1"]), "m": ("Triathlon M", ["2"]), "l": ("Triathlon L", ["3"])}
    event.update(races)
    _import(db_session)
    if gesture:
        gesture(db_session, _admin(db_session))
    before = _state(db_session)

    event[failing] = (races[failing][0], None)
    assert _import(db_session, force=True)["heats_failed"] == 1
    assert _state(db_session) == before

    event[failing] = races[failing]
    _import(db_session)
    assert _state(db_session) == before


@pytest.mark.parametrize("fails", [False, True])
def test_admin_rescrape_keeps_the_base_and_the_failed_race_uncached(db_session, event, fails):
    event.update({"s": ("Triathlon S", ["1"]), "m": ("Triathlon M", ["2"])})
    _import(db_session)
    before = _state(db_session)
    if fails:
        event["m"] = ("Triathlon M", None)

    done = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=_course(db_session, "Ev - Triathlon S").id,
        user_id=_admin(db_session), settings=_settings(),
    ))[-1]

    assert done["phase"] == "done", done
    assert _state(db_session) == before
    event["m"] = ("Triathlon M", ["2"])
    assert bool(_import(db_session).get("cached")) is not fails


def test_an_unread_race_is_not_replaced_by_a_sibling_with_the_same_bibs(db_session, event):
    event["m"] = ("Triathlon M", ["1", "2"])
    _import(db_session)

    event.update({"s": ("Triathlon S", ["1", "2"]), "m": ("Triathlon M", None)})
    _import(db_session, force=True)

    assert _state(db_session) == {"Ev - Triathlon M": {"1", "2"}, "Ev - Triathlon S": {"1", "2"}}

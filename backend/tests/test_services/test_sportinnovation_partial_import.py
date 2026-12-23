"""Sport Innovation : une course en échec ne coûte ni les autres, ni la base existante (#1910).

Bout en bout sur le vrai scraper, client HTTP doublé.
"""
import re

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
        if path == f"/races/{slug}":
            return httpx.Response(200, json={"slug": slug, "title": races[slug][0], "eventSlug": "ev-1"})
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


def test_a_merged_course_stays_out_of_its_unread_target(db_session, event):
    event.update({"f": ("10 km F", ["1"]), "h": ("10 km", ["2"])})
    _import(db_session)
    admin = _admin(db_session)
    course_merge.merge_courses(
        db_session, course_id=_course(db_session, "Ev - 10 km F").id,
        absorbed_id=_course(db_session, "Ev - 10 km").id, user_id=admin,
    )
    db_session.commit()
    _correct(db_session, admin, _course(db_session, "Ev - 10 km F"), name="Ev - 10 km")

    event["f"] = ("10 km F", None)
    _import(db_session, force=True)

    assert _state(db_session) == {"Ev - 10 km": {"1"}}


def test_a_passive_import_does_not_hide_the_failed_race(db_session, event):
    event.update({"s": ("Triathlon S", ["1"]), "m": ("Triathlon M", None)})
    _import(db_session)
    event["s-bis"] = event["s"]
    import_service.import_event(db_session, "https://results.sportinnovation.fr/race/s", _settings())
    del event["s-bis"]

    event["m"] = ("Triathlon M", ["2"])
    assert not _import(db_session).get("cached")
    assert "Ev - Triathlon M" in _state(db_session)


LEGACY = "https://sportinnovation.fr/Evenements/Resultats/"


@pytest.fixture
def legacy(monkeypatch):
    """Site historique : `legacy[rid] = dict(name, date, rows_down, meta_down)`."""
    races: dict[str, dict] = {}

    def handler(request):
        detail = re.search(r"/Detail/(\d+)/1", request.url.path)
        if detail:
            race = races[detail[1]]
            if race.get("meta_down"):
                raise httpx.ReadTimeout("down", request=request)
            return httpx.Response(200, text=(
                f'<h6>{race["name"]} ({race["date"]})</h6><a href="https://www.facebook.com/'
                f'sharer.php?u=x&t=Résultats - {race["name"]} - Tri 2024">partager</a>'
            ))
        rid = request.url.path.rsplit("/", 1)[1]
        if request.method == "GET":
            options = "".join(f'<option value="{k}">x</option>' for k in races)
            return httpx.Response(200, text=f'<select name="raceSearch">{options}</select>')
        race = races[rid]
        if race.get("rows_down"):
            raise httpx.ReadTimeout("down", request=request)
        return httpx.Response(200, text=(
            f'<meta property="og:title" content="Résultats : {race["name"]}">'
            "<table><thead><tr><th>Place</th><th>Dossard</th><th>Nom</th><th>Temps</th></tr></thead>"
            f"<tbody><tr><td>1</td><td>{rid}</td><td>NOM AnaF-S3F</td><td>01:20:00</td></tr></tbody></table>"
        ))

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(sportinnovation.http, "client", lambda **kw: httpx.Client(transport=transport))
    return races


def _import_legacy(db, rid, *, force=False):
    return import_service.import_event(db, LEGACY + rid, _settings(), force=force)


def test_legacy_failed_race_is_read_again_through_its_own_url(db_session, legacy):
    legacy.update({"11": {"name": "Triathlon S", "date": "05/10/2024"},
                   "12": {"name": "Triathlon M", "date": "06/10/2024", "rows_down": True}})
    assert _import_legacy(db_session, "11")["heats_failed"] == 1

    legacy["12"]["rows_down"] = False
    assert not _import_legacy(db_session, "12").get("cached")
    assert set(_state(db_session)) == {"Tri 2024 - Triathlon S", "Tri 2024 - Triathlon M"}


@pytest.mark.parametrize("sister_down", [
    {"11": {"meta_down": True}},
    {"12": {"meta_down": True, "rows_down": True}},
])
def test_legacy_unreadable_detail_page_never_duplicates(db_session, legacy, sister_down):
    """La course 11, datée 2026 par la source, est corrigée par sa sœur (#1193)."""
    legacy.update({"11": {"name": "Triathlon L", "date": "10/10/2026"},
                   "12": {"name": "Triathlon M", "date": "06/10/2024"},
                   "13": {"name": "Triathlon S", "date": "06/10/2024"}})
    _import_legacy(db_session, "11")
    before = _state(db_session)
    dates = sorted(str(c.event_date) for c in db_session.query(Course))

    for rid, down in sister_down.items():
        legacy[rid].update(down)
    _import_legacy(db_session, "11" if "12" in sister_down else "12", force=True)

    assert _state(db_session) == before
    assert sorted(str(c.event_date) for c in db_session.query(Course)) == dates

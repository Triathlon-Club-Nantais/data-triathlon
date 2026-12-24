"""An event already being scraped by this process is not scraped a second time (#2000)."""
from datetime import date

import pytest

from app.core.config import get_settings
from app.repositories import course_repository, course_source_repository
from app.scrapers.base import ScrapedResult
from app.services import course_rescrape_service, import_service

URL = "https://www.klikego.com/resultats/event/123?heat=m"
SAME_EVENT = "https://WWW.klikego.com/resultats/event/123/?heat=m&search=DUPONT#dossard=12"
OTHER_EVENT = "https://www.klikego.com/resultats/event/123?heat=s"


def _result():
    return ScrapedResult(
        source_url=URL, provider="klikego", athlete_name="NOM", athlete_firstname="Jean", bib_number="1",
        event_name="Triathlon de Nantes", event_date=date(2026, 5, 16), event_type="triathlon-m",
        total_time="01:59:00",
    )


def _start(db, url, single_heat=False):
    """A submission stopped on its `scraping` phase: the marker is held."""
    events = import_service.iter_import_event(db, url, get_settings(), force=True, single_heat=single_heat)
    assert next(events)["phase"] == "scraping"
    return events


def test_a_second_submission_is_refused_while_the_event_is_being_scraped(db_session, patch_scraper):
    patch_scraper([_result()])
    first = _start(db_session, URL)

    second = list(import_service.iter_import_event(db_session, SAME_EVENT, get_settings(), force=True))

    assert [e["phase"] for e in second] == ["error"]
    assert "déjà en cours" in second[0]["message"]
    assert second[0]["error_kind"] == "already_running"
    assert list(first)[-1]["phase"] == "done"


def test_the_blocking_route_answers_409(client, db_session, patch_scraper):
    patch_scraper([_result()])
    first = _start(db_session, URL)

    response = client.post("/api/v1/scrape/event", json={"url": SAME_EVENT})

    assert response.status_code == 409
    assert "déjà en cours" in response.json()["detail"]
    first.close()


def test_another_heat_is_not_blocked(db_session, patch_scraper):
    patch_scraper([_result()])
    first = _start(db_session, URL, single_heat=True)

    other = _start(db_session, OTHER_EVENT, single_heat=True)

    other.close()
    first.close()


@pytest.mark.parametrize("url", [URL, URL + "&search=CADEAU&city=&category=&sexe="])
def test_the_klikego_search_form_does_not_change_the_event(db_session, patch_scraper, url):
    patch_scraper([_result()])
    first = _start(db_session, URL)

    second = list(import_service.iter_import_event(db_session, url, get_settings(), force=True))

    assert [e["phase"] for e in second] == ["error"]
    first.close()


def test_two_heats_of_a_whole_klikego_event_are_one_scrape(db_session, patch_scraper):
    """The provider ignores `heat=` unless a single heat is asked for."""
    patch_scraper([_result()])
    first = _start(db_session, URL)

    second = list(import_service.iter_import_event(db_session, OTHER_EVENT, get_settings(), force=True))

    assert [e["phase"] for e in second] == ["error"]
    first.close()


@pytest.mark.parametrize("first_single", [True, False])
def test_a_single_heat_and_its_whole_event_are_one_scrape(db_session, patch_scraper, first_single):
    patch_scraper([_result()])
    first = _start(db_session, URL, single_heat=first_single)

    second = list(import_service.iter_import_event(
        db_session, URL, get_settings(), force=True, single_heat=not first_single,
    ))

    assert [e["phase"] for e in second] == ["error"]
    first.close()


def test_an_interrupted_scrape_releases_the_event(db_session, patch_scraper):
    patch_scraper([_result()])
    _start(db_session, URL).close()

    _start(db_session, URL).close()


def test_a_failed_scrape_releases_the_event(db_session, monkeypatch):
    def boom(url, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("app.services.import_dispatch.registry_scrape_event_all", boom)
    with pytest.raises(KeyboardInterrupt):
        import_service.import_event(db_session, URL, get_settings(), force=True)

    _start(db_session, URL).close()


@pytest.mark.parametrize("gesture", ["rescrape", "switch"])
def test_an_admin_gesture_does_not_scrape_an_event_being_imported(db_session, patch_scraper, gesture):
    patch_scraper([_result()])
    course_id = import_service.import_event(db_session, URL, get_settings())["courses"][0]["id"]
    first = _start(db_session, URL)
    kwargs = {"course_id": course_id, "user_id": 1, "settings": get_settings()}
    if gesture == "rescrape":
        events = course_rescrape_service.iter_rescrape_course(db_session, **kwargs)
    else:
        source = course_source_repository.add(db_session, course=course_repository.get(db_session, course_id), url=SAME_EVENT, provider="klikego")
        events = course_rescrape_service.iter_switch_course_source(db_session, source_id=source.id, **kwargs)

    last = list(events)[-1]

    assert last["phase"] == "error"
    assert "déjà en cours" in last["message"]
    first.close()

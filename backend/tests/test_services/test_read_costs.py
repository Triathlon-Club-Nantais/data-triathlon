"""Ce que les lectures coûtent en requêtes, en colonnes lues et en lignes écrites."""
import re
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import event

from app.core.config import get_settings
from app.repositories import (
    athlete_repository,
    club_stats_repository,
    course_repository,
    participation_repository,
    tcn_count_repository,
)
from app.scrapers.base import ScrapedResult
from app.services import club_service, import_service, participation_stats_service

pytestmark = pytest.mark.own_database

URL = "https://www.klikego.com/resultats/event/123"


@contextmanager
def _statements(db):
    seen: list[str] = []

    def record(conn, cursor, statement, *rest):
        seen.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


def _scraped(count, **kw):
    return [
        ScrapedResult(**{
            "source_url": URL, "provider": "klikego", "athlete_name": f"NOM{i}", "athlete_firstname": "Jean",
            "bib_number": str(i), "event_name": "Triathlon de Nantes", "event_date": date(2026, 5, 16),
            "event_type": "triathlon-m", "total_time": "01:59:00", "raw_data": {"line": i},
        } | kw)
        for i in range(1, count + 1)
    ]


@pytest.mark.parametrize("rows", [3, 30])
def test_a_rescrape_reads_raw_data_with_the_rows(db_session, patch_scraper, rows):
    patch_scraper(_scraped(rows))
    import_service.import_event(db_session, URL, get_settings())
    db_session.expunge_all()

    with _statements(db_session) as seen:
        import_service.import_event(db_session, URL, get_settings(), force=True)

    reads = [s for s in seen if s.startswith("SELECT") and "participations.raw_data" in s]
    assert len(reads) == 1


def test_reading_rows_does_not_fetch_raw_data(client, db_session, patch_scraper):
    patch_scraper(_scraped(3))
    course_id = import_service.import_event(db_session, URL, get_settings())["courses"][0]["id"]
    athlete_id = participation_repository.list_for_course(db_session, course_id)[0].athlete_id
    db_session.expunge_all()

    with _statements(db_session) as seen:
        for url in (
            f"/courses/{course_id}", "/participations", "/participations/1",
            f"/athletes/{athlete_id}", f"/athletes/{athlete_id}/participations.csv",
        ):
            assert client.get(f"/api/v1{url}").status_code == 200

    # Un `count(*)` cite la colonne dans sa sous-requête sans la transférer.
    reads = [s for s in seen if not s.startswith("SELECT count(*)")]
    assert not [s for s in reads if re.search(r"participations\w*\.raw_data", s)]


def test_split_medians_read_useful_columns_once(client, db_session, patch_scraper):
    splits = {"swim_time": "00:20:00", "t1_time": "00:01:00", "bike_time": "01:00:00", "t2_time": "00:01:00",
              "run_time": "00:37:00"}
    patch_scraper(_scraped(3, club="TCN", status="finisher", **splits))
    import_service.import_event(db_session, URL, get_settings())
    url = "/api/v1/club/split-medians?event_type=triathlon-m"

    with _statements(db_session) as seen:
        first = client.get(url).json()
    assert first["sample"] == 3
    assert not [s for s in seen if re.search(r"participations\w*\.(raw_data|category|team_name|bib_number)\b", s)]
    assert not [s for s in seen if "participation_teammates" in s]

    with _statements(db_session) as seen:
        assert client.get(url).json() == first
    assert not [s for s in seen if "FROM participations" in s]


def test_a_second_identical_recompute_writes_no_row(db_session, patch_scraper):
    patch_scraper(_scraped(30, club="TCN"))
    import_service.import_event(db_session, URL, get_settings())
    written: list[int] = []

    def record(conn, cursor, statement, *rest):
        if statement.startswith("UPDATE"):
            written.append(cursor.rowcount)

    event.listen(db_session.get_bind(), "after_cursor_execute", record)
    tcn_count_repository.recompute_counts_for_tcn(db_session)

    assert written == [0, 0]


def test_club_totals_do_not_build_the_credits_union(db_session, patch_scraper):
    patch_scraper(_scraped(3, club="TCN") + _scraped(5, club="TCN", event_name="Relais", is_relay=True)[3:])
    import_service.import_event(db_session, URL, get_settings())
    people = [athlete_repository.get_or_create(db_session, nom=f"EQUIPIER{i}", prenom="A") for i in range(3)]
    team = participation_repository.list_participations(db_session, name="NOM4")[0]
    participation_repository.replace_teammates(db_session, team, [p.id for p in people])
    pending = participation_repository.list_participations(db_session, name="NOM5")[0]
    participation_repository.update(db_session, pending, is_pending_validation=True)
    db_session.commit()

    with _statements(db_session) as seen:
        totals = club_stats_repository.stats_totals(db_session, club_only=True)

    # Trois résultats individuels, un relais à trois équipiers, un en attente.
    assert totals == (4, 6, 2)
    assert "UNION" not in seen[0]


@pytest.mark.parametrize("rows", [3, 1200])
def test_result_stats_read_the_ranking_once_and_parse_each_time_once(
    client, db_session, patch_scraper, monkeypatch, rows
):
    patch_scraper(_scraped(rows, swim_time="00:20:00", bike_time="01:00:00", run_time="00:37:00"))
    import_service.import_event(db_session, URL, get_settings())
    db_session.expunge_all()
    parsed: list[str] = []
    real = participation_stats_service.to_seconds
    monkeypatch.setattr(
        participation_stats_service, "to_seconds",
        lambda value, **kw: parsed.append(value) or real(value, **kw),
    )
    participation_stats_service._seconds.cache_clear()

    with _statements(db_session) as seen:
        assert client.get("/api/v1/participations/1").json()["stats"]

    assert len([s for s in seen if "participation_teammates" in s]) == 1
    assert len(seen) == 4
    assert len(parsed) == len(set(parsed))


def test_courses_named_like_come_with_raw_data(db_session, patch_scraper):
    patch_scraper(_scraped(3))
    import_service.import_event(db_session, URL, get_settings())
    db_session.expunge_all()
    courses = course_repository.list_named_like(db_session, "nantes")

    with _statements(db_session) as seen:
        lines = [p.raw_data["line"] for course in courses for p in course.participations]

    assert sorted(lines) == [1, 2, 3]
    assert not seen


def test_split_medians_cache_keeps_the_federal_filter_apart(db_session, patch_scraper):
    patch_scraper(_scraped(3, club="TCN"))
    import_service.import_event(db_session, URL, get_settings())
    club_service.get_club_split_medians(db_session, event_type="triathlon-m")

    with _statements(db_session) as seen:
        club_service.get_club_split_medians(db_session, event_type="triathlon-m", federal_only=True)

    assert [s for s in seen if "FROM participations" in s]


def test_a_ranking_breaks_its_ties_by_id(db_session):
    """SQLite rend déjà les ex æquo par id : seul l'`ORDER BY` le prouve pour PostgreSQL."""
    with _statements(db_session) as seen:
        participation_repository.list_ranking_for_course(db_session, 1)

    assert seen[0].rstrip().endswith("participations.rank_overall, participations.id")

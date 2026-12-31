"""Synthèse d'épreuve gardée en mémoire (#2271)."""
from datetime import date

import pytest
from sqlalchemy import update

from app.models.athlete import Athlete
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import participation_repository
from app.services import stats_service


def _race(db, name, count=1, pending=False):
    course = Course(name=name, event_date=date(2026, 5, 13), event_type="triathlon-s")
    db.add(course)
    for i in range(count):
        db.add(Participation(
            athlete=Athlete(nom=f"{name}{i}", prenom="Jean"), course=course,
            status="finisher", total_time="01:00:00", is_pending_validation=pending,
        ))
    db.commit()
    return course


@pytest.fixture
def reads(monkeypatch):
    """Ids des épreuves relues en base par la synthèse."""
    calls = []
    real = participation_repository.summary_rows_for_course

    def spy(db, course_id):
        calls.append(course_id)
        return real(db, course_id)

    monkeypatch.setattr(participation_repository, "summary_rows_for_course", spy)
    return calls


def test_summary_is_computed_once_per_course(client, db_session, reads):
    first, second = _race(db_session, "A", 1), _race(db_session, "B", 2)
    for _ in range(2):
        assert client.get(f"/api/v1/courses/{first.id}/summary").json()["total"] == 1
        assert client.get(f"/api/v1/courses/{second.id}/summary").json()["total"] == 2
    assert reads == [first.id, second.id]


def test_summary_shows_a_participation_edit_at_once(client, db_session, reads):
    course = _race(db_session, "A")
    url = f"/api/v1/courses/{course.id}/summary"
    assert client.get(url).json()["finishers"] == 1
    course.participations[0].status = "DNF"
    db_session.commit()
    assert client.get(url).json()["finishers"] == 0


def test_missing_course_is_not_cached(db_session, reads):
    stats_service.course_summary(db_session, 999)
    stats_service.course_summary(db_session, 999)
    assert reads == [999, 999]


def test_number_of_cached_summaries_is_bounded(db_session, reads, monkeypatch):
    monkeypatch.setattr(stats_service, "_MAX_CACHED_SUMMARIES", 1)
    first, second = _race(db_session, "A"), _race(db_session, "B")
    for course in (first, second, first, second):
        stats_service.course_summary(db_session, course.id)
    assert reads == [first.id, second.id, second.id]


def test_hidden_course_stays_hidden_once_cached(client, db_session):
    client.cookies.clear()
    course = _race(db_session, "A", pending=True)
    stats_service.course_summary(db_session, course.id)
    assert client.get(f"/api/v1/courses/{course.id}/summary").status_code == 404


def test_summary_reads_the_course_afresh_before_caching_it(db_session):
    """Une correction validée entre le contrôle 404 et le calcul entre dans la valeur gardée."""
    course = _race(db_session, "A")
    assert course.ranked_by_laps is False
    db_session.execute(
        update(Course).where(Course.id == course.id).values(ranked_by_laps=True),
        execution_options={"synchronize_session": False},
    )
    assert stats_service.course_summary(db_session, course.id)["histogram"] is None

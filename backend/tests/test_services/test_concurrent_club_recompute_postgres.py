"""Deux recalculs concurrents du verdict et du compteur club (suite de #2043).

Deux imports de chronométreurs différents tournent en parallèle (`rescrape-db`,
ou deux imports publics) et partagent un coureur. Sans sérialisation, chaque
recalcul lit les données sans celles que l'autre n'a pas encore commitées.
"""
import threading
from datetime import date

import pytest
from sqlalchemy.orm import sessionmaker

from app.core import counter_scope
from app.repositories import (
    athlete_repository,
    course_repository,
    participation_repository,
    tcn_count_repository,
)


@pytest.fixture
def other_session(db_session):
    if db_session.get_bind().dialect.name != "postgresql":
        pytest.skip("concurrence : PostgreSQL uniquement")
    session = sessionmaker(autoflush=False, bind=db_session.get_bind())()
    yield session
    session.rollback()
    session.close()


def _course(db, name):
    return course_repository.get_or_create(db, name=name, event_date=date(2026, 5, 18), event_type="triathlon-m")


def _import(db, athlete_id, course_id, club):
    participation_repository.create(db, athlete_id=athlete_id, course_id=course_id, bib_number="1", club=club)
    tcn_count_repository.recompute_counts_for_tcn(db, course_ids=[course_id])


def _concurrently(first, second, *, meanwhile):
    """`meanwhile` s'exécute dans `second` pendant que `first` n'est pas commité."""
    errors = []

    def run():
        try:
            meanwhile(second)
            second.commit()
        except Exception as exc:  # noqa: BLE001 — relayé au test
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=1)  # sans verrou il a fini, avec il attend le commit de `first`
    first.commit()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert not errors


def test_concurrent_recomputes_keep_the_flag_of_a_shared_athlete(db_session, other_session):
    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(),
        club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )
    athlete_id = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Anne").id
    ambiguous, clear = _course(db_session, "A").id, _course(db_session, "B").id
    db_session.commit()

    _import(db_session, athlete_id, ambiguous, "TCN")
    _concurrently(
        db_session, other_session,
        meanwhile=lambda db: _import(db, athlete_id, clear, "Triathlon Club Nantais"),
    )

    # Le libellé clair de B rattache le coureur : sa ligne ambiguë de A compte.
    db_session.expire_all()
    assert course_repository.get(db_session, ambiguous).tcn_count == 1


def test_concurrent_recomputes_keep_the_counter_of_a_third_course(db_session, other_session):
    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(),
        club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )
    people = [athlete_repository.get_or_create(db_session, nom=n, prenom="Anne").id for n in ("MARTIN", "DURAND")]
    shared, first, second = (_course(db_session, n).id for n in ("C", "A", "B"))
    for bib, athlete_id in enumerate(people, start=1):
        participation_repository.create(
            db_session, athlete_id=athlete_id, course_id=shared, bib_number=str(bib), club="TCN"
        )
    db_session.commit()

    _import(db_session, people[0], first, "Triathlon Club Nantais")
    _concurrently(
        db_session, other_session,
        meanwhile=lambda db: _import(db, people[1], second, "Triathlon Club Nantais"),
    )

    db_session.expire_all()
    assert course_repository.get(db_session, shared).tcn_count == 2

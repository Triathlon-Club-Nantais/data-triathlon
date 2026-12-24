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
    lock_repository,
    participation_repository,
    tcn_count_repository,
    user_repository,
)
from app.scrapers.base import ScrapedResult
from app.services import admin_actions, import_persistence, youth_anonymity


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


@pytest.mark.parametrize("gesture", ["delete", "validate"])
def test_an_admin_gesture_and_an_import_recounting_its_course_do_not_deadlock(db_session, other_session, gesture):
    athlete_id = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Anne").id
    course_id, imported = _course(db_session, "X").id, _course(db_session, "Y").id
    result_id = participation_repository.create(
        db_session, athlete_id=athlete_id, course_id=course_id, club="Autre club",
        is_pending_validation=gesture == "validate",
    ).id
    user_id = user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin").id
    db_session.commit()
    act = admin_actions.delete_participation if gesture == "delete" else admin_actions.validate_participation

    # L'import de Y tient le verrou club, puis change le `tcn_count` de X.
    lock_repository.lock_club_verdict(db_session)
    errors = []

    def run():
        try:
            act(other_session, participation_id=result_id, user_id=user_id)
            other_session.commit()
        except Exception as exc:  # noqa: BLE001 — relayé au test
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=1)
    try:
        _import(db_session, athlete_id, imported, "Triathlon Club Nantais")
        course_repository.get(db_session, course_id).tcn_count = 7
        db_session.commit()
    finally:
        db_session.rollback()
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert not errors


def _row(heat, nom, event_name=None):
    url = "https://www.klikego.com/resultats/carcans-2026/1354050643080-23"
    return ScrapedResult(
        source_url=f"{url}?heat={heat}", provider="klikego", athlete_name=nom, athlete_firstname="Jean",
        bib_number="1", event_name=event_name or f"CARCANS - {heat}", event_date=date(2026, 5, 13),
        event_type="triathlon-m", total_time="02:00:00", rank_overall=1,
    )


def test_an_import_waiting_for_a_course_does_not_hold_the_club_lock(db_session, other_session):
    """Le heat « Challenge » non apparié repasse en épreuve après la première finalisation."""
    leftover = _row("CHALLENGE", "SEUL", event_name="CARCANS - La Baule - Challenge")
    busy = course_repository.get_or_create(
        db_session, name=leftover.event_name, event_date=leftover.event_date, event_type="triathlon-m"
    ).id
    db_session.commit()
    lock_repository.lock_course(other_session, busy)  # un re-scrape tient l'épreuve
    errors = []
    importer = sessionmaker(autoflush=False, bind=db_session.get_bind())()

    def run():
        try:
            import_persistence.persist_results(importer, leftover.source_url, [_row("M", "AUTRE"), leftover])
            importer.commit()
        except Exception as exc:  # noqa: BLE001 — relayé au test
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=1)
    assert thread.is_alive()
    try:
        lock_repository.bound_lock_waits(db_session, "2s")
        lock_repository.lock_club_verdict(db_session)  # un geste sans rapport avec l'import
    finally:
        db_session.rollback()
        other_session.rollback()
        thread.join(timeout=10)
        importer.close()
    assert not errors


def test_a_reimport_and_a_validation_of_the_same_runner_elsewhere_do_not_deadlock(db_session, other_session):
    """La validation sur Z fait compter la ligne ambiguë de Y, donc écrit la ligne de Y."""
    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(),
        club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )
    row = _row("M", "MARTIN")
    row.athlete_firstname, row.club = "Anne", "TCN"
    import_persistence.persist_results(db_session, row.source_url, [row])
    db_session.commit()
    athlete_id = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Anne").id
    result_id = participation_repository.create(
        db_session, athlete_id=athlete_id, course_id=_course(db_session, "Z").id,
        club="Triathlon Club Nantais", is_pending_validation=True,
    ).id
    user_id = user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin").id
    db_session.commit()

    def reimport(db):
        import_persistence.persist_results(db, row.source_url, [row])

    lock_repository.lock_club_verdict(db_session)  # la validation passe la première
    errors = []

    def run():
        try:
            reimport(other_session)
            other_session.commit()
        except Exception as exc:  # noqa: BLE001 — relayé au test
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=1)
    assert thread.is_alive()
    try:
        admin_actions.validate_participation(db_session, participation_id=result_id, user_id=user_id)
        db_session.commit()
    finally:
        db_session.rollback()
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert not errors


def test_the_youth_sweep_takes_the_club_lock_after_its_last_row_write(db_session, other_session):
    """Un import qui tient une ligne de la seconde épreuve doit pouvoir prendre le verrou club."""
    athlete_id = athlete_repository.get_or_create(db_session, nom="ETRANGER", prenom="Zoe").id
    rows = [
        participation_repository.create(
            db_session, athlete_id=athlete_id, course_id=_course(db_session, f"Tri {heat} - Poussins").id,
            bib_number="1", club="Autre club", category="PO",
        )
        for heat in "AB"
    ]
    db_session.commit()

    participation_repository.update(db_session, rows[1], raw_data={"nom": "ETRANGER Zoe"})
    errors = []

    def run():
        try:
            youth_anonymity.anonymise_stored(other_session)
        except Exception as exc:  # noqa: BLE001 — relayé au test
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=1)
    assert thread.is_alive()
    try:
        lock_repository.lock_club_verdict(db_session)
        db_session.commit()
    finally:
        db_session.rollback()
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert not errors

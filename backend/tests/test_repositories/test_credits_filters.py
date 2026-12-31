"""Filters applied inside both branches of the `credits()` union (#2270)."""
from datetime import date

from sqlalchemy import select

from app.models.athlete import Athlete
from app.models.course import Course
from app.models.participation import Participation, ParticipationTeammate
from app.repositories import athlete_repository


def _seed(db):
    """A counted relay (club and guest teammates), a counted solo, two uncounted results."""
    member, guest, solo, outsider = (Athlete(nom=nom, prenom="x", club=club) for nom, club in
                                     (("A", "TCN"), ("B", "Other"), ("C", "TCN"), ("D", "Other")))
    course = Course(name="R", event_date=date(2026, 5, 1), event_type="triathlon-s")
    db.add_all([member, guest, solo, outsider, course])
    db.flush()

    def result(carrier, counted, team=()):
        row = Participation(athlete_id=carrier.id, course_id=course.id, status="finisher",
                            club="TCN" if counted else "Other")
        db.add(row)
        db.flush()
        db.add_all(ParticipationTeammate(participation_id=row.id, athlete_id=a.id, position=i)
                   for i, a in enumerate(team))
        db.flush()
        return row

    relay = result(guest, True, (guest, member))
    single = result(solo, True)
    other_relay = result(outsider, False, (outsider, member))
    result(outsider, False)
    return member, guest, solo, outsider, relay, single, other_relay


def _pairs(db, credit_rows):
    return set(db.execute(select(credit_rows.c.participation_id, credit_rows.c.athlete_id)).all())


def test_participation_criteria_reach_teammates(db_session):
    member, guest, solo, _, relay, single, _ = _seed(db_session)

    credit_rows = athlete_repository.credits(Participation.counts_for_tcn.is_(True))

    assert _pairs(db_session, credit_rows) == {(relay.id, guest.id), (relay.id, member.id), (single.id, solo.id)}


def test_athlete_ids_restrict_both_branches(db_session):
    member, _, solo, _, relay, single, other_relay = _seed(db_session)

    credit_rows = athlete_repository.credits(athlete_ids=[member.id, solo.id])

    assert _pairs(db_session, credit_rows) == {
        (relay.id, member.id), (other_relay.id, member.id), (single.id, solo.id),
    }


def test_club_season_activity_counts_team_results(db_session):
    member, _, solo, *_ = _seed(db_session)

    rows = athlete_repository.list_with_season_participation_count(db_session, seasons=[], club_only=True)

    assert [(a.id, total) for a, total, *_ in rows] == [(member.id, 2), (solo.id, 1)]

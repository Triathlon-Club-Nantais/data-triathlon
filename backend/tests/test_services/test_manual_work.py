"""The hand-made work a wipe or a source switch destroys for good (#1972, #1897)."""
import json
from datetime import date

import pytest

from app.core.time import utcnow
from app.models.athlete import Athlete
from app.models.course import Course
from app.models.participation import Participation, ParticipationTeammate
from app.models.result_claim import STATUS_REJECTED, ResultClaim
from app.repositories import admin_action_log_repository, participation_repository, user_repository
from app.services import admin_actions, manual_work, opposition_service, result_claims

NOTHING = {"manual_entries": 0, "locked_results": 0, "composed_relays": 0, "pending_claims": 0}


@pytest.fixture
def admin(db_session):
    return user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin")


def _athlete(db, nom, prenom="Jean") -> Athlete:
    athlete = Athlete(nom=nom, prenom=prenom)
    db.add(athlete)
    db.flush()
    return athlete


def _course(db, name="Tri") -> Course:
    course = Course(name=name, event_date=date(2026, 6, 7), event_type="triathlon-m")
    db.add(course)
    db.flush()
    return course


def _row(db, course, nom, bib, **extra) -> Participation:
    row = Participation(
        course_id=course.id, athlete_id=_athlete(db, nom).id, bib_number=bib, total_time="02:00:00", **extra
    )
    db.add(row)
    db.flush()
    return row


def _course_with_everything(db, admin) -> tuple[Course, dict[str, Participation]]:
    """One plain result, one rejected entry, and one of each kind a source never republishes."""
    course = _course(db)
    _row(db, course, "SOURCE", "1")
    _row(db, course, "REFUSE", "2", is_pending_validation=True, is_rejected=True)
    rows = {
        "pending": _row(db, course, "ATTENTE", "3", is_pending_validation=True),
        "validated": _row(db, course, "VALIDE", "4", validated_at=utcnow()),
        "moved": _row(db, course, "ORIGINE", "5"),
        "relay": _row(db, course, "EQUIPE", "6", is_relay=True),
        "claimed": _row(db, course, "HOMONYME", "7"),
    }
    # A relay the import composed itself (#895): its source publishes it again.
    imported = _row(db, course, "IMPORTE", "8", is_relay=True)
    imported.teammate_links = [ParticipationTeammate(athlete_id=imported.athlete_id, position=0)]
    db.flush()

    target = _athlete(db, "CIBLE")
    admin_actions.reassign_participation(
        db, participation_id=rows["moved"].id, athlete_id=target.id, user_id=admin.id
    )
    admin_actions.set_teammates(
        db, participation_id=rows["relay"].id, user_id=admin.id,
        teammates=[_athlete(db, "UN").id, _athlete(db, "DEUX").id],
    )
    member = user_repository.create(db, email="lea@exemple.fr", display_name="Léa")
    member.athlete_id = _athlete(db, "DEMANDE", "Léa").id
    db.flush()
    result_claims.request_claim(db, member, rows["claimed"].id)
    db.add(ResultClaim(user_id=admin.id, participation_id=rows["claimed"].id, status=STATUS_REJECTED))
    db.flush()
    db.expire_all()
    return course, rows


def test_each_kind_is_counted_on_its_course_only(db_session, admin):
    course, _ = _course_with_everything(db_session, admin)
    other = _course(db_session, "Autre")
    _row(db_session, other, "AILLEURS", "1", is_pending_validation=True)

    expected = {"manual_entries": 2, "locked_results": 1, "composed_relays": 1, "pending_claims": 1}
    assert manual_work.count(db_session, course_id=course.id) == expected
    assert manual_work.count(db_session) == {**expected, "manual_entries": 3}


def test_a_plain_course_loses_nothing(db_session):
    course = _course(db_session)
    _row(db_session, course, "SOURCE", "1")

    assert manual_work.count(db_session, course_id=course.id) == NOTHING
    assert manual_work.describe(db_session, course_id=course.id) == {}


def test_both_wipes_announce_the_same_loss(db_session, admin):
    _course_with_everything(db_session, admin)
    loss = manual_work.count(db_session)

    assert loss.items() <= admin_actions.wipe_impact(db_session).items()
    assert loss.items() <= admin_actions.courses_wipe_impact(db_session).items()


def test_the_description_names_what_must_be_redone(db_session, admin):
    course, rows = _course_with_everything(db_session, admin)

    lost = manual_work.describe(db_session, course_id=course.id)

    assert {kind: len(entries) for kind, entries in lost.items()} == manual_work.count(
        db_session, course_id=course.id
    )
    assert [entry["participation_id"] for entry in lost["manual_entries"]] == [
        rows["pending"].id, rows["validated"].id,
    ]
    assert {entry["total_time"] for entries in lost.values() for entry in entries} == {"02:00:00"}
    [moved] = lost["locked_results"]
    assert (moved["bib_number"], moved["athlete_id"], moved["nom"]) == ("5", rows["moved"].athlete_id, "CIBLE")
    assert [mate["nom"] for mate in lost["composed_relays"][0]["teammates"]] == ["UN", "DEUX"]
    assert lost["pending_claims"][0]["claimed_by"]["nom"] == "DEMANDE"


@pytest.mark.parametrize(
    ("nom", "prenom"), [("CIBLE", "Jean"), ("DEUX", "Jean"), ("ATTENTE", "Jean"), ("DEMANDE", "Léa")]
)
def test_an_opposition_hides_the_name_in_the_logged_description(db_session, admin, nom, prenom):
    course, _ = _course_with_everything(db_session, admin)
    entry = admin_action_log_repository.create(
        db_session, user_id=admin.id, action="course.source.switch", entity_type="course", entity_id=course.id,
        payload={"name": course.name, **manual_work.describe(db_session, course_id=course.id)},
    )
    assert nom in json.dumps(entry.payload)

    opposition_service.apply(
        db_session, nom=nom, prenom=prenom, requested_on=date(2026, 6, 8), actor=admin
    )

    assert nom not in json.dumps(entry.payload)
    assert participation_repository.count_for_course(db_session, course.id) == 8


def test_an_opposition_hides_a_relay_label_split_into_two_names(db_session, admin):
    """The import stores an unmarked relay label as one surname and one odd first name."""
    course = _course(db_session)
    row = Participation(
        course_id=course.id, athlete_id=_athlete(db_session, "DUPONT", "Jean / MARTIN Paul").id,
        bib_number="1", is_pending_validation=True,
    )
    db_session.add(row)
    db_session.flush()
    entry = admin_action_log_repository.create(
        db_session, user_id=admin.id, action="course.source.switch", entity_type="course", entity_id=course.id,
        payload=manual_work.describe(db_session, course_id=course.id),
    )

    opposition_service.apply(db_session, nom="DUPONT", prenom="Jean", requested_on=date(2026, 6, 8), actor=admin)

    assert "DUPONT" not in json.dumps(entry.payload)

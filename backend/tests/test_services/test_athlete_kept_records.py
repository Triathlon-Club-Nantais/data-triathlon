"""Une fiche qui porte ce qu'un geste humain lui a donné survit à la perte de ses
résultats (#1970). FK actives : sans elles, les cascades ne se voient pas."""
from datetime import date

import pytest

from app.models.athlete_alias import AthleteAlias
from app.models.athlete_claim import STATUS_PENDING, AthleteClaim
from app.models.athlete_known_club import AthleteKnownClub
from app.models.club_member import LINK_AUTO, SOURCE_FILE, ClubMember
from app.repositories import (
    athlete_alias_repository,
    athlete_repository,
    course_repository,
    ignored_athlete_pair_repository,
    participation_repository,
    user_repository,
)
from app.services import admin_actions, course_merge


def _alias(db, athlete):
    athlete_alias_repository.add(db, ("dupomt", "jean"), athlete.id)


def _claim(db, athlete):
    user = user_repository.create(db, email="membre@exemple.fr")
    db.add(AthleteClaim(user_id=user.id, athlete_id=athlete.id, status=STATUS_PENDING))
    db.flush()


def _known_club(db, athlete):
    db.add(AthleteKnownClub(athlete_id=athlete.id, club_key="tcn"))
    db.flush()


def _licensee(db, athlete):
    db.add(ClubMember(season=2026, nom="DUPONT", prenom="Jean", athlete_id=athlete.id,
                      link_status=LINK_AUTO, source=SOURCE_FILE))
    db.flush()


REFERENCES = [_alias, _claim, _known_club, _licensee]


def _course(db, name="Tri A"):
    course = course_repository.get_or_create(
        db, name=name, event_date=date(2026, 5, 17), event_type="triathlon-m",
        source_url=f"https://k/{name}", provider="klikego",
    )
    db.flush()
    return course


def _entered(db, course, nom="DUPONT", bib="1"):
    athlete = athlete_repository.get_or_create(db, nom=nom, prenom="Jean")
    db.flush()
    participation_repository.create(db, athlete_id=athlete.id, course_id=course.id, bib_number=bib)
    db.flush()
    return athlete


@pytest.fixture
def db(db_session_fk):
    return db_session_fk


@pytest.fixture
def admin(db):
    return user_repository.create(db, email="admin@exemple.fr")


@pytest.mark.parametrize("reference", REFERENCES)
def test_deleting_the_only_course_keeps_a_referenced_athlete(db, admin, reference):
    course = _course(db)
    kept = _entered(db, course)
    free = _entered(db, course, nom="LIBRE", bib="2")
    reference(db, kept)

    assert admin_actions.course_deletion_impact(db, course_id=course.id)["athletes"] == 1
    summary = admin_actions.delete_course(db, course_id=course.id, user_id=admin.id)

    assert summary["athletes_purged"] == [free.id]
    assert athlete_repository.get(db, kept.id) is not None


@pytest.mark.parametrize("reference", REFERENCES)
def test_wipes_and_the_sweep_keep_a_referenced_athlete(db, admin, reference):
    course = _course(db)
    kept = _entered(db, course)
    reference(db, kept)

    assert admin_actions.wipe_impact(db)["athletes"] == 0
    assert admin_actions.wipe_all_participations(db, user_id=admin.id)["athletes_purged"] == 0
    assert admin_actions.courses_wipe_impact(db)["athletes"] == 0
    assert admin_actions.wipe_all_courses(db, user_id=admin.id)["athletes_purged"] == 0
    assert athlete_repository.delete_orphans(db) == 0
    assert athlete_repository.get(db, kept.id) is not None


@pytest.mark.parametrize("reference", REFERENCES)
def test_merging_courses_keeps_a_referenced_athlete(db, admin, reference):
    target, absorbed = _course(db), _course(db, "Tri B")
    kept = _entered(db, absorbed)
    reference(db, kept)

    impact = course_merge.merge_impact(db, course_id=target.id, absorbed_id=absorbed.id)
    summary = course_merge.merge_courses(db, course_id=target.id, absorbed_id=absorbed.id, user_id=admin.id)

    assert (impact["athletes_orphaned"], summary["athletes_purged"]) == (0, 0)
    assert athlete_repository.get(db, kept.id) is not None


def test_a_reimport_finds_the_kept_athlete_by_its_alias(db, admin):
    course = _course(db)
    kept = _entered(db, course)
    _alias(db, kept)

    admin_actions.delete_course(db, course_id=course.id, user_id=admin.id)

    assert athlete_alias_repository.get_by_keys_batch(db, [("dupomt", "jean")]) == {("dupomt", "jean"): kept}
    assert db.query(AthleteAlias).count() == 1


def test_an_ignored_pair_alone_does_not_keep_an_athlete(db, admin):
    first = athlete_repository.get_or_create(db, nom="DUPONT", prenom="Jean")
    second = athlete_repository.get_or_create(db, nom="DURAND", prenom="Jean")
    db.flush()
    ignored_athlete_pair_repository.create(db, athlete_id_a=first.id, athlete_id_b=second.id, user_id=admin.id)

    assert athlete_repository.delete_orphans(db) == 2
    assert ignored_athlete_pair_repository.all_pairs(db) == set()

"""Une fiche qui porte ce qu'un geste humain lui a donné survit à la perte de ses
résultats (#1970). FK actives : sans elles, les cascades ne se voient pas."""
from datetime import date

import pytest

from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.athlete_claim import STATUS_PENDING, AthleteClaim
from app.models.athlete_known_club import AthleteKnownClub
from app.models.challenge import Challenge, ChallengeResult
from app.models.club_member import LINK_AUTO, SOURCE_FILE, ClubMember
from app.models.participation import Participation
from app.repositories import (
    athlete_alias_repository,
    athlete_repository,
    course_repository,
    ignored_athlete_pair_repository,
    participation_repository,
    user_repository,
)
from app.services import admin_actions, course_merge, import_service
from tests.test_services.test_import_service import URL, _result, _settings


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


def _reimport_after_course_deletion(db, admin, patch_scraper, reference, *, republished_as):
    """La seule épreuve est supprimée puis réimportée, sous un club hors TCN."""
    def publish(nom):
        # Septembre 2026 : la saison de la licence posée par `_licensee`.
        patch_scraper([_result("7", nom, "Jean", club="Vendôme Triathlon", event_date=date(2026, 9, 20))])
        import_service.import_event(db, URL, _settings())

    db.commit()
    publish("DUPONT")
    athlete = db.query(Athlete).one()
    reference(db, athlete)
    course_id = db.query(Participation).one().course_id
    admin_actions.delete_course(db, course_id=course_id, user_id=admin.id)
    db.commit()

    publish(republished_as)

    assert db.query(Athlete).one() is athlete
    assert db.query(Participation).one().athlete_id == athlete.id


def test_a_reimport_under_another_club_finds_the_kept_licensee(db, admin, patch_scraper):
    _reimport_after_course_deletion(db, admin, patch_scraper, _licensee, republished_as="DUPONT")
    assert db.query(Participation).one().counts_for_tcn is True


def test_a_reimport_under_the_alias_finds_the_kept_athlete(db, admin, patch_scraper):
    _reimport_after_course_deletion(db, admin, patch_scraper, _alias, republished_as="DUPOMT")


@pytest.mark.parametrize("wipe", ["wipe_all_participations", "wipe_all_courses"])
def test_a_wipe_announces_the_athletes_held_only_by_a_challenge(db, admin, wipe):
    athlete = athlete_repository.get_or_create(db, nom="DUPONT", prenom="Jean")
    challenge = Challenge(name="C", event_date=date(2026, 5, 17))
    db.add(challenge)
    db.flush()
    db.add(ChallengeResult(challenge_id=challenge.id, athlete_id=athlete.id, bib_number="1"))
    db.flush()
    impact = admin_actions.wipe_impact if wipe == "wipe_all_participations" else admin_actions.courses_wipe_impact

    announced = impact(db)["athletes"]

    assert announced == getattr(admin_actions, wipe)(db, user_id=admin.id)["athletes_purged"] == 1


def _public(db, athlete):
    found = athlete_repository.search(db, name="DUPONT", hide_pending_only=True)
    ranked = athlete_repository.search_by_relevance(db, term="DUPONT", hide_pending_only=True)
    seen = [athlete_repository.get(db, athlete.id, hide_pending_only=True) is not None,
            athlete in found, athlete in [row for row, _count in ranked]]
    assert len(set(seen)) == 1
    return seen[0]


@pytest.mark.parametrize("reference", REFERENCES)
def test_an_athlete_without_results_held_by_a_new_reference_is_not_public(db, reference):
    athlete = athlete_repository.get_or_create(db, nom="DUPONT", prenom="Jean")
    db.flush()
    reference(db, athlete)

    assert not _public(db, athlete)
    assert athlete_repository.get(db, athlete.id) is not None


def test_a_linked_account_keeps_an_athlete_without_results_public(db):
    athlete = athlete_repository.get_or_create(db, nom="DUPONT", prenom="Jean")
    db.flush()
    _licensee(db, athlete)
    user_repository.create(db, email="lie@exemple.fr").athlete_id = athlete.id
    db.flush()

    assert _public(db, athlete)


def test_a_validated_result_keeps_a_licensee_public(db):
    athlete = _entered(db, _course(db))
    _licensee(db, athlete)

    assert _public(db, athlete)


def test_a_reimport_still_reaches_the_homonym_that_holds_the_club(db, admin, patch_scraper):
    """La fiche vidée d'un licencié ne capte pas les résultats de son homonyme."""
    def publish(number, club):
        url = f"{URL}{number}"
        patch_scraper([_result("7", "DUPONT", "Jean", club=club, source_url=url,
                               event_name=f"Tri {number}", event_date=date(2026, 9, 20))])
        import_service.import_event(db, url, _settings())

    db.commit()
    publish(1, "Triathlon Club Nantais")
    licensee = db.query(Athlete).one()
    _licensee(db, licensee)
    db.commit()
    publish(2, "Vendôme Triathlon")
    homonym = db.query(Athlete).filter(Athlete.id != licensee.id).one()
    first = db.query(Participation).filter_by(athlete_id=licensee.id).one()
    admin_actions.delete_course(db, course_id=first.course_id, user_id=admin.id)
    db.commit()

    publish(3, "Vendôme Triathlon")

    assert [p.athlete_id for p in db.query(Participation)] == [homonym.id, homonym.id]
    assert db.query(Athlete).count() == 2

"""Appliquer une opposition (#334) : anonymiser, retirer la fiche, journaliser, sans décaler personne."""
from datetime import date

import pytest

from app.core.athlete_identity import athlete_identity_keys
from app.core.exceptions import DomainError
from app.core.identity import identity_hash
from app.models.admin_action_log import AdminActionLog
from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.club_member import LINK_AUTO, SOURCE_FFTRI, ClubMember
from app.models.season_validation import SeasonValidation
from app.models.volunteer_action import VolunteerAction
from app.repositories import (
    athlete_alias_repository,
    athlete_claim_repository,
    athlete_repository,
    club_member_repository,
    course_repository,
    opposition_repository,
    participation_repository,
    season_validation_repository,
    tcn_count_repository,
    user_repository,
    volunteer_action_repository,
)
from app.scrapers.base import ScrapedResult
from app.services import admin_actions, athlete_merge, opposition_service
from app.services.import_persistence import _Persister

TODAY = date(2026, 10, 1)


@pytest.fixture
def db(db_session_fk):
    return db_session_fk


@pytest.fixture
def admin(db):
    return user_repository.create(db, email="admin@exemple.fr", display_name="Admin")


@pytest.fixture
def course(db):
    return course_repository.get_or_create(
        db, name="Triathlon de Nantes", event_date=date(2026, 6, 7), event_type="triathlon-m",
        source_url="https://www.klikego.com/resultats/x/1", provider="klikego",
    )


def _classer(db, course, athlete, rang, dossard, club="BLAIN TRI"):
    return participation_repository.create(
        db, course_id=course.id, athlete_id=athlete.id, bib_number=dossard, rank_overall=rang,
        total_time="2:10:00", status="finisher", club=club, category="SEM", raw_data={"nom": athlete.nom},
    )


def _athlete(db, nom, prenom):
    return athlete_repository.get_or_create(db, nom=nom, prenom=prenom)


def test_preview_counts_results_homonyms_included(db, course):
    jean = _athlete(db, "DUPONT", "Jean")
    homonyme = athlete_repository.create_homonym(db, {"nom": "Dupont", "prenom": "Jean"})
    autre = _athlete(db, "MARTIN", "Alix")
    _classer(db, course, jean, 12, "120")
    _classer(db, course, homonyme, 40, "400")
    _classer(db, course, autre, 13, "130")

    apercu = opposition_service.preview(db, athlete_id=jean.id)

    assert (apercu.athletes, apercu.results, apercu.already_opposed) == (2, 2, False)


def test_apply_anonymises_the_rows_and_keeps_everyone_elses_rank(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    autre = _athlete(db, "MARTIN", "Alix")
    sienne = _classer(db, course, jean, 12, "120")
    voisine = _classer(db, course, autre, 13, "130")

    opposition, creee = opposition_service.apply(
        db, admin, athlete_id=jean.id, requested_on=date(2026, 9, 20), today=TODAY
    )

    assert creee and opposition.anonymised_count == 1
    db.refresh(sienne)
    assert sienne.athlete.nom == f"Anonyme {course.id}-d120"
    assert sienne.athlete.prenom == ""
    assert (sienne.club, sienne.category, sienne.raw_data) == ("", "", {})
    assert (sienne.bib_number, sienne.rank_overall, sienne.total_time, sienne.status) == (
        "120", 12, "2:10:00", "finisher",
    )
    db.refresh(voisine)
    assert voisine.rank_overall == 13 and voisine.athlete_id == autre.id
    assert db.get(Athlete, jean.id) is None
    assert athlete_repository.search(db, name="Dupont", hide_pending_only=False) == []


def test_apply_lowers_the_club_counter_of_a_club_member(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    _classer(db, course, jean, 12, "120", club="TRIATHLON CLUB NANTAIS")
    course.tcn_count = 1
    db.flush()

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    db.refresh(course)
    assert course.tcn_count == 0


def test_apply_replaces_the_person_by_an_anonymous_teammate(db, course, admin):
    # Une équipe compte 2 à 8 équipiers : retirer la personne casserait l'équipe de deux.
    porteur = _athlete(db, "MARTIN", "Alix")
    jean = _athlete(db, "DUPONT", "Jean")
    relais = _classer(db, course, porteur, 5, "50")
    relais.team_name = "MARTIN Alix / DUPONT Jean"
    participation_repository.replace_teammates(db, relais, [porteur.id, jean.id])

    opposition, _ = opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    equipe = [db.get(Athlete, i) for i in participation_repository.teammate_athlete_ids(db, relais.id)]
    assert [(a.nom, a.prenom) for a in equipe] == [("MARTIN", "Alix"), (f"Anonyme {course.id}-d50-e1", "")]
    assert opposition.anonymised_count == 1
    db.refresh(relais)
    assert not (relais.raw_data or relais.team_name)


def test_apply_anonymises_an_unsplit_team_record_that_names_the_person(db, course, admin):
    equipe = _athlete(db, "DUPONT Jean / MARTIN Alix", "")
    relais = _classer(db, course, equipe, 3, "30")

    opposition, _ = opposition_service.apply(db, admin, nom="Dupont", prenom="Jean", requested_on=TODAY, today=TODAY)

    db.refresh(relais)
    assert relais.athlete.nom == f"Anonyme {course.id}-d30"
    assert opposition.anonymised_count == 1
    assert db.get(Athlete, equipe.id) is None


def test_apply_keeps_the_gender_of_the_anonymised_row(db, course, admin):
    jean = athlete_repository.get_or_create(db, nom="DUPONT", prenom="Jean", gender="M")
    sienne = _classer(db, course, jean, 12, "120")

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    db.refresh(sienne)
    assert sienne.athlete.gender == "M"


def test_apply_redacts_the_name_from_earlier_log_entries(db, course, admin):
    from app.repositories import admin_action_log_repository

    jean = _athlete(db, "DUPONT", "Jean")
    _classer(db, course, jean, 12, "120")
    admin_action_log_repository.create(
        db, user_id=admin.id, action="participation.delete", entity_type="participation", entity_id=99,
        payload={"athlete_name": "DUPONT Jean", "course_name": "Triathlon de Nantes"},
    )
    admin_action_log_repository.create(
        db, user_id=admin.id, action="athlete.update", entity_type="athlete", entity_id=jean.id,
        payload={"before": {"nom": "Dupont", "prenom": "Jean"}, "after": {"nom": "DUPONT", "prenom": "Jean"}},
    )

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    for entree in db.query(AdminActionLog).all():
        assert "dupont" not in str(entree.payload).lower()
    assert "Triathlon de Nantes" in str(db.query(AdminActionLog).filter_by(entity_id=99).one().payload)


def test_today_is_the_club_day_not_the_utc_day():
    from datetime import datetime

    # 1h05 à Paris le 2 octobre, encore le 1er en UTC.
    assert opposition_service.club_today(datetime(2026, 10, 1, 23, 5)) == date(2026, 10, 2)


def test_apply_cuts_every_other_link_to_the_record(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    _classer(db, course, jean, 12, "120")
    compte = user_repository.create(db, email="jean@exemple.fr", display_name="Jean")
    compte.athlete_id = jean.id
    volunteer_action_repository.create_pending(
        db, athlete_id=jean.id, season=2025, declared_by_user_id=None, title="Ravitaillement", description="",
    )
    season_validation_repository.create(db, athlete_id=jean.id, season=2025, validated_by_user_id=admin.id)
    autre = user_repository.create(db, email="autre@exemple.fr", display_name="")
    athlete_claim_repository.replace_pending(db, user_id=autre.id, athlete_id=jean.id)
    db.flush()

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    db.refresh(compte)
    assert compte.athlete_id is None
    assert db.query(VolunteerAction).count() == 0
    assert db.query(SeasonValidation).count() == 0
    assert athlete_claim_repository.get_for_user(db, autre.id) is None


def test_apply_is_logged_with_both_dates_and_without_the_name(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    _classer(db, course, jean, 12, "120")

    opposition, _ = opposition_service.apply(
        db, admin, athlete_id=jean.id, requested_on=date(2026, 9, 20), today=TODAY
    )

    entree = db.query(AdminActionLog).filter_by(action="opposition.apply").one()
    assert (entree.user_id, entree.entity_type, entree.entity_id) == (admin.id, "opposition", opposition.id)
    assert entree.payload == {"requested_on": "2026-09-20", "anonymised_count": 1}
    assert "dupont" not in str(entree.payload).lower()


def test_an_opposition_by_name_without_any_record_is_stored(db, admin):
    opposition, creee = opposition_service.apply(
        db, admin, nom="Dupont", prenom="Jean", requested_on=TODAY, today=TODAY
    )

    assert creee and opposition.anonymised_count == 0
    assert opposition_repository.find_by_hashes(db, {identity_hash("Dupont", "Jean")}) is not None


def test_applying_twice_reuses_the_opposition(db, course, admin):
    premiere, _ = opposition_service.apply(db, admin, nom="Dupont", prenom="Jean", requested_on=TODAY, today=TODAY)
    jean = _athlete(db, "DUPONT", "Jean")
    _classer(db, course, jean, 12, "120")

    seconde, creee = opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert not creee and seconde.id == premiere.id
    assert seconde.anonymised_count == 1


def test_a_future_request_date_is_refused(db, admin):
    with pytest.raises(DomainError):
        opposition_service.apply(db, admin, nom="Dupont", prenom="Jean", requested_on=date(2026, 10, 2), today=TODAY)


@pytest.mark.parametrize(("nom", "prenom"), [(" ", ""), ("Dupont", ""), ("", "Jean")])
def test_both_name_and_first_name_are_required(db, admin, nom, prenom):
    with pytest.raises(DomainError):
        opposition_service.apply(db, admin, nom=nom, prenom=prenom, requested_on=TODAY, today=TODAY)


def test_apply_drops_the_source_spelling_of_every_anonymised_row(db, course, admin):
    # La clé source (`<nom>|<prénom>`, #1146) désigne la personne : elle ne survit pas à l'opposition.
    jean = _athlete(db, "DUPONT", "Jean")
    porteur = _athlete(db, "MARTIN", "Alix")
    sienne = _classer(db, course, jean, 12, "120")
    relais = _classer(db, course, porteur, 3, "300")
    participation_repository.update(db, sienne, source_identity_key="dupont|jean")
    participation_repository.update(db, relais, source_identity_key="martin|alix dupont jean")
    participation_repository.replace_teammates(db, relais, [porteur.id, jean.id])

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=date(2026, 9, 20), today=TODAY)

    db.refresh(sienne)
    db.refresh(relais)
    assert sienne.source_identity_key is None
    assert relais.source_identity_key is None


def test_apply_leaves_the_club_counter_alone_for_a_pending_row(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    paul = _athlete(db, "MARTIN", "Paul")
    _classer(db, course, paul, 3, "30", club="TRIATHLON CLUB NANTAIS")
    pending = _classer(db, course, jean, 12, "120", club="TRIATHLON CLUB NANTAIS")
    pending.is_pending_validation = True
    course.tcn_count = 1
    db.flush()

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    db.refresh(course)
    assert course.tcn_count == 1


def _licensed(db, athlete, *, season=2025, nom=None, prenom=None):
    member = ClubMember(
        season=season, licence_id=f"L{athlete.id if athlete else nom}",
        nom=nom or athlete.nom, prenom=prenom or athlete.prenom,
        athlete_id=athlete.id if athlete else None, link_status=LINK_AUTO, source=SOURCE_FFTRI,
    )
    db.add(member)
    db.flush()
    return member


def _relay(db, course, carrier, teammates, bib):
    relais = _classer(db, course, carrier, 5, bib)
    participation_repository.replace_teammates(db, relais, [a.id for a in teammates])
    tcn_count_repository.recompute_counts_for_tcn(db)
    db.refresh(relais)
    assert relais.counts_for_tcn
    return relais


def test_a_relay_carried_by_the_opposer_keeps_counting_through_a_licensed_teammate(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    paul = _athlete(db, "MARTIN", "Paul")
    _licensed(db, paul)
    relais = _relay(db, course, jean, [jean, paul], "50")

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    db.expire_all()
    assert participation_repository.get(db, relais.id).counts_for_tcn is True
    assert course_repository.get(db, course.id).tcn_count == 1


def test_a_relay_stops_counting_when_the_opposer_was_its_licensed_teammate(db, course, admin):
    porteur = _athlete(db, "MARTIN", "Alix")
    jean = _athlete(db, "DUPONT", "Jean")
    _licensed(db, jean)
    relais = _relay(db, course, porteur, [porteur, jean], "60")

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    db.expire_all()
    assert participation_repository.get(db, relais.id).counts_for_tcn is False
    assert course_repository.get(db, course.id).tcn_count == 0


def test_apply_removes_the_club_member_rows_of_the_person(db, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    _licensed(db, jean, season=2025)
    _licensed(db, None, season=2024, nom="Dupont", prenom="JEAN")
    paul = _athlete(db, "MARTIN", "Paul")
    _licensed(db, paul, season=2025)

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    remaining = club_member_repository.list_season(db, 2025) + club_member_repository.list_season(db, 2024)
    assert [(m.nom, m.prenom) for m in remaining] == [("MARTIN", "Paul")]


@pytest.mark.parametrize(
    "label",
    [
        "DUPONT Jean + MARTIN Paul",
        "Paul Martin, Jean Dupont",
        "Jean DUPONT & Paul MARTIN",
        "DUPONT, Jean + MARTIN, Paul",
        "DUPONT + MARTIN Jean + Paul",
        "Jean Dupont,Paul Martin&Luc Roux",
        "Jean Dupont et Paul Martin",
        "DUPONT Jean - MARTIN Paul",
        "DUPONT Jean ; MARTIN Paul",
    ],
)
def test_named_hashes_split_teammates_joined_by_plus_comma_or_ampersand(label):
    """#1514 : chaque équipier d'un libellé joint par `+`, `,`, `&`, `;`, « et » ou « - » est reconnu."""
    hashes = opposition_service.named_hashes(label)

    assert identity_hash("DUPONT", "Jean") in hashes
    assert identity_hash("MARTIN", "Paul") in hashes


@pytest.mark.parametrize(
    ("label", "person"),
    [
        ("DUPONT, Jean", ("DUPONT", "Jean")),
        ("Anne-Marie DUPONT", ("DUPONT", "Anne-Marie")),
        ("LE GALL, Anne", ("LE GALL", "Anne")),
    ],
)
def test_named_hashes_keep_a_single_name_whole(label, person):
    """#1514 : une virgule « NOM, Prénom » ou un trait d'union ne coupe pas une personne en deux."""
    assert identity_hash(*person) in opposition_service.named_hashes(label)


@pytest.mark.parametrize(
    ("label", "someone_else"),
    [
        ("Anne-Marie DUPONT", ("DUPONT", "Marie")),
        ("DUPONT, Jean Martin", ("MARTIN", "Jean")),
    ],
)
def test_named_hashes_never_name_someone_from_a_fragment_of_one_name(label, someone_else):
    """#1514 : à l'import, une empreinte en trop anonymiserait la ligne d'une autre personne."""
    assert identity_hash(*someone_else) not in opposition_service.named_hashes(label)


def _merged(db, course, admin, absorbed_name=("DUPOMT", "Jean-Pierre")):
    """« DUPOMT Jean-Pierre » absorbed into « DUPONT Jean-Pierre »: its spelling lives on as a variant."""
    kept = _athlete(db, "DUPONT", "Jean-Pierre")
    absorbed = _athlete(db, *absorbed_name)
    _classer(db, course, kept, 12, "120")
    athlete_merge.merge_athletes(db, kept_id=kept.id, absorbed_id=absorbed.id, user_id=admin.id)
    return kept


@pytest.mark.parametrize("opposed_as", ["record", "old spelling"])
@pytest.mark.parametrize("published", [
    ("DUPOMT", "Jean-Pierre"), ("", "DUPOMT Jean-Pierre"), ("JEAN PIERRE", "Dupomt"),
])
def test_an_absorbed_spelling_stays_opposed(db, course, admin, opposed_as, published):
    kept = _merged(db, course, admin)
    who = {"athlete_id": kept.id} if opposed_as == "record" else {"nom": "DUPOMT", "prenom": "Jean-Pierre"}

    opposition_service.apply(db, admin, **who, requested_on=TODAY, today=TODAY)

    assert db.get(Athlete, kept.id) is None
    persister = _Persister(db, "https://www.klikego.com/resultats/x/2", set())
    persister.add(ScrapedResult(
        source_url="https://www.klikego.com/resultats/x/2", provider="klikego",
        athlete_name=published[0], athlete_firstname=published[1], bib_number="7",
        event_name="Triathlon de Vertou", event_date=date(2026, 7, 5), event_type="triathlon-m",
    ))
    persister.finalize()
    names = [f"{athlete.nom} {athlete.prenom}".lower() for athlete in db.query(Athlete).all()]
    assert not [name for name in names if "dupo" in name]
    assert opposition_service.names_opposed(db, *published)
    logged = str([entry.payload for entry in db.query(AdminActionLog).all()]).lower()
    assert "dupomt" not in logged and "dupont" not in logged
    assert db.query(AthleteAlias).count() == 0


def test_a_licensee_listed_under_an_absorbed_spelling_leaves_the_roster(db, course, admin):
    kept = _merged(db, course, admin)
    db.add(ClubMember(
        season=2026, licence_id="A1", nom="DUPOMT", prenom="Jean-Pierre", gender="M",
        link_status=LINK_AUTO, source=SOURCE_FFTRI,
    ))
    db.flush()

    opposition_service.apply(db, admin, athlete_id=kept.id, requested_on=TODAY, today=TODAY)

    assert db.query(ClubMember).count() == 0


def _with_variant(db, athlete, last, first):
    athlete_alias_repository.add(db, athlete_identity_keys(last, first), athlete.id)


def test_preview_names_the_records_reached_only_through_a_variant(db, course, admin):
    paul = _athlete(db, "MARTIN", "Paul")
    _with_variant(db, paul, "MARTIN", "Paule")
    paule = _athlete(db, "DURAND", "Paule")
    _classer(db, course, paul, 1, "1")

    assert opposition_service.preview(db, nom="MARTIN", prenom="Paule").variant_athletes == ["MARTIN Paul"]
    assert opposition_service.preview(db, athlete_id=paul.id).variant_athletes == []
    assert opposition_service.preview(db, athlete_id=paule.id).variant_athletes == []


def test_a_name_corrected_without_a_merge_stays_opposed(db, course, admin):
    jean = _athlete(db, "DUPOMT", "Jean")
    admin_actions.update_athlete(db, athlete_id=jean.id, fields={"nom": "DUPONT"}, user_id=admin.id)

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert opposition_service.names_opposed(db, "DUPOMT", "Jean")
    assert "dupomt" not in str([entry.payload for entry in db.query(AdminActionLog).all()]).lower()


@pytest.mark.parametrize("locked", [False, True])
def test_the_source_spelling_of_a_result_is_opposed_unless_an_admin_chose_the_record(db, course, admin, locked):
    jean = _athlete(db, "DUPONT", "Jean")
    row = _classer(db, course, jean, 1, "1")
    row.source_identity_key, row.athlete_locked = "dupomt|jean", locked
    db.flush()

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert opposition_service.names_opposed(db, "DUPOMT", "Jean") is not locked


def test_a_licensee_attached_under_another_spelling_does_not_come_back(db, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    db.add(ClubMember(
        season=2026, licence_id="A1", nom="DUPOMT", prenom="Jean", gender="M", athlete_id=jean.id,
        link_status=LINK_AUTO, source=SOURCE_FFTRI,
    ))
    db.flush()

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert opposition_service.names_opposed(db, "DUPOMT", "Jean")


def test_an_extra_spelling_never_removes_someone_else(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    _classer(db, course, jean, 1, "1").source_identity_key = "martin|paul"
    paul = _athlete(db, "MARTIN", "Paul")
    db.add(ClubMember(
        season=2026, licence_id="B2", nom="MARTIN", prenom="Paul", gender="M",
        link_status=LINK_AUTO, source=SOURCE_FFTRI,
    ))
    db.flush()

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert db.get(Athlete, paul.id) is not None
    assert db.query(ClubMember).count() == 1


def test_a_one_word_variant_names_no_one_else(db, course, admin):
    jean = _athlete(db, "DUPONT", "Jean")
    _with_variant(db, jean, "DUPONT", "")
    team = _athlete(db, "DUPONT / MARTIN", "")

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert db.get(Athlete, team.id) is not None
    assert not opposition_service.names_opposed(db, "DUPONT", "")


_WHOLE_NAMES = [("DUPOMT JEAN", ""), ("", "Jean Dupomt")]


@pytest.mark.parametrize("nom, prenom", _WHOLE_NAMES)
def test_a_merged_whole_name_in_one_field_stays_opposed(db, course, admin, nom, prenom):
    jean = _athlete(db, "DUPONT", "Jean")
    _with_variant(db, jean, nom, prenom)

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert opposition_service.names_opposed(db, nom, prenom)


@pytest.mark.parametrize("nom, prenom", _WHOLE_NAMES)
def test_a_corrected_whole_name_in_one_field_stays_opposed(db, admin, nom, prenom):
    jean = _athlete(db, nom, prenom)
    admin_actions.update_athlete(db, athlete_id=jean.id, fields={"nom": "DUPONT", "prenom": "Jean"}, user_id=admin.id)

    opposition_service.apply(db, admin, athlete_id=jean.id, requested_on=TODAY, today=TODAY)

    assert opposition_service.names_opposed(db, nom, prenom)
    assert "dupomt" not in str([entry.payload for entry in db.query(AdminActionLog).all()]).lower()


def test_a_comma_separated_relay_names_its_member_under_the_record_key():
    assert identity_hash("jeanletestec", "") in opposition_service.named_hashes("Jean LE TESTEC, Paul MARTIN")

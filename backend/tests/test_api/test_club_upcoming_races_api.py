"""`GET /club/upcoming-races`: members who agreed to show their target race (#1955)."""
from datetime import date, datetime

import pytest

from app.core.identity import identity_hashes
from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.course import Course
from app.models.course_published_identity import CoursePublishedIdentity
from app.models.member_email import SOURCE_MANUAL, MemberEmail
from app.models.member_request import MemberRequest
from app.models.organisation import Organisation
from app.models.participation import Participation, ParticipationTeammate
from app.models.personal_profile import PersonalProfile
from app.models.season_goal import SeasonGoal
from app.models.user import User
from app.repositories import opposition_repository
from app.services import opposition_service

URL = "/api/v1/club/upcoming-races"
RACE_DAY = date(2027, 5, 10)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(opposition_service, "utcnow", lambda: datetime(2027, 3, 1, 12, 0, 0))


@pytest.fixture
def prepares(db_session):
    """A member, their claimed record and their race goal."""

    def _create(nom, *, race_name="Tri de Nantes", race_date=RACE_DAY, birth_date=date(1990, 1, 1), accounts=1,
                member_season=2026, **goal):
        athlete = Athlete(nom=nom, prenom="Alex", birth_date=birth_date)
        db_session.add(athlete)
        db_session.flush()
        users = [
            User(email=f"{nom.lower()}{i}@exemple.fr", display_name=nom, athlete_id=athlete.id)
            for i in range(accounts)
        ]
        db_session.add_all(users)
        db_session.add_all([
            MemberEmail(email=user.email, season=member_season, source=SOURCE_MANUAL) for user in users
        ])
        db_session.flush()
        db_session.add(SeasonGoal(**{
            "user_id": users[0].id, "season": 2026, "kind": "race", "race_name": race_name,
            "race_date": race_date, "shared_with_club": True, **goal,
        }))
        db_session.commit()
        return athlete

    return _create


def _result(db_session, athlete, category, *, race="Tri passé", relay_race=False, day=date(2026, 6, 1), **fields):
    course = Course(name=race, event_date=day, event_type="triathlon-m", is_relay=relay_race)
    db_session.add(course)
    db_session.flush()
    db_session.add(Participation(athlete_id=athlete.id, course_id=course.id, category=category, **fields))
    db_session.commit()


def _shown(client):
    return {athlete["nom"] for race in client.get(URL).json() for athlete in race["athletes"]}


def test_two_spellings_of_a_race_are_one_line_and_races_come_in_date_order(client, prepares):
    prepares("Later", race_name="Tri de Vannes", race_date=date(2027, 6, 1))
    second = prepares("Zed", race_name="Triathlon de Saint-Nazaire")
    first = prepares("Abel", race_name="triathlon de  Saint Nazaire")

    races = client.get(URL).json()

    assert [race["race_name"] for race in races] == ["Triathlon de Saint-Nazaire", "Tri de Vannes"]
    assert races[0] == {
        "race_name": "Triathlon de Saint-Nazaire", "race_date": "2027-05-10",
        "athletes": [
            {"id": first.id, "nom": "Abel", "prenom": "Alex"}, {"id": second.id, "nom": "Zed", "prenom": "Alex"},
        ],
    }


def test_the_same_name_on_another_date_is_another_race(client, prepares):
    prepares("A")
    prepares("B", race_date=date(2027, 5, 11))

    assert len(client.get(URL).json()) == 2


@pytest.mark.parametrize("goal", [
    {"shared_with_club": False, "public": True}, {"race_date": date(2027, 2, 28)}, {"accounts": 2},
])
def test_no_consent_a_past_race_or_a_shared_record_is_not_shown(client, prepares, goal):
    prepares("Hidden", **goal)

    assert client.get(URL).json() == []


def test_a_former_member_is_not_shown(client, prepares):
    prepares("Former", member_season=2024)
    prepares("Current")

    assert _shown(client) == {"Current"}


def test_a_race_is_still_shown_on_its_day(client, prepares):
    prepares("Today", race_date=date(2027, 3, 1))

    assert _shown(client) == {"Today"}


def test_a_minor_is_never_shown(client, prepares, db_session):
    """A known birth date beats an adult category; the 18th birthday counts."""
    minor = prepares("Minor", birth_date=date(2009, 3, 2))
    _result(db_session, minor, "S1M")
    prepares("Adult", birth_date=date(2009, 3, 1))

    assert _shown(client) == {"Adult"}


@pytest.mark.parametrize(("category", "fields", "shown"), [
    ("S3M", {}, True),
    ("CAM", {}, False),
    (None, {}, False),
    ("S3M", {"is_relay": True}, False),
    ("S3M", {"is_pending_validation": True}, False),
    ("S3M", {"relay_race": True}, False),
    ("SE", {"race": "Triathlon Jeunes 8-11 ans"}, False),
    ("SENIOR", {"race": "Duo parents-enfants"}, False),
])
def test_without_a_birth_date_a_validated_solo_adult_category_is_needed(
    client, prepares, db_session, category, fields, shown
):
    _result(db_session, prepares("Unknown", birth_date=None), category, **fields)

    assert _shown(client) == ({"Unknown"} if shown else set())


@pytest.mark.parametrize("category", [
    "CAM", "MIM", "JUF", "Cadette", "U18", "M JUNIOR", "JH", "CF", "MCA", "FJU", "F CADET", "M16-19", "MPM", "P", "Catégorie 7",
])
@pytest.mark.parametrize("day", [date(2024, 6, 1), date(2026, 9, 1)])
def test_a_label_not_known_to_be_adult_beats_an_adult_one(client, prepares, db_session, category, day):
    """A parent and a child of the same name share one record."""
    athlete = prepares("Namesake", birth_date=None)
    _result(db_session, athlete, "V2M")
    _result(db_session, athlete, category, race="Autre", day=day)

    assert _shown(client) == set()


@pytest.mark.parametrize("category", ["M SENIOR", "F VETERAN", "MA2", "MSE", "SH", "V1 – H", "M45-49", "M18-24", "S1M"])
def test_real_adult_labels_are_a_proof(client, prepares, db_session, category):
    athlete = prepares("Adult", birth_date=None)
    _result(db_session, athlete, category)
    for ageless in (None, "-", "REX", "Relais mixte"):
        _result(db_session, athlete, ageless, race=f"Autre {ageless}", is_relay=True)

    assert _shown(client) == {"Adult"}


@pytest.mark.parametrize(("category", "fields"), [
    ("CA", {"is_relay": True}),
    ("CAM", {"is_pending_validation": True}),
    (None, {"race": "Triathlon Jeunes 8-11 ans"}),
    ("SE", {"race": "Triathlon Jeunes 8-11 ans"}),
    (None, {"race": "Duo parents-enfants"}),
])
def test_a_doubt_from_any_result_beats_an_adult_one(client, prepares, db_session, category, fields):
    athlete = prepares("Namesake", birth_date=None)
    _result(db_session, athlete, "V2M")
    _result(db_session, athlete, category, **{"race": "Autre", **fields})

    assert _shown(client) == set()


@pytest.mark.parametrize("category", [None, "DUO", "SE"])
@pytest.mark.parametrize("race", [
    "Demi-finale triathlon cadets centre-ouest", "Europe Triathlon Junior Cup", "Course 16-19 ans",
    "Triathlon U18", "Duathlon (nés 2009-2010)",
])
def test_a_cadet_or_junior_race_is_a_doubt(client, prepares, db_session, race, category):
    """The import filter stops at under 16: these races are stored."""
    athlete = prepares("Namesake", birth_date=None)
    _result(db_session, athlete, "V2M")
    _result(db_session, athlete, category, race=race)

    assert _shown(client) == set()


def test_a_race_open_to_adults_too_is_settled_by_the_category(client, prepares, db_session):
    race = "Championnat Normandie Cadets,Juniors,Seniors, Masters"
    _result(db_session, prepares("Adult", birth_date=None), "S3M", race=race)
    unknown = prepares("Unknown", birth_date=None)
    _result(db_session, unknown, "S3M", race="Autre")
    _result(db_session, unknown, None, race=race, day=date(2025, 6, 1))

    assert _shown(client) == {"Adult"}


def test_a_youth_relay_run_as_a_teammate_is_a_doubt(client, prepares, db_session):
    athlete = prepares("Namesake", birth_date=None)
    _result(db_session, athlete, "V2M")
    captain = Athlete(nom="Captain", prenom="Zoé")
    db_session.add(captain)
    db_session.flush()
    _result(db_session, captain, "CA", race="Relais", is_relay=True)
    relay = db_session.query(Participation).filter_by(athlete_id=captain.id).one()
    db_session.add(ParticipationTeammate(participation_id=relay.id, athlete_id=athlete.id, position=1))
    db_session.commit()

    assert _shown(client) == set()


def test_a_race_renamed_by_an_admin_keeps_its_published_youth_name(client, prepares, db_session):
    _result(db_session, prepares("Renamed", birth_date=None), "SE")
    course = db_session.query(Course).one()
    for name in ("Course des enfants", "Course nature"):
        db_session.add(CoursePublishedIdentity(
            course_id=course.id, url="https://example.org", name=name, event_type="triathlon-m",
            is_relay=False, corrected_fields=["name"],
        ))
    db_session.commit()

    assert _shown(client) == set()


@pytest.mark.parametrize("record_birth_date", [None, date(1990, 1, 1)])
@pytest.mark.parametrize("source", ["membership request", "youth section"])
def test_a_minor_birth_date_known_elsewhere_wins(client, prepares, db_session, source, record_birth_date):
    athlete = prepares("Elsewhere", birth_date=record_birth_date)
    _result(db_session, athlete, "S3M")
    assert _shown(client) == {"Elsewhere"}
    organisation = db_session.query(Organisation).first() or Organisation(slug="club", name="Club")
    db_session.add(organisation)
    db_session.flush()
    person = {
        "organisation_id": organisation.id, "first_name": "Alex", "last_name": "Elsewhere",
        "birth_date": date(2009, 3, 2),
    }
    if source == "youth section":
        db_session.add(PersonalProfile(**person))
    else:
        user = db_session.query(User).filter_by(athlete_id=athlete.id).one()
        db_session.add(MemberRequest(user_id=user.id, status="rejected", **person))
    db_session.commit()

    assert _shown(client) == set()


@pytest.mark.parametrize(("last_name", "birth_date"), [("Former", date(2010, 1, 1)), ("Current", None)])
def test_the_youth_section_is_matched_on_merged_names_and_without_a_date(
    client, prepares, db_session, last_name, birth_date
):
    athlete = prepares("Current", birth_date=None)
    _result(db_session, athlete, "S3M")
    organisation = db_session.query(Organisation).first() or Organisation(slug="club", name="Club")
    db_session.add(organisation)
    db_session.flush()
    db_session.add_all([
        AthleteAlias(last_name_key="former", first_name_key="alex", athlete_id=athlete.id),
        PersonalProfile(
            organisation_id=organisation.id, first_name="Alex", last_name=last_name, birth_date=birth_date
        ),
    ])
    db_session.commit()

    assert _shown(client) == set()


def test_a_team_record_is_not_shown(client, prepares):
    prepares("Dupont Jean / Dupont Leo")

    assert _shown(client) == set()


def test_an_opposed_or_anonymised_person_is_never_shown(client, prepares, db_session, administrateur):
    prepares("Opposed")
    prepares("Anonyme 12-d3").prenom = ""
    opposition_repository.create(
        db_session, identity_hash=min(identity_hashes("Opposed", "Alex")), requested_on=date(2027, 1, 1),
        applied_by_user_id=administrateur.id,
    )
    db_session.commit()

    assert _shown(client) == set()

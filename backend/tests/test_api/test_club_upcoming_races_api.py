"""`GET /club/upcoming-races`: members who agreed to show their target race (#1955)."""
from datetime import date, datetime

import pytest

from app.core.identity import identity_hashes
from app.models.athlete import Athlete
from app.models.course import Course
from app.models.participation import Participation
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
                **goal):
        athlete = Athlete(nom=nom, prenom="Alex", birth_date=birth_date)
        db_session.add(athlete)
        db_session.flush()
        users = [
            User(email=f"{nom.lower()}{i}@exemple.fr", display_name=nom, athlete_id=athlete.id)
            for i in range(accounts)
        ]
        db_session.add_all(users)
        db_session.flush()
        db_session.add(SeasonGoal(**{
            "user_id": users[0].id, "season": 2026, "kind": "race", "race_name": race_name,
            "race_date": race_date, "shared_with_club": True, **goal,
        }))
        db_session.commit()
        return athlete

    return _create


def _result(db_session, athlete, category, **fields):
    course = Course(name="Tri passé", event_date=date(2026, 6, 1), event_type="triathlon-m")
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
])
def test_without_a_birth_date_a_validated_solo_adult_category_is_needed(
    client, prepares, db_session, category, fields, shown
):
    _result(db_session, prepares("Unknown", birth_date=None), category, **fields)

    assert _shown(client) == ({"Unknown"} if shown else set())


def test_an_opposed_or_anonymised_person_is_never_shown(client, prepares, db_session, administrateur):
    prepares("Opposed")
    prepares("Anonyme 12-d3").prenom = ""
    opposition_repository.create(
        db_session, identity_hash=min(identity_hashes("Opposed", "Alex")), requested_on=date(2027, 1, 1),
        applied_by_user_id=administrateur.id,
    )
    db_session.commit()

    assert _shown(client) == set()

"""Youth of other clubs in an imported youth heat are stored anonymous (#1906)."""
import logging
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import event

from app.core import counter_scope
from app.core.athlete_identity import athlete_identity_keys
from app.core.club import canonical_club_key
from app.core.time import utcnow
from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.athlete_known_club import AthleteKnownClub
from app.models.challenge import Challenge, ChallengeCourse, ChallengeResult
from app.models.club_member import LINK_MANUAL, LINK_UNLINKED, ClubMember
from app.models.course import Course
from app.models.course_published_identity import CoursePublishedIdentity
from app.models.participation import Participation
from app.models.season_validation import SeasonValidation
from app.models.user import User
from app.models.volunteer_action import VolunteerAction
from app.repositories import (
    athlete_repository,
    course_source_repository,
    participation_repository,
    tcn_count_repository,
    user_repository,
)
from app.scrapers.base import ScrapedResult
from app.scrapers.sportinnovation import _merge_duo_teams
from app.services import admin_actions, import_persistence, manual_work, quality, youth_anonymity

URL = "https://exemple.fr/resultats"
TCN = "TRIATHLON CLUB NANTAIS"
YOUTH_HEAT = "Tri A - Poussins"


def _row(bib, nom, prenom="Alix", club="BLAIN TRI", **fields) -> ScrapedResult:
    fields.setdefault("event_name", YOUTH_HEAT)
    fields.setdefault("category", "PO")
    fields.setdefault("event_date", date(2026, 6, 1))
    fields.setdefault("source_url", URL)
    return ScrapedResult(
        provider="timepulse", athlete_name=nom, athlete_firstname=prenom, bib_number=bib,
        event_type="triathlon-xs", total_time="00:20:00", rank_overall=int(bib or 9), club=club,
        raw_data={"nom": f"{nom} {prenom}", "naissance": "2018-02-03"}, **fields,
    )


@pytest.fixture(autouse=True)
def _tcn_is_ambiguous():
    """As the migrations leave it in a real base (#1206); conftest restores the registry."""
    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(), club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )


def _persist(db, *rows, url=URL):
    return import_persistence.persist_results(db, url, list(rows))


@contextmanager
def _as_before(monkeypatch):
    """Rows as imports stored them before #1906."""
    with monkeypatch.context() as before:
        before.setattr(
            youth_anonymity.ClubYouth, "apply",
            lambda self, course, row, existing, **kwargs: youth_anonymity.Decision(row),
        )
        before.setattr(youth_anonymity, "anonymise_course", lambda *args: (0, 0, 0, []))
        yield


def _teammate_names(db, bib):
    return [name for _, name, _ in _teammates(db, _by_bib(db, bib))]


def _names(db):
    return sorted(f"{a.nom}|{a.prenom}" for a in db.query(Athlete))


def _by_bib(db, bib):
    return db.query(Participation).filter_by(bib_number=bib).one()


def _licensee(db, nom, prenom, season=2025):
    db.add(ClubMember(season=season, nom=nom, prenom=prenom, link_status=LINK_UNLINKED, source="file"))
    db.flush()


def _stored_text(db) -> str:
    rows = db.query(Participation).all()
    return " ".join(
        [*_names(db)]
        + [f"{p.club} {p.category} {p.team_name} {p.raw_data} {p.source_identity_key}" for p in rows]
    ).lower()


def _assert_anonymous(db, participation):
    assert participation.athlete.nom.startswith("Anonyme ") and participation.athlete.prenom == ""
    assert not (participation.club or participation.category or participation.raw_data or participation.team_name)


def test_another_club_youth_keeps_rank_and_time_but_no_name(db_session, caplog):
    caplog.set_level(logging.DEBUG, logger="app")

    _persist(
        db_session,
        _row("1", "NANTAIS", "Noa", club=TCN),
        _row("2", "ETRANGER", "Zoe"),
        _row("3", "SANSCLUB", "Lou", club=""),
        _row("4", "HOMONYME", "Max", club="TCN"),
        _row("", "SANSDOSSARD", "Tom"),
    )

    for bib in ("2", "3", "4"):
        row = _by_bib(db_session, bib)
        _assert_anonymous(db_session, row)
        assert (row.rank_overall, row.total_time) == (int(bib), "00:20:00")
    assert _by_bib(db_session, "1").athlete.nom == "NANTAIS"
    assert db_session.query(Participation).count() == 4
    for name in ("etranger", "sansclub", "homonyme", "sansdossard"):
        assert name not in _stored_text(db_session)
        assert name not in caplog.text.lower()


def test_a_youth_licensee_is_recognised_without_the_club_label(db_session):
    _licensee(db_session, "Licencie", "Sam")
    _licensee(db_session, "Ailleurs", "Eli")
    _licensee(db_session, "Ancien", "Ana", season=2023)

    _persist(
        db_session,
        _row("1", "NANTAIS", "Noa", club=TCN),
        _row("2", "LICENCIE", "Sam", club=""),
        # A namesake published under another club is another person.
        _row("3", "AILLEURS", "Eli"),
        _row("4", "ANCIEN", "Ana", club=""),
    )

    assert _by_bib(db_session, "2").athlete.nom == "LICENCIE"
    _assert_anonymous(db_session, _by_bib(db_session, "3"))
    _assert_anonymous(db_session, _by_bib(db_session, "4"))


def test_adults_are_untouched_and_a_youth_category_of_an_adult_heat_is_anonymised(db_session):
    _persist(
        db_session,
        _row("1", "ADULTE", "Ada", event_name="Tri A", category="SEM"),
        _row("2", "ENFANT", "Eve", event_name="Tri A", category="PU"),
    )

    assert _by_bib(db_session, "1").athlete.nom == "ADULTE"
    assert _by_bib(db_session, "1").club == "BLAIN TRI"
    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_a_mixed_relay_names_only_the_club_youth(db_session):
    _licensee(db_session, "Licencie", "Sam")
    relay = _row(
        "7", "LICENCIE Sam / ETRANGER Zoe", "", club="", is_relay=True,
        teammates=(("LICENCIE", "Sam"), ("ETRANGER", "Zoe")), team_name="Zoe et Sam",
    )

    _persist(db_session, relay)
    _persist(db_session, relay)

    row = db_session.query(Participation).one()
    names = [name for _, name, _ in _teammates(db_session, row)]
    assert names[0] == "LICENCIE" and names[1].startswith("Anonyme ")
    assert "etranger" not in _stored_text(db_session) and "zoe" not in _stored_text(db_session)


def _teammates(db, row):
    return [(link.athlete.prenom, link.athlete.nom, link.position) for link in
            sorted(row.teammate_links, key=lambda link: link.position)]


def test_a_rescrape_is_stable_and_anonymises_what_was_stored_before(db_session, monkeypatch):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe")]
    with _as_before(monkeypatch):
        _persist(db_session, *rows)
    assert _by_bib(db_session, "2").athlete.nom == "ETRANGER"

    _persist(db_session, *rows)
    first = _by_bib(db_session, "2").athlete_id
    _persist(db_session, *rows)

    assert db_session.query(Participation).count() == 2
    assert _by_bib(db_session, "2").athlete_id == first
    assert len(_names(db_session)) == 2
    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_a_youth_who_joins_the_club_later_is_named_only_for_their_season(db_session):
    _licensee(db_session, "Autre", "Personne")
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "NOUVEAU", "Nil", club="")]
    _persist(db_session, *rows)

    _licensee(db_session, "Nouveau", "Nil", season=2026)
    _persist(db_session, *rows)
    _assert_anonymous(db_session, _by_bib(db_session, "2"))

    _licensee(db_session, "Nouveau", "Nil", season=2025)
    _persist(db_session, *rows)
    assert _by_bib(db_session, "2").athlete.nom == "NOUVEAU"


def test_a_challenge_line_of_a_named_youth_is_anonymised_too(db_session, monkeypatch):
    with _as_before(monkeypatch):
        _persist(db_session, _row("2", "ETRANGER", "Zoe"))
    row = _by_bib(db_session, "2")
    challenge = Challenge(name="Challenge", event_date=date(2026, 6, 1))
    db_session.add(challenge)
    db_session.flush()
    db_session.add(ChallengeCourse(challenge_id=challenge.id, course_id=row.course_id))
    db_session.add(ChallengeResult(
        challenge_id=challenge.id, athlete_id=row.athlete_id, bib_number="2", raw_data={"nom": "ETRANGER Zoe"}
    ))
    db_session.flush()

    youth_anonymity.anonymise_stored(db_session)

    line = db_session.query(ChallengeResult).one()
    assert line.athlete.nom.startswith("Anonyme ") and not line.raw_data
    assert not any("ETRANGER" in name for name in _names(db_session))


def test_the_stored_sweep_counts_and_can_be_replayed(db_session, monkeypatch):
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("", "ETRANGER", "Zoe"))

    first = youth_anonymity.anonymise_stored(db_session)
    second = youth_anonymity.anonymise_stored(db_session)

    assert (first.courses, first.results, first.athletes_deleted) == (1, 1, 1)
    assert (second.courses, second.results, second.athletes_deleted) == (0, 0, 0)
    assert participation_repository.count_all(db_session) == 2


def test_a_rescrape_that_reveals_a_youth_category_anonymises_the_stored_row(db_session):
    _persist(db_session, _row("2", "ETRANGER", "Zoe", event_name="Tri A", category=""))

    _persist(db_session, _row("2", "ETRANGER", "Zoe", event_name="Tri A", category="PO"))

    _assert_anonymous(db_session, _by_bib(db_session, "2"))
    assert "etranger" not in _stored_text(db_session)


def test_the_sweep_blanks_the_raw_row_of_an_already_anonymous_youth(db_session, monkeypatch):
    with _as_before(monkeypatch):
        _persist(db_session, _row("2", "Anonyme 1-2", ""))

    youth_anonymity.anonymise_stored(db_session)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def _linked(db, athlete, *, nom=None, prenom=None, season=2025):
    db.add(ClubMember(
        season=season, nom=nom or athlete.nom, prenom=prenom or athlete.prenom, athlete_id=athlete.id,
        link_status=LINK_MANUAL, source="file",
    ))
    db.flush()


def _athlete(db, nom, prenom="Alix"):
    athlete = Athlete(nom=nom, prenom=prenom)
    db.add(athlete)
    db.flush()
    return athlete


@pytest.mark.parametrize("season", [2025, 2023])
def test_a_record_linked_to_a_licensee_stays_named(db_session, monkeypatch, season):
    """Another spelling on the list; with no list for the race season, any season counts."""
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "DUPONT", "Jean", club="")]
    with _as_before(monkeypatch):
        _persist(db_session, *rows)
    _linked(db_session, _by_bib(db_session, "2").athlete, prenom="Jean-Marie", season=season)

    youth_anonymity.anonymise_stored(db_session)
    _persist(db_session, *rows)

    assert _by_bib(db_session, "2").athlete.nom == "DUPONT"


def test_a_result_reassigned_by_an_admin_stays_named(db_session, monkeypatch):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "DUPOMT", "Jaen", club="")]
    with _as_before(monkeypatch):
        _persist(db_session, *rows)
    row = _by_bib(db_session, "2")
    row.athlete, row.athlete_locked = _athlete(db_session, "DUPONT", "Jean"), True
    db_session.flush()

    youth_anonymity.anonymise_stored(db_session)
    _persist(db_session, *rows)

    assert _by_bib(db_session, "2").athlete.nom == "DUPONT"


def test_a_relay_composed_by_an_admin_stays_named(db_session, monkeypatch):
    rows = [
        _row("1", "LES NANTAIS", "", club=TCN, is_relay=True),
        _row("7", "LES REQUINS", "", club="", is_relay=True),
    ]
    with _as_before(monkeypatch):
        _persist(db_session, *rows)
    team = [_athlete(db_session, "EQUIPIER", "Sam"), _athlete(db_session, "EQUIPIER", "Lou")]
    admin_actions.set_teammates(
        db_session, participation_id=_by_bib(db_session, "7").id, teammates=[a.id for a in team],
        user_id=user_repository.create(db_session, email="admin@example.org", display_name="Admin").id,
    )

    youth_anonymity.anonymise_stored(db_session)
    _persist(db_session, *rows)

    assert _teammate_names(db_session, "7") == ["EQUIPIER", "EQUIPIER"]


def test_an_attached_record_under_the_ambiguous_label_stays_named(db_session, monkeypatch):
    """What the club counter counts (#1206), account or not."""
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "MEMBRE", "Sam", club="TCN"))
        _persist(
            db_session, _row("5", "MEMBRE", "Sam", club=TCN, event_name="Tri B - Poussins", source_url=URL + "b"),
            url=URL + "b",
        )

    youth_anonymity.anonymise_stored(db_session)

    row = _by_bib(db_session, "2")
    assert row.athlete.nom == "MEMBRE" and row.counts_for_tcn


@pytest.mark.parametrize("category", ["S3M", "V1F", "SEM", "M2H", "MIX"])
def test_an_adult_category_beats_the_race_name(db_session, category):
    name = "Relais S" if category == "MIX" else "Triathlon des Minimes - La Rochelle"
    _persist(
        db_session,
        _row("1", "NANTAIS", "Noa", club=TCN, event_name=name, category=category),
        _row("2", "ADULTE", "Ada", event_name=name, category=category),
    )

    assert _by_bib(db_session, "2").athlete.nom == "ADULTE"


def test_two_races_never_share_an_anonymous_record(db_session):
    for race in (1, 12):
        db_session.add(Course(
            id=race, name=f"Tri {race} - Poussins", event_date=date(2026, 6, race), event_type="triathlon-xs"
        ))
    db_session.flush()
    for race, bib in ((1, "23"), (12, "3")):
        heat = {"event_name": f"Tri {race} - Poussins", "event_date": date(2026, 6, race), "source_url": f"{URL}{race}"}
        _persist(
            db_session, _row("1", "NANTAIS", "Noa", club=TCN, **heat), _row(bib, "ETRANGER", **heat),
            url=f"{URL}{race}",
        )

    assert _by_bib(db_session, "23").athlete_id != _by_bib(db_session, "3").athlete_id


def test_an_anonymous_record_stored_before_is_kept_on_rescrape(db_session):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe")]
    _persist(db_session, *rows)
    old = _by_bib(db_session, "2").athlete
    old.nom = f"Anonyme {_by_bib(db_session, '2').course_id}-2"
    db_session.flush()

    _persist(db_session, *rows)

    assert _by_bib(db_session, "2").athlete_id == old.id
    assert len(_names(db_session)) == 2


def test_a_record_shared_by_a_past_collision_is_split_on_rescrape(db_session):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe")]
    _persist(db_session, *rows)
    shared = _by_bib(db_session, "2").athlete
    shared.nom = "Anonyme 99-2"
    _by_bib(db_session, "2").source_identity_key = "anonyme992|"
    other = Course(name="Autre", event_date=date(2026, 5, 1), event_type="triathlon-xs")
    db_session.add(other)
    db_session.flush()
    db_session.add(Participation(athlete_id=shared.id, course_id=other.id, bib_number="92"))
    db_session.flush()
    db_session.expire_all()

    _persist(db_session, *rows)

    assert _by_bib(db_session, "2").athlete_id != shared.id
    assert _by_bib(db_session, "92").athlete_id == shared.id


def test_a_course_renamed_to_a_youth_name_by_an_admin_is_judged_on_that_name(db_session):
    rows = [
        _row("1", "NANTAIS", "Noa", club=TCN, event_name="Course 1", category=""),
        _row("2", "ETRANGER", "Zoe", event_name="Course 1", category=""),
    ]
    _persist(db_session, *rows)
    course = db_session.query(Course).one()
    course.name = "Course des Poussins"
    db_session.add(CoursePublishedIdentity(
        course_id=course.id, url=URL, name="Course 1", event_date=date(2026, 6, 1),
        event_type="triathlon-xs", is_relay=False, corrected_fields=["name"],
    ))
    db_session.flush()

    _persist(db_session, *rows)

    assert db_session.query(Course).count() == 1
    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_the_season_is_the_one_of_the_corrected_date(db_session):
    _licensee(db_session, "Licencie", "Sam", season=2026)
    published = date(2026, 8, 30)
    course = Course(name=YOUTH_HEAT, event_date=date(2026, 9, 6), event_type="triathlon-xs")
    db_session.add(course)
    db_session.flush()
    db_session.add(CoursePublishedIdentity(
        course_id=course.id, url=URL, name=YOUTH_HEAT, event_date=published,
        event_type="triathlon-xs", is_relay=False, corrected_fields=["event_date"],
    ))
    db_session.flush()

    _persist(
        db_session, _row("1", "NANTAIS", "Noa", club=TCN, event_date=published),
        _row("2", "LICENCIE", "Sam", club="", event_date=published),
    )

    assert _by_bib(db_session, "2").athlete.nom == "LICENCIE"


def test_an_anonymous_row_is_not_renamed_when_the_youth_category_disappears(db_session):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN, event_name="Tri A"), _row("2", "ETRANGER", "Zoe", event_name="Tri A")]
    _persist(db_session, *rows)

    _persist(db_session, rows[0], _row("2", "ETRANGER", "Zoe", event_name="Tri A", category=""))

    _assert_anonymous(db_session, _by_bib(db_session, "2"))
    assert "etranger" not in _stored_text(db_session)


def test_a_duo_partner_without_club_does_not_inherit_the_other_one(db_session, monkeypatch):
    def duo():
        heat = {"event_name": "Swimrun Duo - Poussins"}
        return _merge_duo_teams(
            [_row("7", "NANTAIS", "Noa", club=TCN, **heat), _row("7", "ETRANGER", "Zoe", club="", **heat)],
            "Swimrun Duo",
        )

    with _as_before(monkeypatch):
        _persist(db_session, *duo())

    _persist(db_session, *duo())

    assert _teammate_names(db_session, "7")[0] == "NANTAIS"
    assert "etranger" not in _stored_text(db_session)
    assert _by_bib(db_session, "7").counts_for_tcn


def test_a_bibless_relay_keeps_the_result_of_its_club_youth(db_session):
    _licensee(db_session, "Licencie", "Sam")

    _persist(
        db_session, _row("1", "NANTAIS", "Noa", club=TCN, is_relay=True),
        _row("", "LICENCIE Sam / ETRANGER Zoe", "", club="", is_relay=True),
    )

    assert "LICENCIE|Sam" in _names(db_session)
    assert "etranger" not in _stored_text(db_session)


def test_a_teammate_licensed_later_is_named_again(db_session):
    _licensee(db_session, "Licencie", "Sam")
    rows = [
        _row("1", "NANTAIS", "Noa", club=TCN, is_relay=True),
        _row("7", "LICENCIE Sam / NOUVEAU Nil", "", club="", is_relay=True),
    ]
    _persist(db_session, *rows)

    _licensee(db_session, "Nouveau", "Nil")
    _persist(db_session, *rows)

    assert _teammate_names(db_session, "7") == ["LICENCIE", "NOUVEAU"]
    assert not any(name.startswith("Anonyme ") for name in _names(db_session))


def _challenge(people):
    return [
        _row(bib, nom, "Zoe", club=club, category=category, event_name=heat)
        for heat in ("Tri A - Poussins", "Course A - Poussins", "Challenge Poussins")
        for bib, nom, club, category in people
    ]


_YOUTH_CHALLENGE = [("1", "NANTAIS", TCN, "PO")] + [
    (str(i), f"ETRANGER{letter}", "BLAIN TRI", "PO") for i, letter in enumerate("BCDE", start=2)
]
_MIXED_CHALLENGE = [(str(i), f"ADULTE{letter}", "BLAIN TRI", "SEM") for i, letter in enumerate("ABCDEFGH", start=1)] + [
    ("9", "NANTAIS", TCN, "PO"), ("10", "ETRANGERA", "BLAIN TRI", "PO"), ("11", "ETRANGERB", "BLAIN TRI", "PO"),
]


@pytest.mark.parametrize("people", [_YOUTH_CHALLENGE, _MIXED_CHALLENGE], ids=["youth", "mixed"])
@pytest.mark.parametrize("stored_before", [False, True])
def test_a_challenge_is_matched_before_its_youth_are_masked(db_session, monkeypatch, people, stored_before):
    if stored_before:
        with _as_before(monkeypatch):
            _persist(db_session, *_challenge(people))

    _persist(db_session, *_challenge(people))
    _persist(db_session, *_challenge(people))

    assert (db_session.query(Challenge).count(), db_session.query(Course).count()) == (1, 2)
    lines = db_session.query(ChallengeResult).all()
    assert len(lines) == len(people)
    assert not any(line.raw_data for line in lines if line.athlete.nom.startswith("Anonyme "))
    assert "etranger" not in _stored_text(db_session)


@pytest.mark.parametrize("keeper", ["account", None])
def test_an_emptied_record_loses_its_variants_unless_an_account_holds_it(db_session, monkeypatch, keeper):
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe"))
    record = _by_bib(db_session, "2").athlete_id
    db_session.add(AthleteAlias(athlete_id=record, last_name_key="etrangerr", first_name_key="zoe"))
    db_session.add(AthleteKnownClub(athlete_id=record, club_key="blain tri"))
    if keeper:
        db_session.add(User(email="compte@example.org", display_name="Compte", athlete_id=record))
    db_session.flush()

    outcome = youth_anonymity.anonymise_stored(db_session)

    kept = 1 if keeper else 0
    assert (outcome.athletes_deleted, outcome.athletes_kept) == (1 - kept, kept)
    assert db_session.query(AthleteAlias).count() == kept
    assert db_session.query(AthleteKnownClub).count() == kept


def test_the_log_of_a_source_switch_does_not_name_another_club_youth(db_session, monkeypatch):
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe"))
    row = _by_bib(db_session, "2")
    row.evidence_url = "https://exemple.fr/preuve"
    db_session.flush()

    lost = manual_work.describe(db_session, course_id=row.course_id)

    assert lost["manual_entries"] and "ETRANGER" not in str(lost)


def _licensee_record(db, nom="HOMONYME", prenom="Alix"):
    """A licensee whose record holds a club result of an adult race."""
    _persist(db, _row("9", nom, prenom, club=TCN, event_name="Tri Adultes", category="SEM", source_url=URL + "a"),
             url=URL + "a")
    record = db.query(Athlete).filter_by(nom=nom, prenom=prenom).one()
    _linked(db, record)
    return record


def test_a_namesake_of_a_linked_licensee_stays_anonymous_at_every_pass(db_session):
    record = _licensee_record(db_session)
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "HOMONYME", "Alix")]

    for _ in range(3):
        _persist(db_session, *rows)
        _assert_anonymous(db_session, _by_bib(db_session, "2"))
    youth_anonymity.anonymise_stored(db_session)
    _persist(db_session, *rows)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))
    assert _by_bib(db_session, "2").athlete_id != record.id


def test_a_label_naming_no_club_never_becomes_a_known_club_of_a_licensee(db_session):
    record = _licensee_record(db_session)
    adult = _row("5", "HOMONYME", "Alix", club="Fém", event_name="Tri B", category="SE", source_url=URL + "b")
    _persist(db_session, adult, url=URL + "b")
    assert _by_bib(db_session, "5").athlete_id == record.id
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "HOMONYME", "Alix", club="Fém")]

    for _ in range(2):
        _persist(db_session, *rows)
        youth_anonymity.anonymise_stored(db_session)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_a_label_naming_no_club_confirmed_by_an_admin_keeps_a_licensee_named(db_session):
    record = _licensee_record(db_session)
    db_session.add(AthleteKnownClub(athlete_id=record.id, club_key=canonical_club_key("Fém", {})))
    db_session.flush()
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "HOMONYME", "Alix", club="Fém")]

    for _ in range(2):
        _persist(db_session, *rows)
        youth_anonymity.anonymise_stored(db_session)

    assert _by_bib(db_session, "2").athlete.nom == "HOMONYME"


def test_the_sweep_judges_a_linked_licensee_on_their_other_clubs_only(db_session, monkeypatch):
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "DUPONT", "Jean"))
    _linked(db_session, _by_bib(db_session, "2").athlete)

    youth_anonymity.anonymise_stored(db_session)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_a_linked_licensee_stays_named_under_a_club_known_for_their_record(db_session):
    record = _licensee_record(db_session)
    db_session.add(AthleteKnownClub(athlete_id=record.id, club_key=canonical_club_key("BLAIN TRI", {})))
    db_session.flush()
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "HOMONYME", "Alix")]

    for _ in range(2):
        _persist(db_session, *rows)
        youth_anonymity.anonymise_stored(db_session)

    assert _by_bib(db_session, "2").athlete.nom == "HOMONYME"


def test_a_dateless_race_reads_the_licensees_of_every_season(db_session):
    _licensee(db_session, "Licencie", "Sam", season=2019)

    _persist(
        db_session, _row("1", "NANTAIS", "Noa", club=TCN, event_date=None),
        _row("2", "LICENCIE", "Sam", club="", event_date=None),
    )

    assert _by_bib(db_session, "2").athlete.nom == "LICENCIE"


def test_a_youth_heat_published_under_a_race_of_neutral_name_is_anonymised(db_session, monkeypatch):
    course = Course(name="Course 1", event_date=date(2026, 6, 1), event_type="triathlon-xs")
    db_session.add(course)
    db_session.flush()
    db_session.add(CoursePublishedIdentity(
        course_id=course.id, url=URL, name=YOUTH_HEAT, event_date=date(2026, 6, 1),
        event_type="triathlon-xs", is_relay=False, corrected_fields=["name"],
    ))
    db_session.flush()
    rows = [_row("1", "NANTAIS", "Noa", club=TCN, category=""), _row("2", "ETRANGER", "Zoe", category="")]
    with _as_before(monkeypatch):
        _persist(db_session, *rows, _row("", "SANSDOSSARD", "Tom", category=""))

    youth_anonymity.anonymise_stored(db_session)

    assert db_session.query(Course).count() == 1
    assert "etranger" not in _stored_text(db_session) and "sansdossard" not in _stored_text(db_session)

    _persist(db_session, *rows, _row("3", "NOUVEAU", "Nil", category=""))

    _assert_anonymous(db_session, _by_bib(db_session, "3"))


def test_a_published_youth_name_is_enough_without_a_stored_identity(db_session, monkeypatch):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN, category=""), _row("2", "ETRANGER", "Zoe", category="")]
    monkeypatch.setattr(youth_anonymity.ClubYouth, "race_names", lambda self, course: ["Course 1"])

    _persist(db_session, *rows)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def _manual_entry(db, state, club="TCN", bib="2"):
    """A youth result typed by hand, then validated, rejected or left pending."""
    course = Course(name=YOUTH_HEAT, event_date=date(2026, 6, 1), event_type="triathlon-xs")
    db.add(course)
    db.flush()
    row = participation_repository.create(
        db, athlete_id=_athlete(db, "SAISIE", "Sam").id, course_id=course.id, bib_number=bib, club=club,
        category="PO", total_time="00:19:00", is_pending_validation=True,
    )
    if state == "validated":
        participation_repository.update(db, row, is_pending_validation=False, validated_at=utcnow())
    elif state == "rejected":
        participation_repository.update(db, row, is_rejected=True, rejected_at=utcnow())
    return row


@pytest.mark.parametrize("state", ["pending", "validated"])
@pytest.mark.parametrize("published", [("SAISIE", "Sam"), ("ETRANGER", "Zoe")], ids=["same", "other-person"])
def test_a_manual_entry_under_tcn_survives_rescrapes_and_the_sweep(db_session, state, published):
    _manual_entry(db_session, state)
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", *published)]

    for _ in range(2):
        _persist(db_session, *rows)
        youth_anonymity.anonymise_stored(db_session)

    row = _by_bib(db_session, "2")
    assert (row.athlete.nom, row.club, row.total_time) == ("SAISIE", "TCN", "00:19:00")
    assert row.is_pending_validation == (state == "pending")
    assert "etranger" not in _stored_text(db_session)


def test_a_manual_entry_confirmed_by_the_source_takes_its_values(db_session):
    _manual_entry(db_session, "pending")

    _persist(db_session, _row("2", "SAISIE", "Sam", club=TCN))

    assert _by_bib(db_session, "2").total_time == "00:20:00"


def test_a_rejected_manual_entry_is_not_protected(db_session):
    _manual_entry(db_session, "rejected")

    youth_anonymity.anonymise_stored(db_session)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_a_locked_result_never_takes_the_raw_row_of_another_youth(db_session):
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "MEMBRE", "Sam", club=TCN)]
    _persist(db_session, *rows)
    _by_bib(db_session, "2").athlete_locked = True
    db_session.flush()

    for _ in range(2):
        _persist(db_session, rows[0], _row("2", "ETRANGER", "Zoe"))

    row = _by_bib(db_session, "2")
    assert (row.athlete.nom, row.club) == ("MEMBRE", TCN)
    assert "etranger" not in _stored_text(db_session)


def test_a_masked_duo_stays_masked_when_the_category_disappears(db_session):
    def duo(category):
        return _row(
            "7", "NANTAIS Noa / ETRANGER Zoe", "", club="", category=category, event_name="Tri A", is_relay=True,
            teammates=(("NANTAIS", "Noa"), ("ETRANGER", "Zoe")), teammate_clubs=(TCN, "BLAIN TRI"),
        )

    _persist(db_session, duo("PO"))
    _persist(db_session, duo(""))

    assert "etranger" not in _stored_text(db_session)


def test_an_anonymous_row_drops_the_club_of_the_previous_holder_of_the_bib(db_session):
    _persist(db_session, _row("2", "NANTAIS", "Noa", club=TCN))

    _persist(db_session, _row("2", "ETRANGER", "Zoe"))

    _assert_anonymous(db_session, _by_bib(db_session, "2"))
    assert db_session.query(Course).one().tcn_count == 0


def test_a_duo_member_named_by_their_own_club_label_survives_the_end_of_the_import(db_session):
    duo = _row(
        "7", "LES REQUINS", "", club="", is_relay=True, teammates=(("NANTAIS", "Noa"), ("ETRANGER", "Zoe")),
        teammate_clubs=(TCN, "BLAIN TRI"),
    )

    _persist(db_session, duo)
    youth_anonymity.anonymise_stored(db_session)

    assert _teammate_names(db_session, "7")[0] == "NANTAIS"
    assert "etranger" not in _stored_text(db_session)


@pytest.mark.parametrize("holder", ["licensee", "volunteering", "validation"])
def test_an_emptied_record_held_by_the_club_keeps_its_variants(db_session, monkeypatch, holder):
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe"))
    record = _by_bib(db_session, "2").athlete_id
    db_session.add(AthleteAlias(athlete_id=record, last_name_key="etrangerr", first_name_key="zoe"))
    db_session.add(AthleteKnownClub(athlete_id=record, club_key="autre"))
    if holder == "licensee":
        _linked(db_session, db_session.get(Athlete, record), season=2019)
        _licensee(db_session, "Autre", "Personne")
    else:
        user = user_repository.create(db_session, email="admin@example.org", display_name="Admin")
        if holder == "volunteering":
            db_session.add(VolunteerAction(
                athlete_id=record, season=2025, title="Ravitaillement",
                declared_by_user_id=user.id,
            ))
        else:
            db_session.add(SeasonValidation(athlete_id=record, season=2025, validated_by_user_id=user.id))
    db_session.flush()

    youth_anonymity.anonymise_stored(db_session)

    assert db_session.query(AthleteAlias).count() == 1
    assert db_session.query(AthleteKnownClub).count() == 1


def test_a_stored_duo_member_namesake_of_a_licensee_is_anonymised_on_rescrape(db_session, monkeypatch):
    record = _licensee_record(db_session)
    duo = _row(
        "7", "LES REQUINS", "", club="", is_relay=True, teammates=(("NANTAIS", "Noa"), ("HOMONYME", "Alix")),
        teammate_clubs=(TCN, "BLAIN TRI"),
    )
    with _as_before(monkeypatch):
        _persist(db_session, duo)
    assert record.id in [link.athlete_id for link in _by_bib(db_session, "7").teammate_links]

    for _ in range(2):
        _persist(db_session, duo)

    assert _teammate_names(db_session, "7")[0] == "NANTAIS"
    assert record.id not in [link.athlete_id for link in _by_bib(db_session, "7").teammate_links]


def test_an_import_takes_the_club_lock_once_after_its_races(db_session, monkeypatch):
    """A second club verdict recompute mid-import would hold the club lock while waiting
    for a race lock."""
    with _as_before(monkeypatch):
        _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe"))
    calls = []
    recompute = tcn_count_repository.recompute_counts_for_tcn
    monkeypatch.setattr(
        tcn_count_repository, "recompute_counts_for_tcn",
        lambda db, **scope: (calls.append(scope), recompute(db, **scope)),
    )

    _persist(db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe"))

    assert len(calls) == 1
    _assert_anonymous(db_session, _by_bib(db_session, "2"))


def test_an_ignored_published_row_leaves_no_rank_gap(db_session):
    _manual_entry(db_session, "pending")

    _persist(
        db_session, _row("1", "NANTAIS", "Noa", club=TCN), _row("2", "ETRANGER", "Zoe"),
        _row("3", "NANTAISE", "Lou", club=TCN),
    )

    course = db_session.query(Course).one()
    assert quality.ANOMALY_RANK_GAP not in (course.quality_issues or [])


@pytest.mark.parametrize("people", [_YOUTH_CHALLENGE, _MIXED_CHALLENGE], ids=["youth", "mixed"])
@pytest.mark.parametrize("heats_again", [(), ("Tri A - Poussins",)], ids=["challenge-only", "one-heat"])
def test_a_known_challenge_read_again_without_its_heats_does_not_become_a_race(db_session, people, heats_again):
    _persist(db_session, *_challenge(people))
    kept = db_session.query(ChallengeResult).count()

    for _ in range(2):
        outcome = _persist(
            db_session, *[r for r in _challenge(people) if r.event_name in (*heats_again, "Challenge Poussins")]
        )

    assert outcome["challenges"] == 1
    assert db_session.query(Challenge).count() == 1
    assert db_session.query(ChallengeResult).count() == kept
    assert sorted(c.name for c in db_session.query(Course)) == ["Course A - Poussins", "Tri A - Poussins"]


def _typed_entry(db, state):
    row = _manual_entry(db, state)
    participation_repository.update(
        db, row, evidence_url="https://exemple.fr/preuve", splits={"swim": "00:05:00"}
    )


def test_an_official_club_result_replaces_a_pending_manual_entry(db_session):
    _typed_entry(db_session, "pending")

    for _ in range(2):
        _persist(db_session, _row("2", "SAISI", "Sam", club=TCN))

    row = _by_bib(db_session, "2")
    assert db_session.query(Participation).count() == 1
    assert (row.athlete.nom, row.total_time, row.club) == ("SAISI", "00:20:00", TCN)
    assert not (row.is_pending_validation or row.evidence_url or row.splits)


@pytest.mark.parametrize("nom", ["SAISI", "SAISIE"], ids=["typo", "same"])
def test_an_official_club_result_leaves_a_validated_manual_entry(db_session, nom):
    _typed_entry(db_session, "validated")

    _persist(db_session, _row("2", nom, "Sam", club=TCN))

    row = _by_bib(db_session, "2")
    assert (row.athlete.nom, row.total_time, row.club) == ("SAISIE", "00:19:00", "TCN")
    assert row.evidence_url and row.validated_at


@pytest.mark.parametrize("published", [
    _row("2", "SAISI", "Sam", club="TCN"),
    _row(
        "2", "SAISI / AUTRE", "", club=TCN, is_relay=True, teammates=(("SAISI", "Sam"), ("AUTRE", "Bo")),
        teammate_clubs=(TCN, "BLAIN TRI"),
    ),
], ids=["ambiguous-label", "duo-half-clear"])
def test_a_pending_manual_entry_stays_protected_without_clear_labels(db_session, published):
    _typed_entry(db_session, "pending")
    db_session.query(Course).one().is_relay = published.is_relay

    _persist(db_session, published)

    row = _by_bib(db_session, "2")
    assert (row.athlete.nom, row.total_time, row.is_pending_validation) == ("SAISIE", "00:19:00", True)
    assert not row.teammate_links


def test_a_replaced_entry_leaves_no_record_without_a_result(db_session):
    _manual_entry(db_session, "pending")

    _persist(db_session, _row("2", "AUTRE", "Bo", club=TCN))

    assert _names(db_session) == ["AUTRE|Bo"]


def test_a_renamed_first_teammate_leaves_no_anonymous_record(db_session):
    db_session.autoflush = False  # as `SessionLocal`
    _licensee(db_session, "Licencie", "Sam")
    rows = [
        _row("1", "NANTAIS", "Noa", club=TCN, is_relay=True),
        _row("7", "NOUVEAU Nil / LICENCIE Sam", "", club="", is_relay=True),
    ]
    _persist(db_session, *rows)
    _licensee(db_session, "Nouveau", "Nil")

    _persist(db_session, *rows)

    assert _teammate_names(db_session, "7") == ["NOUVEAU", "LICENCIE"]
    assert not [name for name in _names(db_session) if name.startswith("Anonyme ")]


def test_a_known_challenge_of_named_people_does_not_absorb_a_race_of_others(db_session):
    def adults(prefix):
        return [(str(i), f"{prefix}{letter}", "BLAIN TRI", "SEM") for i, letter in enumerate("ABCDE", start=1)]

    _persist(db_session, *_challenge(adults("ADULTE")))
    others = [r for r in _challenge(adults("AUTRE")) if r.event_name == "Challenge Poussins"]

    _persist(db_session, *others)

    race = db_session.query(Course).filter_by(name="Challenge Poussins").one()
    assert len(race.participations) == 5


@pytest.mark.parametrize(("state", "club", "expected"), [
    ("validated", TCN, ("00:19:00", "TCN", False)),
    ("pending", "TCN", ("00:19:00", "TCN", True)),
    ("pending", TCN, ("00:20:00", TCN, False)),
], ids=["validated", "pending-ambiguous", "pending-replaced"])
def test_a_bibless_manual_entry_follows_the_same_rule(db_session, state, club, expected):
    typed = _manual_entry(db_session, state, bib=None)
    participation_repository.update(
        db_session, typed, evidence_url="https://exemple.fr/preuve", splits={"swim": "00:05:00"}
    )

    for _ in range(2):
        _persist(db_session, _row("", "SAISIE", "Sam", club=club))

    row = db_session.query(Participation).one()
    assert (row.total_time, row.club, row.is_pending_validation) == expected
    assert bool(row.evidence_url and row.splits) == (expected[0] == "00:19:00")


def test_a_second_bibless_namesake_still_gets_its_own_row(db_session):
    _manual_entry(db_session, "validated", bib=None)

    _persist(db_session, _row("", "SAISIE", "Sam", club=TCN), _row("", "SAISIE", "Sam", club=TCN))

    assert sorted(p.total_time for p in db_session.query(Participation)) == ["00:19:00", "00:20:00"]


def _composed_entry(db, state, first=("EQUIPIER", "Sam"), bib=None):
    """A relay typed by hand, then given to its teammates by an admin."""
    row = _manual_entry(db, state, bib=bib)
    db.query(Course).one().is_relay = True
    admin = user_repository.create(db, email="admin@example.org", display_name="Admin")
    team = [row.athlete if first == ("SAISIE", "Sam") else _athlete(db, *first), _athlete(db, "EQUIPIER", "Lou")]
    admin_actions.set_teammates(db, participation_id=row.id, teammates=[a.id for a in team], user_id=admin.id)
    db.expire_all()  # a rescrape reads the row in a session of its own


@pytest.mark.parametrize("club", [TCN, "TCN", "BLAIN TRI"], ids=["clear", "ambiguous", "other"])
@pytest.mark.parametrize("state", ["pending", "validated"])
@pytest.mark.parametrize("bib", [None, "2"], ids=["bibless", "bib"])
@pytest.mark.parametrize("first", [("EQUIPIER", "Sam"), ("SAISIE", "Sam")], ids=["teammate", "typed-person"])
def test_a_relay_entry_composed_by_an_admin_is_left_as_it_is(db_session, first, bib, state, club):
    _composed_entry(db_session, state, first, bib)

    for _ in range(2):
        _persist(db_session, _row(bib or "", "SAISIE", "Sam", club=club, is_relay=True))

    row = db_session.query(Participation).one()
    assert (row.total_time, row.club, row.is_pending_validation) == ("00:19:00", "TCN", state == "pending")
    assert (row.athlete.nom, len(row.teammate_links)) == (first[0], 2)


@pytest.mark.parametrize("first", [("EQUIPIER", "Sam"), ("SAISIE", "Sam")], ids=["teammate", "typed-person"])
def test_a_second_bibless_relay_under_the_name_of_a_composed_entry_gets_its_own_row(db_session, first):
    _composed_entry(db_session, "validated", first)
    line = _row("", "SAISIE", "Sam", club=TCN, is_relay=True)

    _persist(db_session, line, line)

    assert sorted(p.total_time for p in db_session.query(Participation)) == ["00:19:00", "00:20:00"]



@pytest.mark.parametrize("state", ["pending", "validated"])
@pytest.mark.parametrize("first", [("EQUIPIER", "Sam"), ("SAISIE", "Sam")], ids=["teammate", "typed-person"])
def test_a_pending_resubmission_takes_the_official_relay_and_leaves_the_composed_entry(db_session, first, state):
    _composed_entry(db_session, state, first)
    composed = db_session.query(Participation).one()
    again = participation_repository.create(
        db_session, athlete_id=athlete_repository.get_or_create(db_session, nom="SAISIE", prenom="Sam", gender="").id,
        course_id=composed.course_id,
        club="TCN", category="PO", total_time="00:19:00", is_pending_validation=True,
    )

    for _ in range(2):
        _persist(db_session, _row("", "SAISIE", "Sam", club=TCN, is_relay=True))

    assert (composed.total_time, composed.club) == ("00:19:00", "TCN")
    assert (again.total_time, again.club, again.is_pending_validation) == ("00:20:00", TCN, False)
    assert db_session.query(Participation).count() == 2


def _namesake_entry(db, composed, **fields):
    """A second entry of the typed person for the same race, still pending."""
    person = athlete_repository.get_or_create(db, nom="SAISIE", prenom="Sam", gender="")
    row = participation_repository.create(
        db, athlete_id=person.id, course_id=composed.course_id, club="TCN", category="PO",
        total_time="00:18:00", is_pending_validation=True,
    )
    participation_repository.update(db, row, **fields)
    return row


@pytest.mark.parametrize("state", ["pending", "validated"])
def test_a_reassigned_entry_does_not_send_its_line_to_the_composed_relay(db_session, state):
    _composed_entry(db_session, state, ("SAISIE", "Sam"))
    composed = db_session.query(Participation).one()
    _namesake_entry(db_session, composed, athlete_locked=True)

    _persist(db_session, _row("", "SAISIE", "Sam", club=TCN, is_relay=True))

    assert (composed.total_time, composed.club) == ("00:19:00", "TCN")


@pytest.mark.parametrize("team", [None, "LES REQUINS"], ids=["default-name", "team-name"])
def test_two_official_lines_beside_a_composed_relay_add_no_third_result(db_session, team):
    _composed_entry(db_session, "pending", ("SAISIE", "Sam"))
    composed = db_session.query(Participation).one()
    if team:
        participation_repository.update(db_session, composed, team_name=team)
    _namesake_entry(db_session, composed)
    line = _row("", "SAISIE", "Sam", club=TCN, is_relay=True)

    for _ in range(2):
        _persist(db_session, line, line)

    assert db_session.query(Participation).count() == 2


def test_outside_a_youth_heat_a_composed_relay_waits_like_in_one(db_session):
    _composed_entry(db_session, "pending", ("SAISIE", "Sam"))
    composed = db_session.query(Participation).one()
    db_session.query(Course).one().name = "Tri A"
    again = _namesake_entry(db_session, composed, category="S1")

    _persist(db_session, _row("", "SAISIE", "Sam", club=TCN, category="S1", event_name="Tri A", is_relay=True))

    assert (composed.total_time, again.total_time, again.is_pending_validation) == ("00:19:00", "00:20:00", False)


@pytest.mark.parametrize("first_label", [TCN, "TCN"], ids=["clear", "ambiguous-first"])
def test_a_confirmed_namesake_serves_one_line_only(db_session, first_label):
    _composed_entry(db_session, "pending")
    composed = db_session.query(Participation).one()
    participation_repository.update(db_session, composed, team_name="SAISIE Sam")
    _namesake_entry(db_session, composed, is_pending_validation=False, evidence_url="https://exemple.fr/preuve")

    for _ in range(2):
        _persist(
            db_session, _row("", "SAISIE", "Sam", club=first_label, is_relay=True),
            _row("", "SAISIE", "Sam", club=TCN, is_relay=True),
        )

    assert (composed.total_time, composed.club) == ("00:19:00", "TCN")
    assert db_session.query(Participation).count() == 2


def test_a_bibless_relay_left_whole_is_not_added_again_at_every_reread(db_session):
    """Its split is refused: one of its club youths already runs in another relay."""
    _licensee(db_session, "Licencie", "Sam")
    _licensee(db_session, "Second", "Zoe")
    rows = [
        _row("2", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True),
        _row("", "LICENCIE Sam / SECOND Zoe", "", club="TCN", is_relay=True),
    ]

    for _ in range(3):
        _persist(db_session, *rows)

    assert db_session.query(Participation).count() == 2
    assert "LICENCIE Sam / SECOND Zoe|" in _names(db_session)


def test_a_bibless_relay_of_an_ambiguous_label_is_not_added_again(db_session):
    """Sam is a club youth by their sheet alone: an adult result under the clear label, no list."""
    adult = _row("9", "LICENCIE", "Sam", club="TRIATHLON CLUB NANTAIS", event_name="Tri adultes",
                 category="SEM", event_date=date(2025, 5, 1))
    _persist(db_session, adult)
    row = _row("", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True)

    for _ in range(3):
        _persist(db_session, row)

    assert db_session.query(Participation).count() == 2


def test_a_member_club_corrected_by_the_source_anonymises_a_relay_left_whole(db_session):
    _licensee(db_session, "Licencie", "Sam")
    _licensee(db_session, "Second", "Zoe")
    other = _row("2", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True)
    name = "LICENCIE Sam / SECOND Zoe"
    pairs = (("LICENCIE", "Sam"), ("SECOND", "Zoe"))
    club = "TRIATHLON CLUB NANTAIS"

    _persist(db_session, other, _row("5", name, "", is_relay=True, teammates=pairs, teammate_clubs=(club, club)))
    _persist(db_session, other, _row("5", name, "", is_relay=True, teammates=pairs, teammate_clubs=(club, "BLAIN TRI")))

    assert "second zoe" not in _stored_text(db_session)


def test_a_stored_whole_relay_with_a_youth_of_another_club_is_still_anonymised(db_session, monkeypatch):
    _licensee(db_session, "Licencie", "Sam")
    with _as_before(monkeypatch):
        _persist(db_session, _row("2", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True),
                 _row("", "LICENCIE Sam / ETRANGER Zoe", "", club="TCN", is_relay=True))

    youth_anonymity.anonymise_stored(db_session, dry_run=False)

    assert "etranger" not in _stored_text(db_session)


def _moved_relay(db, club):
    """A bibless relay stored under a TCN label, published again under another club."""
    stays = _row("2", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True)
    name = "PARTI Lou / AILLEURS Max"
    _persist(db, stays, _row("", name, "", club=club, is_relay=True))
    assert "parti" in _stored_text(db)
    for _ in range(2):
        _persist(db, stays, _row("", name, "", club="BLAIN TRI", is_relay=True))


def test_a_bibless_youth_moved_to_another_club_loses_their_name(db_session):
    _licensee(db_session, "Licencie", "Sam")

    _moved_relay(db_session, TCN)

    assert "parti" not in _stored_text(db_session) and "ailleurs" not in _stored_text(db_session)
    assert "LICENCIE|Sam" in _names(db_session)
    assert db_session.query(Participation).count() == 2


@pytest.mark.parametrize("club", [TCN, "TCN"], ids=["clear", "ambiguous"])
def test_bibless_licensees_of_a_relay_published_under_another_club_stay_named(db_session, club):
    for nom, prenom in (("Licencie", "Sam"), ("Parti", "Lou"), ("Ailleurs", "Max")):
        _licensee(db_session, nom, prenom)

    _moved_relay(db_session, club)

    assert "parti" in _stored_text(db_session) and "ailleurs" in _stored_text(db_session)
    assert db_session.query(Participation).count() == 2


def test_a_bibless_licensee_published_under_another_club_and_a_namesake_stay_named(db_session):
    _licensee(db_session, "Licencie", "Sam")
    rows = [_row("", "LICENCIE", "Sam", club=TCN), _row("", "LICENCIE", "Sam", club="BLAIN TRI")]

    for order in (rows, rows[::-1]):
        _persist(db_session, *order)

    assert "LICENCIE|Sam" in _names(db_session)


def test_a_bibless_club_entry_survives_a_line_under_another_club(db_session):
    row = _manual_entry(db_session, "validated", bib=None)

    _persist(db_session, _row("", "SAISIE", "Sam", club="BLAIN TRI"))

    assert row.athlete.nom == "SAISIE" and row.club == "TCN"


@pytest.mark.parametrize("team_club", ["", "TCN"], ids=["no-team-club", "team-club"])
@pytest.mark.parametrize("second_club", ["TCN", "BLAIN TRI"], ids=["both", "one"])
def test_a_bibless_relay_of_separate_teammates_is_not_added_at_every_reread(db_session, second_club, team_club):
    """Both are known by their sheet alone: an adult result under the clear label, no list."""
    for bib, nom in (("8", "UN"), ("9", "DEUX")):
        _persist(db_session, _row(bib, nom, "Sam", club=TCN, event_name="Tri adultes",
                                  category="SEM", event_date=date(2025, 5, 1)), url=URL + nom)
    line = _row("", "UN Sam / DEUX Sam", "", club=team_club, is_relay=True,
                teammates=(("UN", "Sam"), ("DEUX", "Sam")), teammate_clubs=("TCN", second_club))
    counts = []

    for _ in range(3):
        _persist(db_session, line)
        counts.append(db_session.query(Participation).count())

    assert counts == [3, 3, 3]


@pytest.mark.parametrize("club", [TCN, "TCN"], ids=["clear", "ambiguous"])
def test_a_bibless_youth_kept_under_a_variant_spelling_is_not_taken_for_the_one_who_moved(db_session, club):
    """The record bears the name of the namesake, the source publishes its merged variant."""
    athlete = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean", gender="")
    _linked(db_session, athlete)
    last_name_key, first_name_key = athlete_identity_keys("DUPONT", "Jean-Marie")
    db_session.add(AthleteAlias(last_name_key=last_name_key, first_name_key=first_name_key, athlete_id=athlete.id))
    db_session.flush()
    rows = [_row("", "DUPONT", "Jean-Marie", club=club), _row("", "DUPONT", "Jean", club="BLAIN TRI")]

    for _ in range(3):
        _persist(db_session, *rows)

    assert db_session.query(Participation).one().athlete_id == athlete.id


def test_a_passive_source_does_not_move_a_bibless_youth(db_session):
    _licensee(db_session, "Parti", "Lou")
    other = "https://exemple.fr/autre-chrono"
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))
    course_source_repository.add(
        db_session, course=db_session.query(Course).one(), url=other, provider="timepulse", is_active=False,
    )

    for _ in range(2):
        _persist(db_session, _row("", "PARTI", "Lou", club="NANTES TRI", source_url=other), url=other)
        _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    assert db_session.query(Participation).one().athlete.nom == "PARTI"


def test_a_bibless_relay_whose_teammates_all_left_counts_for_no_club(db_session):
    def line(first, second):
        return _row("", "PARTI Lou / AILLEURS Lou", "", club="", is_relay=True,
                    teammates=(("PARTI", "Lou"), ("AILLEURS", "Lou")), teammate_clubs=(first, second))

    _persist(db_session, line(TCN, TCN))
    _persist(db_session, line("BLAIN TRI", TCN))
    _persist(db_session, line("BLAIN TRI", "BLAIN TRI"))

    old = db_session.query(Participation).order_by(Participation.id).first()
    assert not old.club and not old.counts_for_tcn


def test_a_bibless_relay_teammate_published_under_a_variant_spelling_is_not_taken_for_a_namesake(db_session):
    athlete = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean", gender="")
    _linked(db_session, athlete)
    last_name_key, first_name_key = athlete_identity_keys("DUPONT", "Jean-Marie")
    db_session.add(AthleteAlias(last_name_key=last_name_key, first_name_key=first_name_key, athlete_id=athlete.id))
    _licensee(db_session, "Second", "Zoe")
    rows = [
        _row("", "DUPONT Jean-Marie / SECOND Zoe", "", club=TCN, is_relay=True),
        _row("", "DUPONT Jean / AUTRE Max", "", club="BLAIN TRI", is_relay=True),
    ]

    for _ in range(3):
        _persist(db_session, *rows)

    row = db_session.query(Participation).one()
    assert athlete.id in {link.athlete_id for link in row.teammate_links}


def _bystander():
    return _row("", "Temoin", "Ana", club="BLAIN TRI")


@pytest.mark.parametrize("new_club", ["BLAIN TRI", "", "Non licencié"], ids=["moved", "emptied", "unlicensed"])
@pytest.mark.parametrize("new_bib", ["", "5"], ids=["bibless", "bib-added"])
def test_a_bibless_youth_who_leaves_the_club_loses_their_name(db_session, new_bib, new_club):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    for _ in range(3):
        _persist(db_session, _row(new_bib, "PARTI", "Lou", club=new_club), _bystander())

    assert "parti" not in _stored_text(db_session)


@pytest.mark.parametrize("new_bib", ["", "5"], ids=["bibless", "bib-added"])
def test_a_licensee_whose_club_disappears_stays_named(db_session, new_bib):
    _licensee(db_session, "Licencie", "Sam")
    _persist(db_session, _row("", "LICENCIE", "Sam", club=TCN))

    _persist(db_session, _row(new_bib, "LICENCIE", "Sam", club=""), _bystander())

    assert "LICENCIE|Sam" in _names(db_session)


def test_a_reading_without_any_club_anonymises_no_one(db_session):
    """The whole column is missing: a hole of the source, not a departure."""
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    _persist(db_session, _row("", "PARTI", "Lou", club=""), _row("", "Temoin", "Ana", club=""))

    assert "PARTI|Lou" in _names(db_session)


def test_a_city_published_instead_of_the_club_anonymises_no_one(db_session):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    _persist(db_session, _row("", "PARTI", "Lou", club="nantes (44100)"), _bystander())

    assert "PARTI|Lou" in _names(db_session)


def test_a_bibless_club_entry_survives_a_line_with_a_bib_and_no_club(db_session):
    row = _manual_entry(db_session, "validated", bib=None)

    _persist(db_session, _row("5", "SAISIE", "Sam", club=""), _bystander())

    assert row.athlete.nom == "SAISIE" and row.club == "TCN"


def test_a_bibless_youth_named_by_another_line_keeps_the_name_when_the_club_disappears(db_session):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    _persist(db_session, _row("", "PARTI", "Lou", club=""), _row("", "PARTI", "Lou", club=TCN), _bystander())

    assert "PARTI|Lou" in _names(db_session)


def test_a_passive_source_without_the_club_anonymises_no_one(db_session):
    other = "https://exemple.fr/autre-chrono"
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))
    course_source_repository.add(
        db_session, course=db_session.query(Course).one(), url=other, provider="timepulse", is_active=False,
    )

    _persist(db_session, _row("5", "PARTI", "Lou", club="", source_url=other),
             _row("", "Temoin", "Ana", source_url=other), url=other)

    assert "PARTI|Lou" in _names(db_session)


@pytest.mark.parametrize("new_bib", ["", "5"], ids=["bibless", "bib-added"])
def test_a_licensee_published_as_unlicensed_stays_named(db_session, new_bib):
    _licensee(db_session, "Licencie", "Sam")
    _persist(db_session, _row("", "LICENCIE", "Sam", club=TCN))

    _persist(db_session, _row(new_bib, "LICENCIE", "Sam", club="Non licencié"), _bystander())

    assert "LICENCIE|Sam" in _names(db_session)


@pytest.mark.parametrize("only_other", ["nantes (44100)", "Non licencié"])
def test_a_city_or_an_unlicensed_label_alone_does_not_prove_the_club_column(db_session, only_other):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    _persist(db_session, _row("5", "PARTI", "Lou", club=""), _row("", "Temoin", "Ana", club=only_other))

    assert "PARTI|Lou" in _names(db_session)


@pytest.mark.parametrize("own_line", [
    {"club": "nantes (44100)"}, {"club": TCN, "category": "SEM"},
], ids=["city", "adult-category"])
def test_a_name_another_line_leaves_undecided_is_not_taken_by_a_namesake(db_session, own_line):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    _persist(db_session, _row("4", "PARTI", "Lou", **own_line), _row("5", "PARTI", "Lou", club="BLAIN TRI"))

    assert db_session.query(Participation).filter(Participation.bib_number.is_(None)).one().athlete.nom == "PARTI"


def test_a_line_taken_by_a_validated_entry_still_names_its_youth(db_session):
    _persist(db_session, _row("", "SAISIE", "Sam", club=TCN))
    scraped = db_session.query(Participation).one()
    participation_repository.create(
        db_session, athlete_id=scraped.athlete_id, course_id=scraped.course_id, club="TCN", category="PO",
        total_time="00:19:00", is_pending_validation=False, validated_at=utcnow(),
    )

    _persist(db_session, _row("", "SAISIE", "Sam", club=TCN), _row("5", "SAISIE", "Sam", club="BLAIN TRI"))

    assert scraped.athlete.nom == "SAISIE"


@pytest.mark.parametrize("club", ["BLAIN TRI", ""])
def test_a_record_an_admin_holds_on_another_row_keeps_its_bibless_name(db_session, club):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN), _row("5", "PARTI", "Lou", club=TCN))
    bibless, bibbed = sorted(db_session.query(Participation), key=lambda p: p.bib_number or "")
    bibbed.athlete, bibbed.athlete_locked = bibless.athlete, True
    db_session.flush()

    _persist(db_session, _row("5", "PARTI", "Lou", club=club), _bystander())

    assert bibless.athlete.nom == "PARTI"


@pytest.mark.parametrize("bib", ["", "4"], ids=["bibless", "bibbed"])
def test_an_unlicensed_licensee_beside_a_namesake_of_another_club_stays_named(db_session, bib):
    _licensee(db_session, "Parti", "Lou")
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))

    _persist(db_session, _row(bib, "PARTI", "Lou", club="Non licencié"), _row("5", "PARTI", "Lou", club="BLAIN TRI"))

    old = db_session.query(Participation).order_by(Participation.id).first()
    assert old.athlete.nom == "PARTI"


def test_rereading_an_adult_race_does_not_query_each_row(db_session):
    """#706: rows are resolved by batch, the race stays locked for the whole reread."""
    rows = [
        _row(str(bib), f"Adulte{bib}", club="TCN", category="SEM", event_name="Tri adultes")
        for bib in range(1, 41)
    ]
    _persist(db_session, *rows)
    queries = []

    def count(*args):
        queries.append(args)

    event.listen(db_session.get_bind(), "before_cursor_execute", count)
    try:
        _persist(db_session, *rows)
    finally:
        event.remove(db_session.get_bind(), "before_cursor_execute", count)

    assert len(queries) < len(rows)


@pytest.mark.parametrize("new_club", ["BLAIN TRI", ""], ids=["moved", "emptied"])
@pytest.mark.parametrize("new_bib", ["", "7"], ids=["bibless", "bib-added"])
@pytest.mark.parametrize("relay_bib", ["5", ""], ids=["relay-bibbed", "relay-bibless"])
def test_a_youth_in_a_relay_composed_by_an_admin_keeps_the_name_on_their_own_row(
    db_session, relay_bib, new_bib, new_club
):
    solo = _row("", "PARTI", "Lou", club=TCN, event_name="Tri A", category="MIM")
    relay = _row(relay_bib, "LES X", "", club="", event_name="Tri A", category="SEM")
    _persist(db_session, relay)
    db_session.query(Course).one().is_relay = True
    team = [_athlete(db_session, "PARTI", "Lou"), _athlete(db_session, "EQUIPIER", "Sam")]
    composed = db_session.query(Participation).one()
    admin_actions.set_teammates(
        db_session, participation_id=composed.id, teammates=[a.id for a in team],
        user_id=user_repository.create(db_session, email="admin@example.org", display_name="Admin").id,
    )
    # Back to the source's own format, so that the next readings land on this race.
    db_session.query(Course).one().is_relay = False
    db_session.flush()
    db_session.expire_all()
    _persist(db_session, solo, relay)
    assert db_session.query(Course).count() == 1

    moved = _row(new_bib, "PARTI", "Lou", club=new_club, event_name="Tri A", category="MIM")
    _persist(db_session, moved, relay, _bystander())

    bibless = db_session.query(Participation).filter(Participation.bib_number.is_(None), ~Participation.teammate_links.any())
    assert "PARTI" in [p.athlete.nom for p in bibless]


@pytest.mark.parametrize("new_bib", ["", "7"], ids=["bibless", "bib-added"])
def test_a_record_locked_on_a_bibless_row_keeps_its_name_on_another_row(db_session, new_bib):
    solo = _row("", "PARTI", "Lou", club=TCN)
    other = _row("", "AUTRE", "Nom", club="", category="SEM")
    _persist(db_session, solo, other)
    kept, held = (db_session.query(Participation).join(Athlete).filter(Athlete.nom == nom).one()
                  for nom in ("PARTI", "AUTRE"))
    held.athlete, held.athlete_locked = kept.athlete, True
    db_session.flush()

    for _ in range(2):
        _persist(db_session, _row(new_bib, "PARTI", "Lou", club="BLAIN TRI"), other)

    assert kept.athlete.nom == "PARTI"


@pytest.mark.parametrize("passive_club", ["BLAIN TRI", "Non licencié", ""], ids=["moved", "unlicensed", "emptied"])
def test_a_passive_line_in_an_active_reading_moves_no_one(db_session, passive_club):
    other = "https://exemple.fr/autre-chrono"
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))
    course_source_repository.add(
        db_session, course=db_session.query(Course).one(), url=other, provider="timepulse", is_active=False,
    )

    _persist(db_session, _row("5", "PARTI", "Lou", club=passive_club, source_url=other), _bystander())

    assert "PARTI|Lou" in _names(db_session)


def test_a_club_read_on_a_passive_line_does_not_prove_the_column_of_the_active_one(db_session):
    other = "https://exemple.fr/autre-chrono"
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN))
    course_source_repository.add(
        db_session, course=db_session.query(Course).one(), url=other, provider="timepulse", is_active=False,
    )

    _persist(db_session, _row("5", "PARTI", "Lou", club=""), _row("", "Temoin", "Ana", source_url=other))

    assert "PARTI|Lou" in _names(db_session)


@pytest.mark.parametrize("known_by", ["list", "link"])
@pytest.mark.parametrize("new_bib", ["", "5"], ids=["bibless", "bib-added"])
def test_a_bibless_licensee_published_under_another_club_keeps_the_stored_name(db_session, new_bib, known_by):
    """The licensee list prevails over the published club, for the row already stored only."""
    if known_by == "list":
        _licensee(db_session, "Licencie", "Sam")
    else:
        _linked(db_session, _athlete(db_session, "LICENCIE", "Sam"), nom="AUTRE", prenom="Nom")
    _persist(db_session, _row("", "LICENCIE", "Sam", club=TCN))
    stored = db_session.query(Participation).one()
    counts = []

    for _ in range(3):
        _persist(db_session, _row(new_bib, "LICENCIE", "Sam", club="BLAIN TRI"), _bystander())
        counts.append(db_session.query(Participation).count())

    assert stored.athlete.nom == "LICENCIE"
    # An anonymous bibless line is not stored; with a bib it sits beside the named row.
    assert counts == ([2, 2, 2] if new_bib else [1, 1, 1])
    others = db_session.query(Participation).filter(Participation.id != stored.id)
    assert all(row.athlete_id != stored.athlete_id for row in others)


@pytest.mark.parametrize("swapped_bib_line", [False, True], ids=["bibless-swapped", "bib-swapped"])
def test_a_name_published_the_other_way_round_under_tcn_is_not_added_at_every_reread(db_session, swapped_bib_line):
    bibless, bibbed = ("Lou", "PARTI"), ("PARTI", "Lou")
    if swapped_bib_line:
        bibless, bibbed = bibbed, bibless
    rows = [_row("", *bibless, club="TCN"), _row("1", *bibbed, club=TCN)]
    counts = []

    for _ in range(3):
        _persist(db_session, *rows)
        counts.append(db_session.query(Participation).count())

    # The first read knows no record yet and stores one row: what matters is that it then stops.
    assert counts == [1, 2, 2]
    assert "anonyme" not in _stored_text(db_session)


def test_a_relay_left_whole_needs_every_teammate_listed_to_keep_its_name(db_session):
    _licensee(db_session, "Licencie", "Sam")
    stays = _row("2", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True)
    name = "LICENCIE Sam / ETRANGER Zoe"
    _persist(db_session, stays, _row("", name, "", club=TCN, is_relay=True))
    assert "etranger" in _stored_text(db_session)

    for _ in range(2):
        _persist(db_session, stays, _row("", name, "", club="BLAIN TRI", is_relay=True))

    assert "etranger" not in _stored_text(db_session)


@pytest.mark.parametrize("bib, label", [
    ("", "Fém"), ("", "Homme"), ("5", "Fém"), ("5", "Homme"),
    ("", "-"), ("5", "-"), ("", "."), ("5", "."),
])
def test_a_label_naming_no_club_never_anonymises_a_youth_already_recognised(db_session, bib, label):
    _persist(db_session, _row(bib, "PARTI", "Lou", club=TCN))

    for _ in range(3):
        # One line with an actual club, so the race has not merely lost the column.
        _persist(
            db_session, _row(bib, "PARTI", "Lou", club=label), _row("9", "TEMOIN", "Ana", club=label),
            _row("8", "AUTRE", "Max", club="BLAIN TRI"),
        )

    assert "parti" in _stored_text(db_session)
    assert "temoin" not in _stored_text(db_session)


@pytest.mark.parametrize("label", ["-", "."])
def test_a_bibless_youth_given_a_bib_and_a_blank_looking_club_keeps_the_name(db_session, label):
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN), _bystander())

    for _ in range(2):
        _persist(db_session, _row("5", "PARTI", "Lou", club=label), _bystander())

    assert db_session.query(Participation).filter(Participation.bib_number.is_(None)).one().athlete.nom == "PARTI"


@pytest.mark.parametrize("other_club", ["BLAIN TRI", "Non licencié"], ids=["other-club", "unlicensed"])
def test_a_line_already_stored_under_its_bib_proves_no_departure(db_session, other_club):
    namesake = _row("5", "PARTI", "Lou", club=other_club)
    _persist(db_session, _row("", "PARTI", "Lou", club=TCN), namesake, _bystander())

    for _ in range(2):
        _persist(db_session, namesake, _bystander())

    assert db_session.query(Participation).filter(Participation.bib_number.is_(None)).one().athlete.nom == "PARTI"


@pytest.mark.parametrize("label", ["Fém", "Homme"])
def test_a_label_naming_no_club_proves_no_new_youth(db_session, label):
    for _ in range(2):
        _persist(db_session, _row("9", "TEMOIN", "Ana", club=label))

    assert "temoin" not in _stored_text(db_session)


def test_a_relay_left_whole_counts_a_teammate_listed_by_their_linked_record(db_session):
    _licensee(db_session, "Licencie", "Sam")
    name = "LICENCIE Sam / DEUX Zoe"
    stays = _row("2", "LICENCIE Sam / TROIS Al", "", club="TCN", is_relay=True)
    _persist(db_session, stays, _row("", name, "", club=TCN, is_relay=True))
    zoe = athlete_repository.get_or_create(db_session, nom="DEUX", prenom="Zoe", gender="")
    db_session.add(ClubMember(
        season=2025, nom="Autrenom", prenom="Zoe", link_status=LINK_MANUAL, source="file", athlete_id=zoe.id,
    ))
    db_session.flush()

    for _ in range(2):
        _persist(db_session, stays, _row("", name, "", club="BLAIN TRI", is_relay=True))

    assert "anonyme 1-p2" not in _stored_text(db_session)


def test_a_youth_namesake_under_tcn_stays_anonymous_at_a_reread(db_session):
    lines = [_row("5", "PARTI", "Lou", club=TCN), _row("6", "PARTI", "Lou", club="TCN")]

    for _ in range(3):
        _persist(db_session, *lines)

        rows = db_session.query(Participation).order_by(Participation.bib_number).all()
        assert rows[1].athlete.nom.startswith("Anonyme ")


@pytest.mark.parametrize("order", [1, -1])
def test_an_anonymised_youth_namesake_published_the_other_way_round_stays_anonymous(db_session, order):
    lines = [_row("5", "Lou", "PARTI", club=TCN), _row("6", "PARTI", "Lou", club="TCN")][::order]

    for _ in range(3):
        _persist(db_session, *lines)

        row = db_session.query(Participation).filter_by(bib_number="6").one()
        assert row.athlete.nom.startswith("Anonyme ")


@pytest.mark.parametrize("club, bib", [
    ("", ""), ("", "2"), ("Non licencié", "2"), ("BLAIN TRI", "2"), ("BLAIN TRI", ""), (".", "2"),
])
def test_a_homonymous_team_does_not_make_a_whole_relay_depart(db_session, club, bib):
    def team(number, name, *members, club=TCN):
        return _row(number, name, "", club=club, is_relay=True, teammates=members)

    mine = (("DUPONT", "Alix"), ("MARTIN", "Bo"))
    lines = [
        team("4", "LES LOUPS", ("MARTIN", "Bo"), ("PETIT", "Dany")), team("", "LES REQUINS", *mine),
        _row(bib, "LES REQUINS", "", club=club, is_relay=True), _bystander(),
    ]
    counts = []

    for _ in range(5):
        _persist(db_session, *lines)
        counts.append(db_session.query(Participation).count())

    assert len(set(counts)) == 1, counts
    assert "LES REQUINS" in _stored_text(db_session).upper()
    bibless = db_session.query(Participation).filter(Participation.bib_number.is_(None))
    assert not [p.athlete.nom for p in bibless if p.athlete.nom.startswith("Anonyme 1-p")]

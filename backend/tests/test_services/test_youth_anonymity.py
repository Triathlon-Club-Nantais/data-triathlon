"""Youth of other clubs in an imported youth heat are stored anonymous (#1906)."""
import logging
from datetime import date

import pytest

from app.core import counter_scope
from app.models.athlete import Athlete
from app.models.challenge import Challenge, ChallengeCourse, ChallengeResult
from app.models.club_member import LINK_UNLINKED, ClubMember
from app.models.participation import Participation
from app.repositories import participation_repository
from app.scrapers.base import ScrapedResult
from app.services import import_persistence, youth_anonymity

URL = "https://exemple.fr/resultats"
TCN = "TRIATHLON CLUB NANTAIS"
YOUTH_HEAT = "Tri A - Poussins"


def _row(bib, nom, prenom="Alix", club="BLAIN TRI", **fields) -> ScrapedResult:
    fields.setdefault("event_name", YOUTH_HEAT)
    fields.setdefault("category", "PO")
    return ScrapedResult(
        source_url=URL, provider="timepulse", athlete_name=nom, athlete_firstname=prenom, bib_number=bib,
        event_date=date(2026, 6, 1), event_type="triathlon-xs", total_time="00:20:00",
        rank_overall=int(bib or 9), club=club, raw_data={"nom": f"{nom} {prenom}", "naissance": "2018-02-03"},
        **fields,
    )


@pytest.fixture(autouse=True)
def _tcn_is_ambiguous():
    """As the migrations leave it in a real base (#1206); conftest restores the registry."""
    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(), club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )


def _persist(db, *rows):
    import_persistence.persist_results(db, URL, list(rows))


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
    with monkeypatch.context() as before:
        before.setattr(youth_anonymity, "mask", lambda db, results: results)
        before.setattr(youth_anonymity, "anonymise_course", lambda db, course, rows: (0, 0))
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
    rows = [_row("1", "NANTAIS", "Noa", club=TCN), _row("2", "NOUVEAU", "Nil", club="")]
    _persist(db_session, *rows)

    _licensee(db_session, "Nouveau", "Nil", season=2026)
    _persist(db_session, *rows)
    _assert_anonymous(db_session, _by_bib(db_session, "2"))

    _licensee(db_session, "Nouveau", "Nil", season=2025)
    _persist(db_session, *rows)
    assert _by_bib(db_session, "2").athlete.nom == "NOUVEAU"


def test_a_challenge_line_of_a_named_youth_is_anonymised_too(db_session, monkeypatch):
    with monkeypatch.context() as before:
        before.setattr(youth_anonymity, "mask", lambda db, results: results)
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
    with monkeypatch.context() as before:
        before.setattr(youth_anonymity, "mask", lambda db, results: results)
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
    with monkeypatch.context() as before:
        before.setattr(youth_anonymity, "mask", lambda db, results: results)
        _persist(db_session, _row("2", "Anonyme 1-2", ""))

    youth_anonymity.anonymise_stored(db_session)

    _assert_anonymous(db_session, _by_bib(db_session, "2"))

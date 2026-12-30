"""A validated hand-typed result outlives every reread; a pending one gives way."""
from dataclasses import replace
from datetime import date

import pytest

from app.core import counter_scope
from app.core.time import utcnow
from app.models.athlete import Athlete
from app.models.club_member import LINK_UNLINKED, ClubMember
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import athlete_repository, participation_repository, user_repository
from app.scrapers.base import ScrapedResult
from app.services import admin_actions, import_persistence, quality

URL = "https://exemple.fr/epreuve"
TCN = "TRIATHLON CLUB NANTAIS"
YOUTH_HEAT = "Tri A - Poussins"


def _line(bib, nom="SAISIE", prenom="Sam", **fields):
    values = {
        "source_url": URL, "provider": "wiclax", "athlete_name": nom, "athlete_firstname": prenom,
        "bib_number": bib, "event_name": "Tri A", "event_date": date(2026, 6, 1),
        "event_type": "triathlon-s", "total_time": "01:00:00", "rank_overall": 1,
    } | fields
    return ScrapedResult(**values)


def _persist(db, *lines):
    for _ in range(2):
        outcome = import_persistence.persist_results(db, URL, [replace(line) for line in lines])
        db.flush()
    return outcome


def _entry(db, *, bib="7", state="validated", nom="SAISIE", prenom="Sam"):
    course = db.query(Course).one_or_none()
    if course is None:
        course = Course(name="Tri A", event_date=date(2026, 6, 1), event_type="triathlon-s")
        db.add(course)
        db.flush()
    athlete = athlete_repository.get_or_create(db, nom=nom, prenom=prenom, gender="")
    row = participation_repository.create(
        db, athlete_id=athlete.id, course_id=course.id, bib_number=bib, club="TCN", total_time="00:59:00",
        evidence_url="https://exemple.fr/preuve", splits={"swim": "00:05:00"}, is_pending_validation=True,
    )
    if state != "pending":
        participation_repository.update(
            db, row, is_pending_validation=False, validated_at=utcnow() if state == "validated" else None,
            # The migration that added source keys filled every row then stored.
            source_identity_key=None if state == "validated" else f"{athlete.last_name_key}|{athlete.first_name_key}"
        )
    return row


def _rows(db):
    return sorted((p.bib_number or "", p.athlete.nom, p.total_time) for p in db.query(Participation))


def _held(db):
    return (db.query(Course).one().quality_issues or {}).get(quality.ANOMALY_BIB_HELD, 0)


@pytest.mark.parametrize("state", ["validated", "validated-before-the-date-was-kept"])
@pytest.mark.parametrize(
    ("entry_bib", "line_bib"), [("7", "7"), (None, None), (None, "7"), ("7", None)],
    ids=["same-bib", "bibless", "bibless-entry", "bibless-source"],
)
def test_the_published_line_of_a_validated_entry_writes_nothing(db_session, state, entry_bib, line_bib):
    row = _entry(db_session, bib=entry_bib, state=state)

    _persist(db_session, _line(line_bib))

    assert _rows(db_session) == [(entry_bib or "", "SAISIE", "00:59:00")]
    assert row.evidence_url and row.splits and not row.is_pending_validation
    assert _held(db_session) == 0


def test_another_person_under_the_bib_of_a_validated_entry_is_reported_not_stored(db_session):
    _entry(db_session)

    outcome = _persist(db_session, _line("7", "AUTRE", "Bo"))

    assert _rows(db_session) == [("7", "SAISIE", "00:59:00")]
    assert outcome["skipped"] == 1
    assert _held(db_session) == 1


def test_a_typed_bib_that_is_not_the_published_one_adds_no_second_result(db_session):
    _entry(db_session, bib="70")

    _persist(db_session, _line("7"))

    assert _rows(db_session) == [("70", "SAISIE", "00:59:00")]
    assert _held(db_session) == 1


def test_namesakes_published_under_two_bibs_are_both_stored(db_session):
    _entry(db_session, bib=None)

    _persist(db_session, _line("7"), _line("8", total_time="01:01:00", rank_overall=2))

    assert [(bib, time) for bib, _, time in _rows(db_session)] == [
        ("", "00:59:00"), ("7", "01:00:00"), ("8", "01:01:00"),
    ]


def test_a_second_bibless_namesake_of_a_validated_entry_gets_its_own_row(db_session):
    _entry(db_session, bib=None)

    _persist(db_session, _line(None), _line(None))

    assert [time for *_, time in _rows(db_session)] == ["00:59:00", "01:00:00"]


@pytest.mark.parametrize(
    ("bib", "nom"), [("7", "SAISIE"), ("7", "AUTRE"), (None, "SAISIE")],
    ids=["same-person", "other-person", "bibless"],
)
def test_a_pending_entry_gives_way_to_the_official_result(db_session, bib, nom):
    row = _entry(db_session, bib=bib, state="pending")

    _persist(db_session, _line(bib, nom))

    assert _rows(db_session) == [(bib or "", nom, "01:00:00")]
    assert not (row.is_pending_validation or row.evidence_url or row.splits)
    assert [a.nom for a in db_session.query(Athlete)] == [nom]


def test_a_source_result_an_admin_reassigned_still_follows_the_source(db_session):
    _persist(db_session, _line("7"))
    row = db_session.query(Participation).one()
    row.athlete = athlete_repository.get_or_create(db_session, nom="CHOISI", prenom="Cam", gender="")
    row.athlete_locked = True
    db_session.flush()

    _persist(db_session, _line("7", total_time="01:02:00"))

    assert _rows(db_session) == [("7", "CHOISI", "01:02:00")]


def test_a_pending_relay_an_admin_composed_is_left_as_it_is(db_session):
    row = _entry(db_session, state="pending")
    db_session.query(Course).one().is_relay = True
    admin = user_repository.create(db_session, email="admin@example.org", display_name="Admin")
    mate = athlete_repository.get_or_create(db_session, nom="EQUIPIER", prenom="Lou", gender="")
    admin_actions.set_teammates(db_session, participation_id=row.id, teammates=[row.athlete_id, mate.id], user_id=admin.id)
    db_session.expire_all()

    _persist(db_session, _line("7", "SAISIE / EQUIPIER", "", is_relay=True))

    assert (row.total_time, row.is_pending_validation, len(row.teammate_links)) == ("00:59:00", True, 2)


def test_an_entry_validated_by_an_admin_survives_the_reread(db_session):
    row = _entry(db_session, state="pending")
    admin = user_repository.create(db_session, email="admin@example.org", display_name="Admin")
    admin_actions.validate_participation(db_session, participation_id=row.id, user_id=admin.id)

    _persist(db_session, _line("7", total_time="01:02:00"))

    assert _rows(db_session) == [("7", "SAISIE", "00:59:00")]


@pytest.mark.parametrize("entry_bib", [None, "70"])
def test_a_namesake_from_another_club_keeps_its_own_row(db_session, entry_bib):
    _entry(db_session, bib=entry_bib)

    _persist(db_session, _line("7", club="BLAIN TRI"))

    assert sorted(time for *_, time in _rows(db_session)) == ["00:59:00", "01:00:00"]


def test_an_exactly_named_line_is_preferred_to_the_swapped_one(db_session):
    _entry(db_session, bib=None, nom="THOMAS", prenom="Martin")

    _persist(db_session, _line("2", "MARTIN", "Thomas", total_time="01:01:00"), _line("1", "THOMAS", "Martin"))

    assert _rows(db_session) == [("", "THOMAS", "00:59:00"), ("2", "MARTIN", "01:01:00")]


@pytest.mark.parametrize("order", [1, -1])
def test_a_wrong_typed_bib_taken_by_someone_else_adds_no_second_result(db_session, order):
    _entry(db_session)

    _persist(db_session, *[_line("7", "AUTRE", "Bo"), _line("8")][::order])

    assert _rows(db_session) == [("7", "SAISIE", "00:59:00")]
    assert _held(db_session) == 2


def test_namesakes_split_between_a_challenge_heat_and_the_main_one_are_both_stored(db_session):
    _entry(db_session, bib=None)

    _persist(db_session, _line("7"), _line("8", total_time="01:01:00"), _line("7", total_time="01:00:00"))

    assert [bib for bib, *_ in _rows(db_session)] == ["", "7", "8"]


def test_a_pending_entry_waits_for_a_line_that_carries_a_result(db_session):
    row = _entry(db_session, state="pending")

    _persist(db_session, _line("7", total_time="", rank_overall=None))

    assert (row.total_time, row.is_pending_validation, bool(row.evidence_url)) == ("00:59:00", True, True)


def test_a_published_youth_of_another_club_is_still_anonymised(db_session):
    row = _entry(db_session)
    row.club = "BLAIN TRI"
    db_session.flush()

    _persist(db_session, _line("7", category="MIM", club="BLAIN TRI"), _line("9", "JEUNE", "Max", category="MIM", club="TCN"))

    assert "SAISIE" not in [nom for _, nom, _ in _rows(db_session)]


def test_another_youth_under_the_bib_of_a_clubless_validated_entry_destroys_nothing(db_session):
    row = _entry(db_session)
    row.club = None
    db_session.flush()

    _persist(db_session, _line("7", "ENFANT", "Leo", category="MIM", club="BLAIN TRI"),
             _line("9", "JEUNE", "Max", category="MIM", club="TCN"))

    assert ("7", "SAISIE", "00:59:00") in _rows(db_session)
    assert row.evidence_url and _held(db_session) == 1


def test_an_anonymised_youth_entry_is_not_reported_on_the_next_reread(db_session):
    row = _entry(db_session)
    row.club = "BLAIN TRI"
    db_session.flush()

    for _ in range(2):
        _persist(db_session, _line("7", category="MIM", club="BLAIN TRI"),
                 _line("9", "JEUNE", "Max", category="MIM", club="TCN"))

    assert _held(db_session) == 0


def test_a_pending_entry_is_not_handed_to_another_person_by_a_line_without_result(db_session):
    row = _entry(db_session, state="pending")

    _persist(db_session, _line("7", "AUTRE", "Bo", total_time="", rank_overall=None))

    assert _rows(db_session) == [("7", "SAISIE", "00:59:00")]
    assert row.is_pending_validation


def test_an_anonymised_entry_follows_its_youth_line_once_the_club_is_corrected(db_session):
    row = _entry(db_session)
    row.club = "BLAIN TRI"
    db_session.flush()
    teammate = _line("9", "JEUNE", "Max", category="MIM", club="TCN")

    _persist(db_session, _line("7", category="MIM", club="BLAIN TRI"), teammate)
    _persist(db_session, _line("7", category="MIM", club="TCN"), teammate)

    assert ("7", "SAISIE", "01:00:00") in _rows(db_session)


@pytest.mark.parametrize("club", ["Non licencié", "NON LICENCIEE", "Non licencié(e)", "", None, "Fém", "."])
@pytest.mark.parametrize(("entry_bib", "line_bib"), [("70", "7"), (None, "7"), (None, None)])
def test_an_unlicensed_or_clubless_line_is_not_another_club(db_session, club, entry_bib, line_bib):
    _entry(db_session, bib=entry_bib)

    _persist(db_session, _line(line_bib, club=club))

    assert [time for *_, time in _rows(db_session)] == ["00:59:00"]
    assert _held(db_session) == (1 if entry_bib and line_bib else 0)


def test_an_unlicensed_entry_takes_the_line_published_under_a_club(db_session):
    row = _entry(db_session, bib=None)
    row.club = "Non licencié"
    db_session.flush()

    _persist(db_session, _line("7", club="BLAIN TRI"))

    assert [time for *_, time in _rows(db_session)] == ["00:59:00"]


def test_an_unlicensed_youth_line_is_still_judged_as_another_club(db_session):
    _entry(db_session, bib="70")

    _persist(db_session, _line("7", category="MIM", club="Non licencié"))

    assert len(_rows(db_session)) == 2


@pytest.mark.parametrize("label", ["Fém", ""])
@pytest.mark.parametrize("order", [1, -1])
def test_a_youth_line_under_no_club_gives_way_to_the_entrys_club_line(db_session, label, order):
    _entry(db_session, bib=None)
    lines = [
        _line(None, club=label, category="MIM", total_time="01:01:00", rank_overall=2),
        _line(None, club="TCN", category="MIM"),
    ]

    _persist(db_session, *lines[::order])

    assert _rows(db_session) == [("", "SAISIE", "00:59:00")]


def test_a_lone_youth_line_under_no_club_is_the_entrys(db_session):
    _entry(db_session, bib=None)

    _persist(db_session, _line("9", club="Fém", category="MIM"))

    assert _rows(db_session) == [("", "SAISIE", "00:59:00")]


@pytest.mark.parametrize("order", [1, -1])
def test_a_line_under_no_club_gives_way_to_the_entrys_club_line(db_session, order):
    _entry(db_session, bib=None)

    _persist(db_session, *[_line(None, club="Fém", total_time="01:01:00"), _line(None, club="TCN")][::order])

    assert sorted(time for *_, time in _rows(db_session)) == ["00:59:00", "01:01:00"]


@pytest.mark.parametrize("status", ["DNF", "DNS", "DSQ"])
@pytest.mark.parametrize("bib", ["7", None])
def test_a_pending_time_waits_for_a_line_with_a_time_or_a_rank(db_session, bib, status):
    row = _entry(db_session, bib=bib, state="pending")

    _persist(db_session, _line(bib, total_time="", rank_overall=None, status=status))

    assert (row.total_time, row.is_pending_validation, bool(row.evidence_url)) == ("00:59:00", True, True)
    assert db_session.query(Participation).count() == 1


def test_a_pending_entry_without_a_time_still_takes_a_published_abandon(db_session):
    row = _entry(db_session, state="pending")
    participation_repository.update(db_session, row, total_time=None)

    _persist(db_session, _line("7", total_time="", rank_overall=None, status="DNF"))

    assert (row.status, row.is_pending_validation) == ("DNF", False)


@pytest.mark.parametrize("no_club", ["Non licencié", ""])
@pytest.mark.parametrize("order", [1, -1], ids=["unlicensed-first", "club-first"])
def test_the_club_line_is_the_members_whatever_the_publication_order(db_session, order, no_club):
    row = _entry(db_session, bib=None)
    lines = [
        _line(None, club=no_club, total_time="01:05:00", rank_overall=5),
        _line(None, club="TCN"),
    ]

    _persist(db_session, *lines[::order])

    others = db_session.query(Participation).filter(Participation.id != row.id).all()
    assert [p.total_time for p in others] == ["01:05:00"]
    if no_club:
        assert others[0].athlete_id != row.athlete_id


@pytest.mark.parametrize("label", ["Non licencié", "Fém"])
@pytest.mark.parametrize("order", [1, -1], ids=["unlicensed-first", "club-first"])
def test_an_unlicensed_line_leaves_an_earlier_duplicate_of_the_member_alone(db_session, order, label):
    """A base that already holds the duplicate: the entry, and the club line stored beside it."""
    row = _entry(db_session, bib=None)
    participation_repository.create(
        db_session, athlete_id=row.athlete_id, course_id=row.course_id, club="TCN", total_time="01:00:00",
        source_identity_key="saisie|sam",
    )
    lines = [_line(None, club=label, total_time="01:05:00", rank_overall=5), _line(None, club="TCN")]

    _persist(db_session, *lines[::order])

    rows = db_session.query(Participation).all()
    assert sorted((p.total_time, p.club) for p in rows) == [
        ("00:59:00", "TCN"), ("01:00:00", "TCN"), ("01:05:00", label),
    ]


@pytest.mark.parametrize("order", [1, -1], ids=["abandon-first", "finisher-first"])
def test_a_pending_time_takes_the_timed_namesake_whatever_the_publication_order(db_session, order):
    row = _entry(db_session, bib=None, state="pending")
    lines = [_line(None, total_time="", rank_overall=None, status="DNF"), _line(None)]

    _persist(db_session, *lines[::order])

    assert (row.total_time, row.is_pending_validation) == ("01:00:00", False)
    assert sorted(p.status for p in db_session.query(Participation)) == ["DNF", "finisher"]


def test_a_waiting_relay_entry_is_not_given_teammates(db_session):
    row = _entry(db_session, bib=None, state="pending", nom="LES BLEUS", prenom="")
    db_session.query(Course).one().is_relay = True
    line = _line(
        None, "LES BLEUS", "", is_relay=True, teammates=(("UN", "Al"), ("DEUX", "Bo")),
        total_time="", rank_overall=None, status="DNF",
    )

    _persist(db_session, line)

    assert (row.athlete.nom, row.total_time, row.is_pending_validation) == ("LES BLEUS", "00:59:00", True)
    assert not row.teammate_links and db_session.query(Participation).count() == 1


def test_another_persons_abandon_under_the_bib_of_a_pending_time_is_reported(db_session):
    _entry(db_session, state="pending")

    _persist(db_session, _line("7", "AUTRE", "Bo", total_time="", rank_overall=None, status="DNF"))

    assert _rows(db_session) == [("7", "SAISIE", "00:59:00")]
    assert _held(db_session) == 1


@pytest.mark.parametrize("order", [1, -1])
def test_namesakes_beside_an_entry_of_another_club_are_not_added_again(db_session, order):
    row = _entry(db_session, bib=None)
    row.club = "ASPTT Nantes"
    db_session.flush()
    lines = [
        _line(None, club="Non licencié", total_time="01:05:00"),
        _line(None, club="Non licencié", total_time="01:07:00"),
        _line(None, club="BLAIN TRI", total_time="01:10:00"),
    ]
    counts = []

    for _ in range(3):
        _persist(db_session, *lines[::order])
        counts.append(db_session.query(Participation).count())

    assert len(set(counts)) == 1


@pytest.mark.parametrize("order", [1, -1])
def test_a_reassigned_result_is_not_added_again_beside_a_validated_entry(db_session, order):
    _persist(db_session, _line(None, club="TCN"))
    scraped = db_session.query(Participation).one()
    scraped.athlete = athlete_repository.get_or_create(db_session, nom="CHOISI", prenom="Cam", gender="")
    scraped.athlete_locked = True
    db_session.flush()
    _entry(db_session, bib=None, nom="CHOISI", prenom="Cam")
    lines = [_line(None, club="Non licencié", total_time="01:05:00"), _line(None, club="TCN")]
    counts = []

    for _ in range(3):
        _persist(db_session, *lines[::order])
        counts.append(db_session.query(Participation).count())

    assert len(set(counts)) == 1


def test_a_waiting_relay_entry_creates_no_teammate_record(db_session):
    _entry(db_session, bib=None, state="pending", nom="LES BLEUS", prenom="")
    db_session.query(Course).one().is_relay = True

    _persist(db_session, _line(
        None, "LES BLEUS", "", is_relay=True, teammates=(("UN", "Al"), ("DEUX", "Bo")),
        total_time="", rank_overall=None, status="DNF",
    ))

    assert [a.nom for a in db_session.query(Athlete)] == ["LES BLEUS"]


@pytest.mark.parametrize("category", ["SEM", "MIM"])
def test_a_timed_namesake_of_another_club_does_not_unsettle_a_waiting_entry(db_session, category):
    row = _entry(db_session, bib=None, state="pending")

    _persist(
        db_session,
        _line(None, club="TCN", category=category, total_time="", rank_overall=None, status="DNF"),
        _line(None, club="BLAIN TRI", category=category, total_time="01:05:00"),
    )

    assert (row.total_time, row.is_pending_validation) == ("00:59:00", True)
    assert "DNF" not in [p.status for p in db_session.query(Participation) if p is not row]


@pytest.mark.parametrize("order", [1, -1])
def test_a_club_line_published_in_the_swapped_name_order_is_not_added_again(db_session, order):
    _entry(db_session, bib=None, nom="THOMAS", prenom="Martin")
    lines = [
        _line(None, "MARTIN", "Thomas", club="Non licencié", total_time="01:05:00"),
        _line(None, "MARTIN", "Thomas", club="TCN", total_time="01:06:00"),
        _line(None, "THOMAS", "Martin", club="Non licencié", total_time="01:07:00"),
    ]
    counts = []

    for _ in range(3):
        _persist(db_session, *lines[::order])
        counts.append(db_session.query(Participation).count())

    assert len(set(counts)) == 1


def _clubbed(db):
    return sorted((p.club or "", p.total_time, p.is_pending_validation) for p in db.query(Participation))


def _three_reads(db, lines):
    counts = []
    for _ in range(3):
        _persist(db, *lines)
        counts.append(db.query(Participation).count())
    return counts


@pytest.mark.parametrize("category", ["SEM", "MIM"])
@pytest.mark.parametrize("club", ["BLAIN TRI", "ASPTT Nantes"])
def test_a_pending_entry_is_not_taken_by_a_namesake_of_another_club(db_session, category, club):
    row = _entry(db_session, bib=None, state="pending")

    counts = _three_reads(db_session, [_line(None, club=club, category=category, total_time="01:05:00")])

    assert (row.total_time, row.is_pending_validation, row.club) == ("00:59:00", True, "TCN")
    assert len(set(counts)) == 1


@pytest.mark.parametrize("order", [1, -1], ids=["namesake-first", "club-first"])
def test_the_club_line_takes_the_pending_entry_whatever_the_publication_order(db_session, order):
    row = _entry(db_session, bib=None, state="pending")
    lines = [_line(None, club="BLAIN TRI", total_time="01:05:00"), _line(None, club="Triathlon Club Nantais")]

    counts = _three_reads(db_session, lines[::order])

    assert (row.total_time, row.is_pending_validation) == ("01:00:00", False)
    assert counts == [2, 2, 2]
    namesake = next(p for p in db_session.query(Participation) if p is not row)
    assert (namesake.total_time, namesake.club) == ("01:05:00", "BLAIN TRI")


def test_the_club_line_published_later_takes_the_pending_entry(db_session):
    row = _entry(db_session, bib=None, state="pending")
    namesake = _line(None, club="BLAIN TRI", total_time="01:05:00")
    _persist(db_session, namesake)

    counts = _three_reads(db_session, [namesake, _line(None, club="TCN")])

    assert (row.total_time, row.is_pending_validation) == ("01:00:00", False)
    assert counts == [2, 2, 2]


def test_the_namesake_beside_a_pending_entry_follows_its_corrections(db_session):
    _entry(db_session, bib=None, state="pending")
    _persist(db_session, _line(None, club="BLAIN TRI", total_time="01:05:00"))

    _persist(db_session, _line(None, club="BLAIN TRI", total_time="01:06:00"))

    assert _clubbed(db_session) == [("BLAIN TRI", "01:06:00", False), ("TCN", "00:59:00", True)]


@pytest.mark.parametrize("order", [1, -1])
def test_two_namesakes_of_another_club_beside_a_pending_entry_are_both_stored(db_session, order):
    _entry(db_session, bib=None, state="pending")
    lines = [
        _line(None, club="BLAIN TRI", total_time="01:05:00"), _line(None, club="BLAIN TRI", total_time="01:07:00"),
    ]

    assert _three_reads(db_session, lines[::order]) == [3, 3, 3]


@pytest.mark.parametrize("order", [1, -1], ids=["namesake-first", "abandon-first"])
def test_a_waiting_entry_and_a_namesake_of_another_club_stay_apart(db_session, order):
    row = _entry(db_session, bib=None, state="pending")
    lines = [
        _line(None, club="BLAIN TRI", total_time="01:05:00"),
        _line(None, club="TCN", total_time="", rank_overall=None, status="DNF"),
    ]

    assert _three_reads(db_session, lines[::order]) == [2, 2, 2]
    assert (row.total_time, row.is_pending_validation) == ("00:59:00", True)


@pytest.mark.parametrize("order", [1, -1], ids=["unlicensed-first", "namesake-first"])
def test_an_unlicensed_line_and_another_club_beside_a_waiting_entry_are_stable(db_session, order):
    _entry(db_session, bib=None, state="pending")
    lines = [
        _line(None, club="Non licencié", total_time="", rank_overall=None, status="DNF"),
        _line(None, club="BLAIN TRI", total_time="01:05:00"),
    ]

    counts = _three_reads(db_session, lines[::order])

    assert len(set(counts)) == 1


@pytest.mark.parametrize("club", ["Non licencié", ""])
@pytest.mark.parametrize("order", [1, -1])
def test_a_clubless_line_published_after_a_namesake_still_takes_the_pending_entry(db_session, club, order):
    row = _entry(db_session, bib=None, state="pending")
    namesake = _line(None, club="BLAIN TRI", total_time="01:05:00")
    _persist(db_session, namesake)

    counts = _three_reads(db_session, [namesake, _line(None, club=club, total_time="01:07:00")][::order])

    assert (row.total_time, row.is_pending_validation) == ("01:07:00", False)
    assert counts == [2, 2, 2]


def test_a_club_abandon_beside_an_unlicensed_namesake_adds_no_duplicate(db_session):
    _entry(db_session, bib=None, state="pending")
    lines = [
        _line(None, club="TCN", total_time="", rank_overall=None, status="DNF"),
        _line(None, club="Non licencié", total_time="01:07:00"),
    ]

    assert _three_reads(db_session, lines) == [2, 2, 2]


@pytest.mark.parametrize("order", [1, -1], ids=["official-first", "namesake-first"])
def test_a_clubless_abandon_does_not_overwrite_the_official_line_beside_a_pending_entry(db_session, order):
    official = _line(None, club="TCN")
    _persist(db_session, official)
    row = db_session.query(Participation).one()
    _entry(db_session, bib=None, state="pending")
    lines = [official, _line(None, club="", total_time="", rank_overall=None, status="DNF")]

    _three_reads(db_session, lines[::order])

    assert (row.total_time, row.status) == ("01:00:00", "finisher")


@pytest.mark.parametrize("line_club", ["TRIATHLON CLUB NANTAIS", "TCN"], ids=["clear", "ambiguous"])
@pytest.mark.parametrize("entry_category", [None, "MIM"], ids=["no-category", "youth-category"])
@pytest.mark.parametrize("entry_club", [None, "Non licencié", "BLAIN TRI"], ids=["clubless", "unlicensed", "other"])
@pytest.mark.parametrize("bib", [None, "5"], ids=["bibless", "bib"])
def test_a_youth_club_line_leaves_the_time_and_proof_of_a_validated_entry(
    db_session, bib, entry_club, entry_category, line_club
):
    row = _entry(db_session, bib=bib)
    row.club, row.category, row.rank_overall = entry_club, entry_category, 3
    db_session.flush()
    line = _line(bib, category="MIM", club=line_club, total_time="01:05:00", rank_overall=9)

    counts = _three_reads(db_session, [line])

    assert (row.total_time, row.rank_overall, row.status) == ("00:59:00", 3, "finisher")
    assert row.evidence_url and row.validated_at and not row.is_pending_validation
    assert row.athlete.nom == "SAISIE" and counts == [1, 1, 1]


@pytest.mark.parametrize("lost", ["", "Non licencié"])
@pytest.mark.parametrize("official", ["BLAIN TRI", "TCN"])
def test_a_line_that_lost_its_club_stays_the_official_rows_beside_a_pending_entry(db_session, official, lost):
    _persist(db_session, _line(None, club=official))
    row = _entry(db_session, bib=None, state="pending")

    counts = _three_reads(db_session, [_line(None, club=lost)])

    assert (row.total_time, row.is_pending_validation, bool(row.evidence_url)) == ("00:59:00", True, True)
    assert counts == [2, 2, 2]


@pytest.mark.parametrize("label", ["", "Fém", "Homme"])
@pytest.mark.parametrize("order", [1, -1])
def test_a_club_line_takes_the_pending_entry_beside_a_stored_line_naming_no_club(db_session, order, label):
    other = _line(None, club=label, total_time="01:01:00", rank_overall=2)
    _persist(db_session, other)
    row = _entry(db_session, bib=None, state="pending")

    counts = _three_reads(db_session, [other, _line(None, club="TCN")][::order])

    assert (row.total_time, row.is_pending_validation) == ("01:00:00", False)
    assert counts == [2, 2, 2]


@pytest.mark.parametrize("order", [(0, 1, 2), (1, 2, 0), (1, 0, 2)])
def test_no_official_result_is_stored_twice_beside_a_pending_entry(db_session, order):
    stored = [_line(None, club="BLAIN TRI"), _line(None, club="Non licencié", total_time="01:01:00")]
    _persist(db_session, *stored)
    _entry(db_session, bib=None, state="pending")
    lines = [*stored, _line(None, club="BLAIN TRI", total_time="01:02:00")]
    _three_reads(db_session, [lines[i] for i in order])

    times = [p.total_time for p in db_session.query(Participation)]
    assert len(times) == len(set(times))


@pytest.mark.parametrize("other", ["BLAIN TRI", "Non licencié"])
@pytest.mark.parametrize("order", [1, -1], ids=["other-last", "other-first"])
def test_a_reread_does_not_give_the_members_record_a_namesakes_club(db_session, order, other):
    _persist(db_session, _line("3", club="TRIATHLON CLUB NANTAIS", event_name="Tri Z", event_date=date(2026, 5, 1)))
    member = db_session.query(Participation).one().athlete
    lines = [_line(None, club="TRIATHLON CLUB NANTAIS"), _line(None, club=other, total_time="01:05:00")][::order]

    for _ in range(3):
        import_persistence.persist_results(db_session, URL, [replace(line) for line in lines])
        db_session.flush()
        db_session.refresh(member)

        assert member.club == "TRIATHLON CLUB NANTAIS"


@pytest.mark.parametrize("club", ["TRIATHLON CLUB NANTAIS", "BLAIN TRI"])
@pytest.mark.parametrize(
    "label, replaces", [("Fém", False), ("Homme", False), ("Non licencié", True), ("ASPTT", True)],
)
def test_only_a_label_naming_a_club_replaces_a_stored_club_at_a_reread(db_session, club, label, replaces):
    _persist(db_session, _line("7", club=club))

    _three_reads(db_session, [_line("7", club=label)])

    assert db_session.query(Participation).one().club == (label if replaces else club)


def _times_beside_the_entry(db, stored, reread):
    """Times of the official rows after three readings, the pending entry left as typed."""
    _persist(db, *[_line(None, club=club, total_time=time) for club, time in stored])
    row = _entry(db, bib=None, state="pending")

    _three_reads(db, [_line(None, club=club, total_time=time) for club, time in reread])

    assert (row.total_time, row.is_pending_validation, bool(row.evidence_url)) == ("00:59:00", True, True)
    return sorted(p.total_time for p in db.query(Participation).filter(Participation.id != row.id))


@pytest.mark.parametrize("clubless", ["", "Fém", "Non licencié"])
@pytest.mark.parametrize("order", [1, -1])
def test_a_club_line_never_takes_the_row_a_line_naming_no_club_claims(db_session, order, clubless):
    reread = [("BLAIN TRI", "01:00:00"), (clubless, "01:01:00")][::order]

    times = _times_beside_the_entry(db_session, [(clubless, "01:01:00")], reread)

    assert times == ["01:00:00", "01:01:00"]


def test_an_official_result_still_published_is_not_overwritten_beside_a_pending_entry(db_session):
    stored = [("TCN", "01:00:00"), ("Non licencié", "01:01:00")]

    times = _times_beside_the_entry(db_session, stored, [("BLAIN TRI", "01:00:00"), stored[1]])

    assert "01:01:00" in times


@pytest.mark.parametrize("club", ["BLAIN TRI", ""], ids=["club-given", "club-lost"])
def test_a_club_given_or_lost_by_the_source_adds_no_row_beside_a_pending_entry(db_session, club):
    stored = [("BLAIN TRI", "01:00:00"), ("", "01:01:00")]

    times = _times_beside_the_entry(db_session, stored, [(club, "01:00:00"), (club, "01:01:00")])

    assert times == ["01:00:00", "01:01:00"]


def _youth_line(bib, club, **fields):
    return _line(bib, category="MIM", club=club, **fields)


def _validated(db, bib, club):
    row = _entry(db, bib=bib)
    row.club, row.category = club, "MIM"
    db.flush()
    return row


@pytest.mark.parametrize("team_club", ["", "LES REQUINS"])
def test_a_relay_of_club_youths_relabels_a_validated_entry_with_their_own_label(db_session, team_club):
    name = "UNE Sam / DEUX Zoe"
    row = _entry(db_session, bib="5", nom=name, prenom="")
    row.club, row.category, row.course.is_relay = "BLAIN TRI", "MIM", True
    db_session.flush()
    line = _youth_line(
        "5", team_club, nom=name, prenom="", total_time="01:05:00", is_relay=True,
        teammates=(("UNE", "Sam"), ("DEUX", "Zoe")), teammate_clubs=("TCN", "TRIATHLON CLUB NANTAIS"),
    )

    _three_reads(db_session, [line])

    assert (row.total_time, row.club, bool(row.evidence_url)) == ("00:59:00", "TCN", True)
    assert row.athlete.nom == name and db_session.query(Participation).count() == 1


@pytest.mark.parametrize("entry_bib, line_bibs", [
    (None, ("5", "6")), ("5", (None, "5")),
])
def test_a_validated_entry_of_another_club_does_not_take_a_namesakes_label(db_session, entry_bib, line_bibs):
    row = _validated(db_session, entry_bib, "BLAIN TRI")
    lines = [
        _youth_line(line_bibs[0], "TRIATHLON CLUB NANTAIS", total_time="01:01:00"),
        _youth_line(line_bibs[1], "BLAIN TRI"),
    ]

    _three_reads(db_session, lines)

    assert row.club != "TRIATHLON CLUB NANTAIS"
    members = [p for p in db_session.query(Participation) if p.club == "TRIATHLON CLUB NANTAIS"]
    assert [p.total_time for p in members] == ["01:01:00"]


def test_a_bibless_entry_takes_no_label_from_a_line_already_counted(db_session):
    _persist(db_session, _youth_line("5", "TRIATHLON CLUB NANTAIS"))
    _validated(db_session, None, "BLAIN TRI")

    _three_reads(db_session, [_youth_line("5", "TRIATHLON CLUB NANTAIS")])

    assert [p.club for p in db_session.query(Participation)].count("TRIATHLON CLUB NANTAIS") == 1


@pytest.mark.parametrize("state", ["finisher", "pending"])
def test_a_bib_passed_to_someone_else_under_a_clubless_label_takes_no_club(db_session, state):
    if state == "pending":
        _entry(db_session, bib="5", state="pending")
    else:
        _persist(db_session, _line("5", club="TRIATHLON CLUB NANTAIS"))

    _three_reads(db_session, [_line("5", nom="AUTRE", prenom="Bo", club="Fém")])

    assert db_session.query(Participation).one().club == "Fém"


@pytest.mark.parametrize("order", [1, -1])
def test_a_namesakes_bib_line_leaves_the_member_their_club(db_session, order):
    club = "TRIATHLON CLUB NANTAIS"
    _persist(db_session, *[_line("6", club=club), _line(None, club=club)][::order])

    _three_reads(db_session, [_line("6", club="BLAIN TRI"), _line(None, club=club)][::order])

    assert {p.athlete.club for p in db_session.query(Participation)} == (
        {club} if order == 1 else {"BLAIN TRI"}
    )


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("entry_bib, other_bib", [("5", "6"), (None, "6")])
def test_a_validated_entry_keeps_its_time_and_proof_beside_a_youth_namesake(db_session, entry_bib, other_bib, order):
    row = _validated(db_session, entry_bib, None)
    club = "TRIATHLON CLUB NANTAIS"
    lines = [
        _youth_line(entry_bib, club, total_time="01:05:00"), _youth_line(other_bib, club, total_time="01:06:00"),
    ][::order]

    counts = _three_reads(db_session, lines)

    assert (row.total_time, row.club, bool(row.evidence_url)) == ("00:59:00", club, True)
    assert row.athlete.nom == "SAISIE" and counts == [2, 2, 2]


def _team_line(time, club):
    return _line(None, "LES REQUINS", "", club=club, category="S1", is_relay=True, total_time=time)


def _composed_requins(db, club):
    """An official bibless relay given to its teammates by an admin."""
    _persist(db, _team_line("01:00:00", club))
    db.query(Course).one().is_relay = True
    admin = user_repository.create(db, email="admin@example.org", display_name="Admin")
    team = [athlete_repository.get_or_create(db, nom=nom, prenom="Al", gender="").id for nom in ("UN", "DEUX")]
    composed = db.query(Participation).one()
    admin_actions.set_teammates(db, participation_id=composed.id, teammates=team, user_id=admin.id)
    db.expire_all()
    return db.query(Participation).one()


@pytest.mark.parametrize("club", ["Non licencié", ""], ids=["unlicensed", "clubless"])
def test_a_second_team_of_the_name_leaves_the_composed_relay_beside_a_pending_entry(db_session, club):
    composed = _composed_requins(db_session, club)
    _entry(db_session, bib=None, state="pending", nom="LES REQUINS", prenom="")

    _persist(db_session, _team_line("01:00:00", club), _team_line("01:10:00", club))

    assert composed.total_time == "01:00:00"


def test_a_homonymous_team_does_not_overwrite_a_composed_club_relay(db_session):
    composed = _composed_requins(db_session, "TCN")

    _persist(db_session, _team_line("01:00:00", "TCN"), _team_line("01:10:00", "BLAIN TRI"))

    assert composed.total_time == "01:00:00"
    assert db_session.query(Participation).count() == 2


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("pending", [False, True], ids=["no-entry", "pending-entry"])
@pytest.mark.parametrize("other", ["BLAIN TRI", "Non licencié", ""], ids=["other-club", "unlicensed", "clubless"])
def test_a_composed_relay_is_left_to_the_line_of_its_club(db_session, other, pending, order):
    composed = _composed_requins(db_session, "TCN")
    if pending:
        _entry(db_session, bib=None, state="pending", nom="LES REQUINS", prenom="")

    _persist(db_session, *[_team_line("01:02:00", other), _team_line("01:01:00", "TCN")][::order])

    assert (composed.total_time, composed.club) == ("01:01:00", "TCN")


def _bib_line(bib, time, club="TCN"):
    return replace(_team_line(time, club), bib_number=bib)


def _composed_beside_bib_2(db):
    composed = _composed_requins(db, "TCN")
    _persist(db, _team_line("01:00:00", "TCN"), _bib_line("2", "01:50:00"))
    return composed


def _results(db):
    return sorted((p.bib_number or "", p.total_time, p.club or "") for p in db.query(Participation))


def _teammates(row):
    return sorted(link.athlete_id for link in row.teammate_links)


_BIB_2 = ("2", "01:50:00", "TCN")


@pytest.mark.parametrize("order", [1, -1])
def test_a_clubless_line_beside_a_stored_bib_leaves_the_composed_relay(db_session, order):  # A
    composed = _composed_beside_bib_2(db_session)

    _persist(db_session, *[_bib_line("2", "01:50:00"), _team_line("01:01:00", "")][::order])

    assert composed.total_time == "01:00:00"
    assert _results(db_session) == [("", "01:00:00", "TCN"), ("", "01:01:00", ""), _BIB_2]


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("other", ["", "BLAIN TRI"], ids=["clubless", "other-club"])
@pytest.mark.parametrize("bib_2", [None, "kept", "gone"], ids=["B", "B-beside-bib-2", "D"])
def test_a_composed_relay_takes_the_bib_of_its_line(db_session, bib_2, other, order):  # B, D
    composed = (_composed_beside_bib_2 if bib_2 else _composed_requins)(db_session, *(() if bib_2 else ("TCN",)))
    team = _teammates(composed)
    lines = [_bib_line("5", "01:01:00"), _team_line("01:30:00", other)]
    if bib_2 == "kept":
        lines.append(_bib_line("2", "01:50:00"))

    _persist(db_session, *lines[::order])

    assert (composed.bib_number, composed.total_time, composed.club) == ("5", "01:01:00", "TCN")
    assert _teammates(composed) == team
    added = [("", "01:30:00", other), ("5", "01:01:00", "TCN")]
    assert _results(db_session) == sorted(added + ([_BIB_2] if bib_2 else []))


@pytest.mark.parametrize("order", [1, -1])
def test_a_namesake_published_later_does_not_overwrite_the_renumbered_relay(db_session, order):  # E
    composed = _composed_requins(db_session, "TCN")
    _persist(db_session, _bib_line("5", "01:01:00"))

    _persist(db_session, *[_bib_line("5", "01:01:00"), _team_line("01:30:00", "")][::order])

    assert (composed.bib_number, composed.total_time) == ("5", "01:01:00")
    assert _results(db_session) == [("", "01:30:00", ""), ("5", "01:01:00", "TCN")]


@pytest.mark.parametrize("order", [1, -1])
def test_a_line_of_another_club_beside_a_stored_bib_stays_apart(db_session, order):  # F
    _composed_beside_bib_2(db_session)

    _persist(db_session, *[_bib_line("2", "01:50:00"), _team_line("01:30:00", "BLAIN TRI")][::order])

    assert _results(db_session) == [("", "01:00:00", "TCN"), ("", "01:30:00", "BLAIN TRI"), _BIB_2]


@pytest.mark.parametrize("order", [1, -1])
def test_two_clubless_lines_beside_a_stored_bib_leave_the_composed_relay(db_session, order):  # H
    composed = _composed_beside_bib_2(db_session)
    lines = [_bib_line("2", "01:50:00"), _team_line("01:01:00", ""), _team_line("01:30:00", "")]

    _persist(db_session, *lines[::order])

    assert composed.total_time == "01:00:00"
    assert _results(db_session) == [("", "01:00:00", "TCN"), ("", "01:01:00", ""), ("", "01:30:00", ""), _BIB_2]


@pytest.mark.parametrize("order", [1, -1])
def test_a_clubless_line_beside_a_validated_entry_leaves_the_composed_relay(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    _entry(db_session, bib="2", nom="LES REQUINS", prenom="")

    _persist(db_session, *[_bib_line("2", "01:50:00"), _team_line("01:01:00", "")][::order])

    assert composed.total_time == "01:00:00"
    assert _results(db_session) == [("", "01:00:00", "TCN"), ("", "01:01:00", ""), ("2", "00:59:00", "TCN")]


@pytest.mark.parametrize("order", [1, -1])
def test_a_composed_relay_takes_neither_of_two_new_bibs(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    lines = [_bib_line("5", "01:01:00"), _bib_line("6", "01:30:00")]

    _persist(db_session, *lines[::order])
    _persist(db_session, *[*lines, _team_line("01:30:00", "")][::order])

    assert (composed.bib_number, composed.total_time) == (None, "01:00:00")
    assert _results(db_session) == [
        ("", "01:00:00", "TCN"), ("", "01:30:00", ""), ("5", "01:01:00", "TCN"), ("6", "01:30:00", "TCN"),
    ]


def _dauphins_line(bib, time="01:40:00"):
    return replace(_bib_line(bib, time), athlete_name="LES DAUPHINS")


@pytest.mark.parametrize("order", [1, -1])
def test_a_bib_stored_for_a_validated_entry_of_another_name_does_not_open_the_relay(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    _entry(db_session, bib="5", nom="AUTRE", prenom="Bo")

    _persist(db_session, *[_bib_line("5", "01:01:00"), _team_line("01:30:00", "")][::order])

    assert composed.total_time == "01:00:00"
    assert _results(db_session) == [("", "01:00:00", "TCN"), ("", "01:30:00", ""), ("5", "00:59:00", "TCN")]


@pytest.mark.parametrize("order", [1, -1])
def test_a_bib_stored_for_another_team_does_not_open_the_relay(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    _persist(db_session, _team_line("01:00:00", "TCN"), _dauphins_line("5"))
    lines = [_dauphins_line("8"), _bib_line("5", "01:01:00")]

    _persist(db_session, *lines[::order])
    _persist(db_session, *[*lines, _team_line("01:30:00", "")][::order])

    assert (composed.bib_number, composed.total_time) == (None, "01:00:00")
    assert ("", "01:30:00", "") in _results(db_session)


@pytest.mark.parametrize("order", [1, -1])
def test_a_namesake_after_a_secondary_then_active_source_leaves_the_relay_its_values(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    other = "https://exemple.fr/autre-chrono"
    for _ in range(2):
        import_persistence.persist_results(db_session, other, [replace(_bib_line("5", "01:01:00"), source_url=other)])
        db_session.flush()
    _persist(db_session, _bib_line("5", "01:01:00"))

    _persist(db_session, *[_bib_line("5", "01:01:00"), _team_line("01:30:00", "")][::order])

    assert (composed.bib_number, composed.total_time, composed.club) == (None, "01:00:00", "TCN")


@pytest.mark.parametrize("order", [1, -1])
def test_a_bib_stored_for_the_name_under_another_club_does_not_open_the_relay(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    _persist(db_session, _team_line("01:00:00", "TCN"), _bib_line("2", "01:30:00", "BLAIN TRI"))

    _persist(db_session, *[_bib_line("2", "01:01:00"), _team_line("01:30:00", "")][::order])

    assert (composed.bib_number, composed.total_time, composed.club) == (None, "01:00:00", "TCN")


@pytest.mark.parametrize("order", [1, -1])
def test_an_unlicensed_namesake_beside_a_stored_bib_leaves_the_composed_relay(db_session, order):
    composed = _composed_beside_bib_2(db_session)

    _persist(db_session, *[_bib_line("2", "01:50:00"), _team_line("01:30:00", "Non licencié")][::order])

    assert (composed.total_time, composed.club) == ("01:00:00", "TCN")


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("club", ["TCN", "nantes (44000)"])
def test_a_composed_relay_does_not_take_the_bib_of_a_team_of_another_club(db_session, club, order):
    composed = _composed_requins(db_session, club)

    _persist(db_session, *[_bib_line("5", "01:40:00", "angers (49000)"), _dauphins_line("6")][::order])

    assert (composed.bib_number, composed.total_time, composed.club) == (None, "01:00:00", club)


@pytest.mark.parametrize("order", [1, -1])
def test_a_bibless_line_of_the_team_spelled_with_a_hyphen_keeps_the_relay_without_bib(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    hyphen = replace(_team_line("01:30:00", "TCN"), athlete_name="LES-REQUINS")

    _persist(db_session, *[_bib_line("5", "01:01:00"), hyphen][::order])

    assert (composed.bib_number, composed.total_time) == (None, "01:30:00")
    assert _results(db_session) == [("", "01:30:00", "TCN"), ("5", "01:01:00", "TCN")]


@pytest.mark.parametrize("order", [1, -1])
def test_a_secondary_source_does_not_give_the_composed_relay_a_bib(db_session, order):
    composed = _composed_requins(db_session, "TCN")
    other = "https://exemple.fr/autre-chrono"
    lines = [replace(line, source_url=other) for line in (_bib_line("5", "01:01:00"), _dauphins_line("6"))]
    for _ in range(2):
        outcome = import_persistence.persist_results(db_session, other, lines[::order])
        db_session.flush()
    assert outcome["passive_sources"]
    assert composed.bib_number is None

    _persist(db_session, _team_line("01:02:00", "TCN"))

    assert composed.total_time == "01:02:00"
    assert [r for r in _results(db_session) if r[0] == ""] == [("", "01:02:00", "TCN")]


def _rejected_composed_requins(db):
    """A hand-typed relay an admin composed, then rejected."""
    db.add(Course(name="Tri A", event_date=date(2026, 6, 1), event_type="triathlon-s", is_relay=True))
    db.flush()
    row = _entry(db, bib=None, state="pending", nom="LES REQUINS", prenom="")
    admin = user_repository.create(db, email="admin@example.org", display_name="Admin")
    team = [athlete_repository.get_or_create(db, nom=nom, prenom="Al", gender="").id for nom in ("UN", "DEUX")]
    admin_actions.set_teammates(db, participation_id=row.id, teammates=team, user_id=admin.id)
    admin_actions.reject_participation(db, participation_id=row.id, user_id=admin.id)
    db.expire_all()
    return row


@pytest.mark.parametrize("order", [1, -1])
def test_a_rejected_composed_entry_does_not_take_the_bib_of_the_official_line(db_session, order):
    rejected = _rejected_composed_requins(db_session)

    _persist(db_session, *[_bib_line("5", "01:01:00"), _dauphins_line("6")][::order])

    assert (rejected.bib_number, rejected.total_time) == (None, "00:59:00")
    assert ("5", "01:01:00", "TCN") in _results(db_session)


@pytest.mark.parametrize("order", [1, -1])
def test_a_rejected_composed_entry_does_not_take_a_line_that_lost_its_club(db_session, order):
    rejected = _rejected_composed_requins(db_session)
    _persist(db_session, _bib_line("2", "01:50:00"))

    _persist(db_session, *[_bib_line("2", "01:50:00"), _team_line("01:01:00", "")][::order])

    assert rejected.total_time == "00:59:00"
    assert ("", "01:01:00", "") in _results(db_session)


def _split(line):
    """The same team name, cut differently between last and first name."""
    return replace(line, athlete_name="LES", athlete_firstname="REQUINS")


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("split", ["bibless", "bib"])
def test_a_bibless_line_of_the_team_in_another_name_cut_keeps_the_relay_without_bib(db_session, split, order):
    composed = _composed_requins(db_session, "TCN")
    bibbed, bibless = _bib_line("5", "01:01:00"), _team_line("01:30:00", "TCN")
    lines = [bibbed, _split(bibless)] if split == "bibless" else [_split(bibbed), bibless]

    _persist(db_session, *lines[::order])

    assert (composed.bib_number, composed.total_time) == (None, "01:30:00")
    assert _results(db_session) == [("", "01:30:00", "TCN"), ("5", "01:01:00", "TCN")]


def _youth_race_entry(db, bib, club, category=None, **person):
    """A validated entry of a race whose name alone says youth."""
    row = _entry(db, bib=bib, **person)
    row.club, row.category, row.course.name = club, category, "Tri A - Poussins"
    db.flush()
    return row


def _poussins_line(bib, club, **fields):
    return _line(bib, club=club, event_name="Tri A - Poussins", **fields)


@pytest.mark.parametrize("line_club", ["TRIATHLON CLUB NANTAIS", "BLAIN TRI"])
@pytest.mark.parametrize("bib", ["1", None], ids=["bib", "bibless"])
@pytest.mark.parametrize("club", [None, "Non licencié", "BLAIN TRI"], ids=["clubless", "unlicensed", "other-club"])
def test_an_adult_line_keeps_an_entry_typed_without_category_named(db_session, club, bib, line_club):
    row = _youth_race_entry(db_session, bib, club)

    counts = _three_reads(db_session, [_poussins_line(bib, line_club, category="S3")])

    assert (row.athlete.nom, row.total_time, row.rank_overall, bool(row.evidence_url)) == ("SAISIE", "00:59:00", None, True)
    # A bibless line under the club is not another club's entry: it keeps its own row.
    apart = not bib and club == "BLAIN TRI" and line_club != club
    assert (row.category, counts) == ("S3", [2, 2, 2] if apart else [1, 1, 1])


def test_an_adult_relay_line_keeps_an_entry_typed_without_category_named(db_session):
    row = _youth_race_entry(db_session, "1", None, nom="LES REQUINS", prenom="")
    row.course.is_relay = True

    counts = _three_reads(db_session, [_poussins_line(
        "1", "BLAIN TRI", nom="LES REQUINS", prenom="", category="S1", is_relay=True,
    )])

    assert (row.athlete.nom, row.category, bool(row.evidence_url), counts) == ("LES REQUINS", "S1", True, [1, 1, 1])


def test_a_typed_category_is_never_replaced_by_the_published_one(db_session):
    row = _youth_race_entry(db_session, "1", "BLAIN TRI", "S2")

    _three_reads(db_session, [_poussins_line("1", "BLAIN TRI", category="S3")])

    assert row.category == "S2"


@pytest.mark.parametrize("club", [None, "BLAIN TRI"], ids=["clubless", "other-club"])
def test_a_line_under_no_club_label_is_not_taken_by_an_entry_typed_under_another_bib(db_session, club):
    _youth_race_entry(db_session, "9", club)
    lines = [
        _poussins_line("1", club or "", category="MIM"),
        _poussins_line("8", "TRIATHLON CLUB NANTAIS", nom="MOREL", category="MIM"),
    ]

    counts = []
    for _ in range(3):  # read by read: `_persist` reads twice, which hides the first one
        import_persistence.persist_results(db_session, URL, [replace(line) for line in lines])
        db_session.flush()
        counts.append(db_session.query(Participation).count())

    assert counts == [3, 3, 3]


def test_a_stored_club_line_gives_no_label_to_an_entry_typed_afterwards(db_session):
    lines = [_poussins_line(None, "TRIATHLON CLUB NANTAIS", category="MIM")]
    _persist(db_session, *lines)
    row = _youth_race_entry(db_session, None, "BLAIN TRI", "MIM")

    _three_reads(db_session, lines)

    assert row.club != "TRIATHLON CLUB NANTAIS" and row.athlete.nom.startswith("Anonyme")


@pytest.mark.parametrize("bibs", [(None, None), ("1", "2")], ids=["bibless", "bib"])
def test_a_club_line_in_the_swapped_order_gives_no_label_to_a_namesakes_entry(db_session, bibs):
    row = _youth_race_entry(db_session, None, "BLAIN TRI", "MIM")
    lines = [
        _poussins_line(bibs[0], "TRIATHLON CLUB NANTAIS", nom="Sam", prenom="SAISIE", category="MIM"),
        _poussins_line(bibs[1], "BLAIN TRI", category="MIM"),
    ]

    _three_reads(db_session, lines)

    assert row.club != "TRIATHLON CLUB NANTAIS" and row.athlete.nom.startswith("Anonyme")


def test_the_club_line_of_one_entry_gives_no_label_to_a_second_entry(db_session):
    _youth_race_entry(db_session, "1", "TRIATHLON CLUB NANTAIS", "MIM")
    second = _youth_race_entry(db_session, None, "BLAIN TRI", "MIM")

    _three_reads(db_session, [_poussins_line("1", "TRIATHLON CLUB NANTAIS", category="MIM")])

    assert second.club != "TRIATHLON CLUB NANTAIS" and second.athlete.nom.startswith("Anonyme")


@pytest.mark.parametrize("line_club", ["TRIATHLON CLUB NANTAIS", "."])
def test_an_adult_line_under_another_bib_keeps_the_entry_that_takes_it_named(db_session, line_club):
    row = _youth_race_entry(db_session, "2", None)

    counts = _three_reads(db_session, [_poussins_line("1", line_club, category="S1")])

    assert (row.athlete.nom, row.category, counts) == ("SAISIE", "S1", [1, 1, 1])


def _read_once(db, lines):
    import_persistence.persist_results(db, URL, [replace(line) for line in lines])
    db.flush()


@pytest.mark.parametrize("second", ["TCN", "TRIATHLON CLUB NANTAIS"])
def test_two_adult_lines_keep_an_entry_typed_without_category_named(db_session, second):
    row = _youth_race_entry(db_session, None, None)
    lines = [
        _poussins_line("1", "TRIATHLON CLUB NANTAIS", category="S3"), _poussins_line(None, second, category="S3"),
    ]
    counts = []

    for _ in range(3):
        _read_once(db_session, lines)
        counts.append(db_session.query(Participation).count())

    assert (row.athlete.nom, bool(row.evidence_url)) == ("SAISIE", True)
    assert len(set(counts)) == 1, counts


def test_an_anonymised_entry_gives_its_bib_back_to_the_published_line(db_session):
    _youth_race_entry(db_session, "1", None)
    lines = [_poussins_line("1", "TRIATHLON CLUB NANTAIS", nom="GARNIER", prenom="Zoe", category="S3")]

    for _ in range(2):
        _read_once(db_session, lines)

    assert "GARNIER" in [p.athlete.nom for p in db_session.query(Participation)]


@pytest.fixture
def _tcn_is_ambiguous():
    """As the migrations leave it in a real base (#1206); conftest restores the registry."""
    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(), club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )


def _reads(db, lines, *, times=4):
    """Result count after each reading, the publication order reversed every time."""
    counts = []
    for reading in range(times):
        published = lines[::-1] if reading % 2 else lines
        import_persistence.persist_results(db, URL, [replace(line) for line in published])
        db.flush()
        counts.append(db.query(Participation).count())
    return counts


def _anonymous(row):
    return row.athlete.nom.startswith("Anonyme ")


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("order", [1, -1], ids=["tcn-first", "clear-first"])
@pytest.mark.parametrize("club", [None, "Non licencié", "BLAIN TRI"], ids=["clubless", "unlicensed", "other"])
def test_two_club_labels_in_any_order_keep_a_stable_result_count(db_session, club, order):
    row = _validated(db_session, None, club)
    lines = [_youth_line(None, "TCN", total_time="01:01:00"), _youth_line(None, TCN, total_time="01:05:00")]

    counts = _reads(db_session, lines[::order])

    assert counts == [2, 2, 2, 2]
    assert (row.total_time, bool(row.evidence_url)) == ("00:59:00", True)
    assert not any(map(_anonymous, db_session.query(Participation)))


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("category", ["MIM", None], ids=["youth-category", "no-category"])
@pytest.mark.parametrize("order", [1, -1], ids=["club-first", "other-first"])
def test_an_entry_of_another_club_is_not_taken_by_the_club_namesake(db_session, order, category):
    row = _validated(db_session, None, "BLAIN TRI")
    row.category = category
    db_session.flush()
    lines = [_youth_line(None, TCN, total_time="01:05:00"), _youth_line(None, "BLAIN TRI", total_time="01:06:00")]

    counts = _reads(db_session, lines[::order])

    assert counts == [2, 2, 2, 2]
    assert row.total_time == "00:59:00" and _anonymous(row) and not row.evidence_url
    member = next(p for p in db_session.query(Participation) if p is not row)
    assert (member.athlete.nom, member.total_time, member.evidence_url) == ("SAISIE", "01:05:00", None)


@pytest.mark.usefixtures("_tcn_is_ambiguous")
def test_an_adult_namesake_of_another_bib_and_club_gives_no_category(db_session):
    row = _entry(db_session, bib="1")
    row.club, row.course.name = "BLAIN TRI", YOUTH_HEAT
    db_session.flush()

    counts = _reads(db_session, [_line("2", club="TCN", category="SEM", event_name=YOUTH_HEAT)], times=3)

    assert counts == [2, 2, 2]
    assert _anonymous(row) and not (row.category or row.evidence_url)
    assert next(p for p in db_session.query(Participation) if p is not row).athlete.nom == "SAISIE"


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("line_club", ["nantes (44100)", ""], ids=["city", "empty"])
@pytest.mark.parametrize("club", [None, "Non licencié", "BLAIN TRI"], ids=["clubless", "unlicensed", "other"])
@pytest.mark.parametrize("bib", [None, "5"], ids=["bibless", "bib"])
def test_a_licensees_line_without_a_club_gives_only_its_label(db_session, bib, club, line_club):
    db_session.add(ClubMember(season=2025, nom="SAISIE", prenom="Sam", link_status=LINK_UNLINKED, source="file"))
    row = _validated(db_session, bib, club)

    counts = _reads(db_session, [_youth_line(bib, line_club, total_time="01:05:00")], times=3)

    if bib is None and club:
        # Without a common bib, an entry under a club may be a homonym of the licensee.
        assert counts == [2, 2, 2]
        assert _anonymous(row) and not row.evidence_url
        return
    assert counts == [1, 1, 1]
    assert (row.total_time, row.club, row.athlete.nom) == ("00:59:00", line_club, "SAISIE")
    assert row.evidence_url and row.splits


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("line_club", ["nantes (44100)", ""], ids=["city", "empty"])
@pytest.mark.parametrize("bib", [None, "5"], ids=["bibless", "bib"])
def test_a_line_without_a_club_does_not_keep_an_unlisted_youth_of_another_club_named(db_session, bib, line_club):
    row = _validated(db_session, bib, "BLAIN TRI")

    _reads(db_session, [_youth_line(bib, line_club, total_time="01:05:00")], times=3)

    assert all(map(_anonymous, db_session.query(Participation)))
    assert not row.evidence_url


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("order", [1, -1], ids=["own-line-first", "other-person-first"])
def test_the_proof_of_an_entry_never_goes_to_the_next_holder_of_its_bib(db_session, order):
    _validated(db_session, "5", "BLAIN TRI")
    lines = [_youth_line(None, "BLAIN TRI"), _youth_line("5", TCN, nom="AUTRE", prenom="Bo", total_time="01:05:00")]

    _reads(db_session, lines[::order], times=3)

    holder = db_session.query(Participation).filter_by(bib_number="5").one()
    assert (holder.athlete.nom, holder.total_time, holder.evidence_url) == ("AUTRE", "01:05:00", None)
    assert not any(p.evidence_url for p in db_session.query(Participation))


def _listed_member(db):
    db.add(ClubMember(season=2025, nom="SAISIE", prenom="Sam", link_status=LINK_UNLINKED, source="file"))
    db.flush()


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("order", [1, -1], ids=["adult-first", "youth-first"])
def test_a_namesake_youth_line_gives_no_category_to_an_adult_read_at_its_bib(db_session, order):
    row = _validated(db_session, "1", None)
    row.category = None
    db_session.flush()
    lines = [_line("1", category="SEM", club=""), _youth_line(None, "BLAIN TRI", total_time="01:05:00")]

    counts = _reads(db_session, lines[::order])

    assert counts == [1, 1, 1, 1]
    assert (row.athlete.nom, row.total_time, bool(row.evidence_url)) == ("SAISIE", "00:59:00", True)


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("order", [1, -1], ids=["adult-first", "youth-first"])
@pytest.mark.parametrize("club", [None, "BLAIN TRI"], ids=["clubless", "clubbed"])
def test_a_namesake_youth_line_gives_no_category_beside_a_compatible_adult_line(db_session, club, order):
    row = _validated(db_session, None, club)
    row.category = None
    db_session.flush()
    lines = [
        _line(None, category="SEM", club=club or ""),
        _youth_line(None, club or "", total_time="01:05:00"),
    ]

    counts = _reads(db_session, lines[::order])

    assert counts == [1, 1, 1, 1]
    assert (row.athlete.nom, row.total_time, bool(row.evidence_url)) == ("SAISIE", "00:59:00", True)


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("line_club", ["nantes (44100)", ""], ids=["city", "empty"])
def test_an_entry_does_not_borrow_the_line_of_a_licensee_already_stored(db_session, line_club):
    _listed_member(db_session)
    line = _youth_line("1", line_club, total_time="01:05:00")
    _persist(db_session, line)
    row = _validated(db_session, None, "BLAIN TRI")

    counts = _reads(db_session, [line], times=3)

    assert counts == [2, 2, 2]
    assert _anonymous(row) and not row.evidence_url
    member = db_session.query(Participation).filter_by(bib_number="1").one()
    assert (member.athlete.nom, member.total_time) == ("SAISIE", "01:05:00")


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("member_first", [True, False], ids=["member-entry-first", "other-entry-first"])
@pytest.mark.parametrize("member_bib", ["1", None], ids=["bib", "bibless"])
def test_an_entry_does_not_borrow_the_line_of_a_licensee_with_their_own_entry(db_session, member_bib, member_first):
    _listed_member(db_session)
    clubs = [(member_bib, TCN), (None, "BLAIN TRI")]
    rows = {club: _validated(db_session, bib, club) for bib, club in clubs[:: 1 if member_first else -1]}

    counts = _reads(db_session, [_youth_line("1", "", total_time="01:05:00")], times=3)

    assert len(set(counts)) == 1
    assert _anonymous(rows["BLAIN TRI"]) and not rows["BLAIN TRI"].evidence_url
    assert rows[TCN].athlete.nom == "SAISIE" and rows[TCN].evidence_url


@pytest.mark.usefixtures("_tcn_is_ambiguous")
def test_an_adult_entry_leaves_the_youth_licensee_line_their_own_result(db_session):
    _listed_member(db_session)
    row = _validated(db_session, None, "BLAIN TRI")
    row.category = "SEM"
    db_session.flush()

    counts = _reads(db_session, [_youth_line("2", "", total_time="01:05:00")], times=3)

    assert counts == [2, 2, 2]
    assert (row.club, row.athlete.nom, row.total_time, bool(row.evidence_url)) == ("BLAIN TRI", "SAISIE", "00:59:00", True)
    other = db_session.query(Participation).filter_by(bib_number="2").one()
    assert (other.athlete.nom, other.total_time) == ("SAISIE", "01:05:00")


@pytest.mark.usefixtures("_tcn_is_ambiguous")
@pytest.mark.parametrize("club", ["BLAIN TRI", "Non licencié"], ids=["other", "unlicensed"])
def test_an_entry_under_a_club_does_not_take_a_licensees_line_at_another_bib(db_session, club):
    _listed_member(db_session)
    row = _validated(db_session, None, club)

    counts = _reads(db_session, [_youth_line("5", "", total_time="01:05:00")], times=3)

    assert counts == [2, 2, 2]
    assert _anonymous(row) and not row.evidence_url
    member = db_session.query(Participation).filter_by(bib_number="5").one()
    assert (member.athlete.nom, member.total_time) == ("SAISIE", "01:05:00")


@pytest.mark.usefixtures("_tcn_is_ambiguous")
def test_a_clubless_entry_takes_a_licensees_line_at_another_bib(db_session):
    _listed_member(db_session)
    row = _validated(db_session, None, None)

    counts = _reads(db_session, [_youth_line("5", "", total_time="01:05:00")], times=3)

    assert counts == [1, 1, 1]
    assert (row.total_time, row.athlete.nom, bool(row.evidence_url)) == ("00:59:00", "SAISIE", True)

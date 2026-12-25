"""Collecte et rendu du récap hebdomadaire (#1363)."""
from datetime import date, datetime, time, timedelta

import httpx
import pytest

from app.core import http
from app.core.season import season_of
from app.models.club_member import ClubMember
from app.models.organisation import Organisation
from app.models.participation import Participation
from app.repositories import (
    athlete_repository,
    course_repository,
    participation_repository,
    user_repository,
)
from app.services import admin_badge_counts, opposition_service
from app.services.weekend_digest import (
    _QUEUES,
    DigestCourse,
    DigestDeliveryError,
    DigestPodium,
    build,
    collect,
    render,
    send,
    week_before,
)

SAT, SUN = date(2026, 10, 17), date(2026, 10, 18)
START, END = date(2026, 10, 12), date(2026, 10, 18)


@pytest.fixture(autouse=True)
def organisation(db_session):
    """The member-requests queue needs the default organisation, seeded by a migration."""
    db_session.add(Organisation(slug="tcn", name="TCN"))
    db_session.flush()


def _course(db_session, day=SAT, name="Tri de Nantes", *, imported=None):
    course = course_repository.get_or_create(db_session, name=name, event_date=day, event_type="triathlon-m")
    course.created_at = datetime.combine(imported or day, time(12))
    return course


def _result(db_session, course, prenom, nom, *, status="finisher", gender="M", pending=False, bib="1", **fields):
    athlete = athlete_repository.get_or_create(db_session, nom=nom, prenom=prenom, club="TCN", gender=gender)
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number=bib,
        club="TCN", status=status, is_pending_validation=pending, **fields,
    )
    db_session.flush()


@pytest.mark.parametrize("day", range(19, 26))
def test_week_before_is_the_previous_monday_to_sunday_even_for_a_late_rerun(day):
    assert week_before(date(2026, 10, day)) == (START, END)


def test_two_weekly_runs_never_overlap():
    first_start, first_end = week_before(date(2026, 10, 19))
    second_start, _ = week_before(date(2026, 10, 26))

    assert second_start == date(2026, 10, 19) == first_end + timedelta(days=1)
    assert (first_end - first_start).days == 6


def test_a_weekday_race_is_listed(db_session):
    _result(db_session, _course(db_session, date(2026, 10, 14), "Nocturne"), "Alice", "Martin")

    assert [course.name for course in collect(db_session, START, END)] == ["Nocturne"]


def test_collect_counts_classified_tcn_and_their_podiums(db_session):
    course = _course(db_session)
    _result(db_session, course, "Alice", "Martin", bib="1", rank_overall=2)
    _result(db_session, course, "Bea", "Durand", bib="2", rank_overall=10, rank_category=1)
    _result(db_session, course, "Carl", "Petit", bib="3", status="DNF")

    assert collect(db_session, START, END) == [
        DigestCourse(course.id, "Tri de Nantes", 2, [
            DigestPodium("Bea Durand", 1, "category"),
            DigestPodium("Alice Martin", 2, "overall"),
        ])
    ]


def test_collect_lists_courses_in_chronological_order(db_session):
    sunday_course = _course(db_session, SUN, "Aquathlon")
    saturday_course = _course(db_session, SAT, "Zeta Tri")
    _result(db_session, sunday_course, "Alice", "Martin")
    _result(db_session, saturday_course, "Bea", "Durand")

    assert [c.name for c in collect(db_session, START, END)] == ["Zeta Tri", "Aquathlon"]


def test_collect_ignores_courses_outside_the_week(db_session):
    for day in (date(2026, 10, 11), date(2026, 10, 19)):
        _result(db_session, _course(db_session, day, f"C{day}"), "Alice", "Martin", rank_overall=1)

    assert collect(db_session, START, END) == []


@pytest.mark.parametrize("imported", [START, END])
def test_an_older_race_imported_during_the_week_is_listed_with_its_date(db_session, imported):
    _result(db_session, _course(db_session, date(2026, 9, 12), imported=imported), "Alice", "Martin")

    text = build(db_session, date(2026, 10, 19), base_url="")

    assert "• Tri de Nantes (12/09/2026) : " in text


def test_a_race_is_announced_by_exactly_one_weekly_run(db_session):
    mondays = [date(2026, 10, 12) + timedelta(weeks=week) for week in range(6)]
    for days_late in range(16):
        course = _course(db_session, SUN, f"C{days_late}", imported=SUN + timedelta(days=days_late))
        _result(db_session, course, "Alice", "Martin")

    announced = [sorted(course.name for course in collect(db_session, *week_before(monday))) for monday in mondays]

    # Imported on the Sunday itself, then from Monday to Sunday of each following week.
    weeks = [[0], range(1, 8), range(8, 15), [15]]
    assert announced == [[], *(sorted(f"C{days_late}" for days_late in week) for week in weeks), []]


def test_importing_an_old_season_does_not_fill_the_digest(db_session):
    _result(db_session, _course(db_session, date(2025, 10, 18), imported=SAT), "Alice", "Martin")

    assert collect(db_session, START, END) == []


def test_collect_returns_nothing_for_an_empty_week(db_session):
    assert collect(db_session, START, END) == []


def test_opposed_athletes_and_youths_are_never_named(db_session):
    course = _course(db_session)
    _result(db_session, course, "", "Anonyme 12-34", bib="1", rank_overall=1)
    _result(db_session, course, "Jules", "Jeune", bib="2", category="MIH", rank_overall=5, rank_category=1)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == []
    assert digest.finishers == 2


def test_a_gender_podium_needs_a_known_gender(db_session):
    _result(db_session, _course(db_session), "Alex", "Inconnu", gender=None, rank_gender=1)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == []


def test_a_known_gender_gets_a_gender_podium(db_session):
    _result(db_session, _course(db_session), "Alice", "Martin", gender="F", rank_gender=1)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == [DigestPodium("Alice Martin", 1, "gender")]


def test_equal_ranks_are_ordered_by_name(db_session):
    course = _course(db_session)
    _result(db_session, course, "Zoe", "Zed", bib="1", rank_overall=1)
    _result(db_session, course, "Abel", "Aron", bib="2", rank_category=1)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Abel Aron", "Zoe Zed"]


def test_a_course_without_classified_tcn_is_still_listed(db_session):
    course = _course(db_session)
    _result(db_session, course, "Carl", "Petit", status="DNF")

    (digest,) = collect(db_session, START, END)
    text = render([digest], start=START, end=END, base_url="")

    assert digest.finishers == 0
    assert "0 TCN classé" in text


def test_pending_results_are_left_out(db_session):
    _result(db_session, _course(db_session), "Alice", "Martin", pending=True, rank_overall=1)

    assert collect(db_session, START, END) == []


def test_render_lists_each_course_with_its_link_and_podiums():
    text = render(
        [DigestCourse(12, "Tri & Co", 3, [DigestPodium("Alice Martin", 1, "overall")])],
        start=START, end=END, base_url="https://tcn.example",
    )

    assert "du 12/10 au 18/10/2026" in text
    assert "<https://tcn.example/courses/12|Tri &amp; Co>" in text
    assert "3 TCN classés" in text
    assert "🥇 Alice Martin (scratch)" in text


def test_render_without_base_url_shows_the_name_without_link():
    text = render([DigestCourse(12, "Tri & Co", 1, [])], start=START, end=END, base_url="")

    assert "Tri &amp; Co" in text
    assert "<" not in text
    assert "1 TCN classé" in text and "classés" not in text


def test_build_returns_none_for_an_empty_week(db_session):
    assert build(db_session, date(2026, 10, 19), base_url="") is None


def test_build_renders_the_week_before_the_given_day(db_session):
    _result(db_session, _course(db_session), "Jean", "Dupont")

    assert "Tri de Nantes" in build(db_session, date(2026, 10, 19), base_url="")


@pytest.fixture
def no_dns(monkeypatch):
    monkeypatch.setattr(http, "_resolve", lambda host, port: ["93.184.216.34"])


def test_send_posts_the_text_as_json(no_dns):
    seen = []

    def handler(request):
        request.read()
        seen.append(request)
        return httpx.Response(200)

    send("x", "https://hooks.slack.com/services/T/B/S", transport=httpx.MockTransport(handler))

    assert [(r.method, str(r.url), r.content) for r in seen] == [
        ("POST", "https://hooks.slack.com/services/T/B/S", b'{"text":"x"}')
    ]


def test_send_raises_on_a_slack_error(no_dns):
    with pytest.raises(DigestDeliveryError, match="404") as error:
        send("x", "https://hooks.slack.com/services/T/B/S", transport=httpx.MockTransport(lambda r: httpx.Response(404)))

    assert "hooks.slack.com" not in str(error.value)


def test_send_raises_on_a_network_error(no_dns):
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(DigestDeliveryError) as error:
        send("x", "https://hooks.slack.com/services/T/B/S", transport=httpx.MockTransport(handler))

    assert "hooks.slack.com" not in str(error.value)


def _relay(db_session, course, names, members=None, **fields):
    """A relay result; `members` (default: everyone) also raced solo for the club."""
    _result(db_session, course, *names[0], is_relay=True, **fields)
    row = db_session.query(Participation).filter_by(course_id=course.id, bib_number=fields.get("bib", "1")).one()
    team = [athlete_repository.get_or_create(db_session, nom=nom, prenom=prenom) for prenom, nom in names]
    participation_repository.replace_teammates(db_session, row, [athlete.id for athlete in team])
    earlier = _course(db_session, date(2026, 9, 5), "Ancienne")
    for prenom, nom in names if members is None else members:
        _result(db_session, earlier, prenom, nom, bib=None)


def test_a_relay_podium_names_the_whole_team(db_session):
    course = _course(db_session)
    _relay(db_session, course, [("Alice", "Martin"), ("Bea", "Durand"), ("Carl", "Petit")], rank_overall=2)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == [DigestPodium("Alice Martin, Bea Durand, Carl Petit", 2, "overall")]
    assert digest.finishers == 1


def test_a_mixed_relay_names_only_the_club_members(db_session):
    """The carrier gets no membership from the relay itself."""
    course = _course(db_session)
    names = [("Zoe", "Ailleurs"), ("Bea", "Durand"), ("Carl", "Voisin")]
    _relay(db_session, course, names, members=[("Bea", "Durand")], rank_overall=2)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Bea Durand"]


def test_a_licensed_teammate_is_a_member(db_session):
    course = _course(db_session)
    _relay(db_session, course, [("Alice", "Martin"), ("Bea", "Durand")], members=[], rank_overall=2)
    bea = athlete_repository.get_or_create(db_session, nom="Durand", prenom="Bea")
    db_session.add(ClubMember(
        season=season_of(SAT), nom="Durand", prenom="Bea", athlete_id=bea.id,
        link_status="auto", source="test",
    ))
    db_session.flush()

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Bea Durand"]


@pytest.mark.parametrize("earlier", [{"pending": True}, {"is_relay": True}])
def test_a_pending_or_relay_result_does_not_make_a_member(db_session, earlier):
    course = _course(db_session)
    _relay(db_session, course, [("Alice", "Martin"), ("Bea", "Durand")], members=[("Alice", "Martin")], rank_overall=2)
    _result(db_session, _course(db_session, date(2026, 8, 1), "Autre"), "Bea", "Durand", **earlier)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Alice Martin"]


def test_a_relay_without_any_member_is_shown_without_name(db_session):
    course = _course(db_session)
    _relay(db_session, course, [("Zoe", "Ailleurs"), ("Carl", "Voisin")], members=[], rank_overall=2)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == [DigestPodium("", 2, "overall")]
    assert "    🥈 relais (scratch)" in render([digest], start=START, end=END, base_url="")


def test_an_opposed_teammate_is_left_out_of_the_relay(db_session):
    course = _course(db_session)
    _relay(db_session, course, [("Alice", "Martin"), ("", "Anonyme 12-34")], bib="1", category="SEH", rank_overall=1)
    _relay(db_session, course, [("", "Anonyme 56-78"), ("Bea", "Durand")], bib="2", category="SEH", rank_overall=2)
    _relay(db_session, course, [("", "Anonyme 90-12"), ("", "Anonyme 34-56")], bib="3", category="SEH", rank_overall=3)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Alice Martin", "Bea Durand"]


def test_a_youth_relay_is_never_named(db_session):
    course = _course(db_session)
    _relay(db_session, course, [("Jules", "Jeune"), ("Lou", "Petit")], category="MIH", rank_overall=1)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == []


def test_a_mixed_team_category_is_not_a_youth_one(db_session):
    """#2133: « MIX » reads as « MI » (minime) to the import filter."""
    course = _course(db_session)
    _relay(db_session, course, [("Alice", "Martin"), ("Carl", "Petit")], category="MIX", rank_overall=1)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Alice Martin, Carl Petit"]


def test_a_mixed_team_missing_a_name_is_shown_without_any(db_session):
    """« MIX » says nothing of the age of the teammate left."""
    course = _course(db_session)
    _relay(db_session, course, [("Tom", "Martin"), ("Lou", "Petit")], category="MIX", rank_overall=1)
    athlete_repository.get_or_create(db_session, nom="Martin", prenom="Tom").birth_date = date(2014, 6, 1)
    db_session.flush()

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == [DigestPodium("", 1, "overall")]


@pytest.mark.parametrize("category", ["SEH", "V1M", "MIX", ""])
def test_a_youth_race_names_nobody_whatever_the_category(db_session, category):
    course = _course(db_session, name="Relais Kids")
    _relay(db_session, course, [("Paul", "Adulte"), ("Lou", "Petit")], category=category, rank_overall=1)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == []


@pytest.mark.parametrize("category", ["MIX", "SEX", ""])
@pytest.mark.parametrize("name", ["Duo parents-enfants", "Relais Parent / Enfant"])
def test_a_family_duo_is_shown_without_any_name(db_session, name, category):
    """Its child may have no known birth date, and the race name is not a youth signal (#2168)."""
    course = _course(db_session, name=name)
    _relay(db_session, course, [("Tom", "Martin"), ("Lou", "Petit")], category=category, rank_overall=1)

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == [DigestPodium("", 1, "overall")]


@pytest.mark.parametrize("marked_on", ["result", "course"])
@pytest.mark.parametrize(("raced_solo", "named"), [(True, "Alice Martin"), (False, "")])
def test_a_relay_without_team_names_its_carrier_only_if_a_member(db_session, marked_on, raced_solo, named):
    course = _course(db_session)
    course.is_relay = marked_on == "course"
    _result(db_session, course, "Alice", "Martin", is_relay=marked_on == "result", rank_overall=1)
    if raced_solo:
        _result(db_session, _course(db_session, date(2026, 9, 5), "Ancienne"), "Alice", "Martin")

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == [named]


@pytest.mark.parametrize("label", [
    "MARTIN Alice / VOISIN Carl",
    "MARTIN Alice & VOISIN Carl",
    "MARTIN Alice/VOISIN Carl",
    "MARTIN/VOISIN",
    "MARTIN Alice, VOISIN Carl",
])
def test_an_unmarked_team_label_is_never_named(db_session, label):
    _result(db_session, _course(db_session), "", label, rank_overall=2)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == [""]


@pytest.mark.parametrize(("prenom", "nom", "named"), [
    ("", "Zorro", "Zorro"),
    ("Jean-Pierre", "LE GALL-MARTIN", "Jean-Pierre LE GALL-MARTIN"),
])
def test_a_person_without_first_name_or_with_a_compound_name_stays_named(db_session, prenom, nom, named):
    _result(db_session, _course(db_session), prenom, nom, rank_overall=2)

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == [named]


def test_a_composed_team_on_an_unmarked_row_does_not_make_its_carrier_a_member(db_session):
    course = _course(db_session)
    names = [("Zoe", "Ailleurs"), ("Bea", "Durand")]
    _relay(db_session, course, names, members=[("Bea", "Durand")], rank_overall=2)
    db_session.query(Participation).filter_by(course_id=course.id).one().is_relay = False
    db_session.flush()

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == ["Bea Durand"]


def test_an_opposed_carrier_does_not_get_the_youth_teammate_named(db_session):
    """The opposition wipes the category (#1172), so the youth filter can no longer judge."""
    course = _course(db_session)
    _relay(db_session, course, [("Paul", "Adulte"), ("Lou", "Petit")], category="MIH", rank_overall=1)
    # The licensed youth keeps the result counted for the club once the carrier is gone.
    lou = athlete_repository.get_or_create(db_session, nom="Petit", prenom="Lou")
    db_session.add(ClubMember(
        season=season_of(SAT), nom="Petit", prenom="Lou", athlete_id=lou.id,
        link_status="auto", source="test",
    ))
    db_session.flush()
    actor = user_repository.create(db_session, email="arbitre@exemple.fr")
    opposition_service.apply(db_session, actor, nom="Adulte", prenom="Paul", requested_on=SAT, today=SAT)

    (digest,) = collect(db_session, START, END)

    assert db_session.query(Participation).filter_by(course_id=course.id).one().category == ""
    assert digest.podiums == [DigestPodium("", 1, "overall")]


@pytest.mark.parametrize(("born", "named"), [(2011, "Alice Martin"), (2010, "Alice Martin, Lou Petit")])
def test_a_teammate_born_a_youth_is_not_named(db_session, born, named):
    course = _course(db_session)
    _relay(db_session, course, [("Alice", "Martin"), ("Lou", "Petit")], category="SEH", rank_overall=1)
    athlete_repository.get_or_create(db_session, nom="Petit", prenom="Lou").birth_date = date(born, 6, 1)
    db_session.flush()

    (digest,) = collect(db_session, START, END)

    assert [podium.name for podium in digest.podiums] == [named]


def test_a_solo_athlete_born_a_youth_is_not_named(db_session):
    _result(db_session, _course(db_session), "Lou", "Petit", rank_overall=1)
    athlete_repository.get_or_create(db_session, nom="Petit", prenom="Lou").birth_date = date(2014, 6, 1)
    db_session.flush()

    (digest,) = collect(db_session, START, END)

    assert digest.podiums == []


def test_pending_queues_are_posted_even_without_any_race(db_session):
    _result(db_session, _course(db_session, date(2026, 9, 5)), "Alice", "Martin", pending=True)

    text = build(db_session, date(2026, 10, 19), base_url="https://tcn.example")

    assert text == "*À traiter* : <https://tcn.example/benevoles|Validation des épreuves> (1)"


def test_pending_queues_follow_the_board_without_naming_anyone(db_session):
    _result(db_session, _course(db_session), "Jean", "Dupont")
    _result(db_session, _course(db_session, date(2026, 9, 5), "Ancienne"), "Alice", "Martin", pending=True)

    board, queues = build(db_session, date(2026, 10, 19), base_url="").split("\n\n")

    assert "Tri de Nantes" in board
    assert queues == "*À traiter* : Validation des épreuves (1)"


def test_every_badge_queue_has_a_label_and_a_screen(db_session):
    assert set(_QUEUES) == set(admin_badge_counts.all_counts(db_session))

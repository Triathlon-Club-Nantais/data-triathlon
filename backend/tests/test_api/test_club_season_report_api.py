"""Bilan de saison du club (#1954) : chiffres, comparaison, et personne de nommé à tort."""
from datetime import date

import pytest

from app.core import counter_scope
from app.models.club_member import LINK_AUTO, SOURCE_FFTRI, ClubMember
from app.repositories import athlete_repository, course_repository, participation_repository


def _course(db, name="Triathlon", day=date(2025, 10, 4), event_type="triathlon-m", **extra):
    return course_repository.get_or_create(db, name=name, event_date=day, event_type=event_type, **extra)


def _result(db, course, nom, prenom="Alex", *, birth_date=None, **fields):
    athlete = athlete_repository.get_or_create(db, nom=nom, prenom=prenom, club="TCN")
    athlete.birth_date = birth_date
    fields = {"club": "TCN", "status": "finisher", "rank_overall": 1, "category": "SEM"} | fields
    return athlete, participation_repository.create(
        db, athlete_id=athlete.id, course_id=course.id, bib_number=nom, **fields
    )


def _report(client, season=2025):
    response = client.get("/api/v1/club/season-report", params={"season": season})
    assert response.status_code == 200
    return response.json()


def _named(report) -> set[str]:
    return {name for podium in report["podiums"] for name in podium["names"]}


def test_report_gives_the_closed_season_and_the_previous_one(client, db_session):
    raced, _ = _result(db_session, _course(db_session), "COUREUR")
    _result(db_session, _course(db_session, "Duathlon", date(2024, 10, 5), "duathlon-s"), "ANCIEN", rank_overall=12)
    db_session.add(ClubMember(
        season=2025, nom="COUREUR", prenom="Alex", licence_id="L1", athlete_id=raced.id,
        link_status=LINK_AUTO, source=SOURCE_FFTRI,
    ))
    db_session.commit()

    report = _report(client)

    assert report["current"] == {
        "season": 2025, "participations": 1, "events": 1, "athletes": 1, "licensees_raced": 1,
        "podiums": 1, "by_type": {"triathlon-m": 1},
    }
    assert report["previous"] == {
        "season": 2024, "participations": 1, "events": 1, "athletes": 1, "licensees_raced": None,
        "podiums": 0, "by_type": {"duathlon-s": 1},
    }
    assert _named(report) == {"Alex COUREUR"}


def test_report_never_names_a_minor_but_counts_the_podium(client, db_session):
    course = _course(db_session)
    _result(db_session, course, "ADULTE", category="V1H")
    _result(db_session, course, "MINIME", category="MIH")
    _result(db_session, course, "CADET", category="CAH")
    _result(db_session, course, "JUNIOR", category="JUF")
    _result(db_session, course, "INCONNU", category="")
    _result(db_session, course, "DIXSEPT", birth_date=date(2007, 10, 5))
    _result(db_session, course, "MAJEUR", birth_date=date(2007, 10, 4), category="JUH")
    db_session.commit()

    report = _report(client)

    assert report["current"]["podiums"] == 7
    assert _named(report) == {"Alex ADULTE", "Alex MAJEUR"}


def test_report_names_relay_teammates_only_when_their_birth_date_proves_them_adult(client, db_session):
    course = _course(db_session, "Relais", is_relay=True)
    adult, relay = _result(db_session, course, "GRAND", birth_date=date(1990, 1, 1), is_relay=True)
    adult_solo, _ = _result(db_session, _course(db_session), "GRAND", birth_date=date(1990, 1, 1))
    unknown, _ = _result(db_session, _course(db_session, "Solo"), "FLOU")
    participation_repository.replace_teammates(db_session, relay, [adult.id, unknown.id])
    db_session.commit()

    relays = [podium for podium in _report(client)["podiums"] if podium["event_name"] == "Relais"]

    assert [podium["names"] for podium in relays] == [["Alex GRAND"]]


def test_report_does_not_name_an_opposed_athlete(client, db_session):
    _result(db_session, _course(db_session), "Anonyme Triathlon-12", "")
    db_session.commit()

    report = _report(client)

    assert report["current"]["podiums"] == 1
    assert report["podiums"] == []


def test_report_names_nobody_on_a_parent_and_child_race(client, db_session):
    _result(db_session, _course(db_session, "Aquathlon Parents Enfants"), "PARENT")
    db_session.commit()

    report = _report(client)

    assert report["current"]["podiums"] == 1
    assert report["podiums"] == []


def test_report_does_not_name_a_teammate_from_another_club(client, db_session):
    course = _course(db_session, "Relais", is_relay=True)
    member, relay = _result(db_session, course, "GRAND", birth_date=date(1990, 1, 1), is_relay=True)
    # La fiche de membre se prouve par un résultat individuel.
    _result(db_session, _course(db_session), "GRAND", birth_date=date(1990, 1, 1), rank_overall=40, rank_category=40)
    guest = athlete_repository.get_or_create(db_session, nom="AILLEURS", prenom="Alex", club="ASPTT")
    guest.birth_date = date(1990, 1, 1)
    participation_repository.replace_teammates(db_session, relay, [member.id, guest.id])
    db_session.commit()

    assert _named(_report(client)) == {"Alex GRAND"}


def test_report_does_not_name_on_a_youth_category_despite_an_adult_birth_date(client, db_session):
    _result(db_session, _course(db_session), "DOUTE", birth_date=date(1990, 1, 1), category="MIH")
    db_session.commit()

    assert _report(client)["podiums"] == []


@pytest.mark.parametrize("label", ["DUPONT, DURAND", "DUPONT / DURAND"])
def test_report_does_not_publish_a_team_label(client, db_session, label):
    _result(db_session, _course(db_session), label, "")
    db_session.commit()

    report = _report(client)

    assert report["current"]["podiums"] == 1
    assert report["podiums"] == []


def test_report_counts_licensees_within_the_asked_disciplines(client, db_session):
    athlete, _ = _result(db_session, _course(db_session, "Trail", event_type="trail"), "SENTIER")
    db_session.add(ClubMember(
        season=2025, nom="SENTIER", prenom="Alex", licence_id="L1", athlete_id=athlete.id,
        link_status=LINK_AUTO, source=SOURCE_FFTRI,
    ))
    db_session.commit()

    raced = {
        federal_only: client.get(
            "/api/v1/club/season-report", params={"season": 2025, "federal_only": federal_only}
        ).json()["current"]["licensees_raced"]
        for federal_only in (True, False)
    }

    assert raced == {True: 0, False: 1}


def test_report_lists_the_disciplines_left_out_as_set_in_admin(client, db_session, monkeypatch):
    monkeypatch.setattr(counter_scope, "non_federal_disciplines", lambda: frozenset({"trail", "natation"}))

    assert _report(client)["excluded_disciplines"] == ["natation", "trail"]

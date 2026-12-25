"""Identity cases for an admin to decide (#908, #967, epic #1146)."""
from datetime import date

import pytest

from app.core.exceptions import DomainError, DuplicateError, NotFoundError
from app.models.admin_action_log import AdminActionLog
from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.club_alias import ClubAlias
from app.models.club_member import ClubMember
from app.repositories import (
    athlete_known_club_repository,
    course_repository,
    participation_repository,
    user_repository,
)
from app.services import athlete_identity_review

TCN = "Triathlon Club Nantais"


def _athlete(db, nom, prenom, **fields) -> Athlete:
    athlete = Athlete(nom=nom, prenom=prenom, **fields)
    db.add(athlete)
    db.flush()
    return athlete


def _course(db, name="Tri A", **fields):
    return course_repository.get_or_create(
        db, name=name, event_date=date(2026, 5, 16), event_type="triathlon-m", **fields
    )


def _result(db, athlete, course, bib, **fields):
    return participation_repository.create(
        db, athlete_id=athlete.id, course_id=course.id, bib_number=bib, status="finisher", **fields
    )


def _reasons(db) -> list[tuple[str, list[int]]]:
    return [
        (candidate["reason"], [a["id"] for a in candidate["athletes"]])
        for candidate in athlete_identity_review.find_candidates(db)
    ]


def test_a_club_record_with_two_bibs_on_one_race_is_listed_with_its_conflict(db_session):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    course = _course(db_session)
    _result(db_session, member, course, "1", category="M25-29", total_time="02:00:00")
    _result(db_session, member, course, "2", category="M45-49", total_time="02:10:00")

    [candidate] = athlete_identity_review.find_candidates(db_session)

    assert candidate["reason"] == "same_course_bibs" and candidate["reason_label"]
    assert [a["id"] for a in candidate["athletes"]] == [member.id]
    assert candidate["athletes"][0]["categories"] == ["M25-29", "M45-49"]
    [conflict] = candidate["conflicts"]
    assert (conflict["course_id"], sorted(e["bib"] for e in conflict["entries"])) == (course.id, ["1", "2"])


def test_a_record_outside_the_club_with_two_bibs_is_not_listed(db_session):
    outsider = _athlete(db_session, "MARTIN", "Thomas", club="AUTRE CLUB")
    course = _course(db_session)
    _result(db_session, outsider, course, "1")
    _result(db_session, outsider, course, "2")

    assert _reasons(db_session) == []


def test_a_club_result_on_a_record_counts_even_when_the_record_club_differs(db_session):
    """Le club se lit sur la fiche ou sur les résultats en conflit (Q1)."""
    athlete = _athlete(db_session, "MARTIN", "Thomas", club="AUTRE CLUB")
    course = _course(db_session)
    _result(db_session, athlete, course, "1", club=TCN)
    _result(db_session, athlete, course, "2")

    assert _reasons(db_session) == [("same_course_bibs", [athlete.id])]


def test_homonyms_are_listed_only_when_one_belongs_to_the_club(db_session):
    principal = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    homonym = _athlete(db_session, "MARTIN", "Thomas", homonym_rank=1)
    _athlete(db_session, "DURAND", "Paul")
    _athlete(db_session, "DURAND", "Paul", homonym_rank=1)

    assert _reasons(db_session) == [("club_homonym", [principal.id, homonym.id])]


def _licence(db, athlete, season=2024):
    db.add(ClubMember(season=season, nom=athlete.nom, prenom=athlete.prenom, athlete_id=athlete.id,
                      link_status="auto", source="fftri"))
    db.flush()


def test_a_licensed_record_with_two_bibs_is_listed_whatever_its_club(db_session):
    """#1231 : la licence fait la fiche du club, même sans résultat qui compte."""
    licensed = _athlete(db_session, "MARTIN", "Thomas", club="LE PERREUX-SUR-MARNE (94170)")
    course = _course(db_session)
    _result(db_session, licensed, course, "1")
    _result(db_session, licensed, course, "2")
    _licence(db_session, licensed)

    assert _reasons(db_session) == [("same_course_bibs", [licensed.id])]


def test_homonyms_are_listed_when_one_is_a_licensed_member(db_session):
    licensed = _athlete(db_session, "MARTIN", "Thomas", club="LE PERREUX-SUR-MARNE (94170)")
    homonym = _athlete(db_session, "MARTIN", "Thomas", homonym_rank=1)
    _licence(db_session, licensed)

    assert _reasons(db_session) == [("club_homonym", [licensed.id, homonym.id])]


def test_a_swapped_pair_the_recovery_would_not_merge_is_listed(db_session):
    """Q3 : sans club ni genre communs, la reprise ne fusionne pas ; la paire va en revue."""
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    second = _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")

    assert _reasons(db_session) == [("swapped", [first.id, second.id])]


def test_a_swapped_pair_the_recovery_will_merge_is_not_listed(db_session):
    _athlete(db_session, "DUPONT", "Jean", club="CLUB", gender="M")
    _athlete(db_session, "JEAN", "Dupont", club="club ", gender="")

    assert _reasons(db_session) == []


def test_a_swapped_pair_on_one_race_is_listed_even_with_agreeing_signals(db_session):
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN)
    second = _athlete(db_session, "JEAN", "Dupont", club=TCN)
    course = _course(db_session)
    _result(db_session, first, course, "1")
    _result(db_session, second, course, "2")

    [candidate] = athlete_identity_review.find_candidates(db_session)

    assert candidate["reason"] == "swapped"
    assert [c["course_id"] for c in candidate["conflicts"]] == [course.id]


def test_a_concatenated_pair_is_listed(db_session):
    split = _athlete(db_session, "DUPONT", "Jean", club=TCN)
    whole = _athlete(db_session, "DUPONT JEAN", "", club="B")

    assert _reasons(db_session) == [("concatenated", [split.id, whole.id])]


def test_a_principal_record_on_a_variant_of_another_one_is_listed(db_session):
    """Même club des deux côtés : la règle de la reprise ne s'applique pas à ce motif."""
    kept = _athlete(db_session, "DUPONT", "Jean", club="CLUB", gender="M")
    db_session.add(AthleteAlias(last_name_key="dupomt", first_name_key="jean", athlete_id=kept.id))
    recreated = _athlete(db_session, "DUPOMT", "Jean", club="CLUB", gender="M")

    assert _reasons(db_session) == [("alias_collision", [kept.id, recreated.id])]


def test_candidates_come_in_a_stable_order(db_session):
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    second = _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")
    principal = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    homonym = _athlete(db_session, "MARTIN", "Thomas", homonym_rank=1)

    assert _reasons(db_session) == [
        ("club_homonym", [principal.id, homonym.id]), ("swapped", [first.id, second.id])
    ]


def test_an_ignored_pair_is_no_longer_listed_and_the_gesture_is_logged(db_session):
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    second = _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")
    admin = user_repository.create(db_session, email="admin@exemple.fr")

    out = athlete_identity_review.ignore_pair(
        db_session, athlete_id_a=second.id, athlete_id_b=first.id, user_id=admin.id
    )

    assert (out["athlete_id_a"], out["athlete_id_b"]) == (first.id, second.id)
    assert _reasons(db_session) == []
    [entry] = db_session.query(AdminActionLog).all()
    assert (entry.action, entry.entity_id) == ("athlete_identity.ignore", first.id)


def test_ignoring_a_pair_refuses_bad_requests(db_session):
    first = _athlete(db_session, "DUPONT", "Jean")
    second = _athlete(db_session, "JEAN", "Dupont")
    admin = user_repository.create(db_session, email="admin@exemple.fr")

    with pytest.raises(DomainError) as same:
        athlete_identity_review.ignore_pair(db_session, athlete_id_a=first.id, athlete_id_b=first.id, user_id=admin.id)
    assert same.value.status_code == 400
    with pytest.raises(NotFoundError):
        athlete_identity_review.ignore_pair(db_session, athlete_id_a=first.id, athlete_id_b=999, user_id=admin.id)
    athlete_identity_review.ignore_pair(db_session, athlete_id_a=first.id, athlete_id_b=second.id, user_id=admin.id)
    with pytest.raises(DuplicateError):
        athlete_identity_review.ignore_pair(db_session, athlete_id_a=second.id, athlete_id_b=first.id, user_id=admin.id)


def test_the_recovery_signal_rule_needs_values_on_both_sides():
    """Q3, A1 : même club ou même genre, renseigné des deux côtés, et jamais une même épreuve."""
    signals = athlete_identity_review.recovery_would_merge

    assert signals(Athlete(club="Club ", gender=""), Athlete(club="club", gender="M"), shared_course=False, blocked=False)
    assert signals(Athlete(club=None, gender="F"), Athlete(club="", gender="F"), shared_course=False, blocked=False)
    assert not signals(Athlete(club=None, gender=""), Athlete(club=None, gender=""), shared_course=False, blocked=False)
    assert not signals(Athlete(club="A", gender="M"), Athlete(club="A", gender="M"), shared_course=True, blocked=False)
    assert not signals(Athlete(club="A", gender="M"), Athlete(club="A", gender="M"), shared_course=False, blocked=True)



def test_two_bibless_results_of_one_club_record_are_not_listed(db_session):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    course = _course(db_session)
    _result(db_session, member, course, None)
    _result(db_session, member, course, None)

    assert _reasons(db_session) == []


def test_a_relay_is_never_a_two_bib_case(db_session):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    relay = _course(db_session, "Relais", is_relay=True)
    _result(db_session, member, relay, "1")
    _result(db_session, member, relay, "2")

    assert _reasons(db_session) == []


def test_a_club_homonym_is_listed_when_the_club_member_is_the_homonym(db_session):
    principal = _athlete(db_session, "MARTIN", "Thomas")
    homonym = _athlete(db_session, "MARTIN", "Thomas", homonym_rank=1, club=TCN)

    assert _reasons(db_session) == [("club_homonym", [principal.id, homonym.id])]


def test_three_homonyms_give_one_case_per_pair_and_each_can_be_set_aside(db_session):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    second = _athlete(db_session, "MARTIN", "Thomas", homonym_rank=1)
    third = _athlete(db_session, "MARTIN", "Thomas", homonym_rank=2)
    admin = user_repository.create(db_session, email="admin@exemple.fr")

    assert _reasons(db_session) == [
        ("club_homonym", [member.id, second.id]), ("club_homonym", [member.id, third.id]),
    ]
    for other in (second, third):
        athlete_identity_review.ignore_pair(db_session, athlete_id_a=member.id, athlete_id_b=other.id, user_id=admin.id)
    assert _reasons(db_session) == []


def test_a_concatenated_pair_the_recovery_will_merge_is_not_listed(db_session):
    _athlete(db_session, "DUPONT", "Jean", club="CLUB")
    _athlete(db_session, "DUPONT JEAN", "", club="club")

    assert _reasons(db_session) == []


def test_a_pair_the_merge_would_refuse_stays_listed_despite_agreeing_signals(db_session):
    """Deux comptes membres : la reprise ne pourra pas fusionner, la paire reste en revue."""
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    second = _athlete(db_session, "JEAN", "Dupont", club=TCN, gender="M")
    for athlete, email in [(first, "a@x.fr"), (second, "b@x.fr")]:
        user_repository.create(db_session, email=email).athlete_id = athlete.id
    db_session.flush()

    assert _reasons(db_session) == [("swapped", [first.id, second.id])]


def test_a_pair_on_one_relay_counts_as_a_shared_race(db_session):
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN)
    second = _athlete(db_session, "JEAN", "Dupont", club=TCN)
    relay = _result(db_session, first, _course(db_session, "Relais", is_relay=True), "9")
    participation_repository.replace_teammates(db_session, relay, [first.id, second.id])

    assert _reasons(db_session) == [("swapped", [first.id, second.id])]


def test_a_pair_is_listed_once_under_its_first_reason(db_session):
    kept = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    db_session.add(AthleteAlias(last_name_key="jean", first_name_key="dupont", athlete_id=kept.id))
    recreated = _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")

    assert _reasons(db_session) == [("swapped", [kept.id, recreated.id])]


def test_numbered_or_placeholder_records_are_left_out_of_swapped_and_concatenated(db_session):
    _athlete(db_session, "CIC", "7", club="A")
    _athlete(db_session, "7", "Cic", club="B")
    _athlete(db_session, "DOSSARD", "12", club="A")
    _athlete(db_session, "DOSSARD 12", "", club="B")

    assert _reasons(db_session) == []


def test_cases_of_one_reason_come_by_smallest_id(db_session):
    late = _athlete(db_session, "ZORRO", "Ana", club=TCN, gender="M")
    early_twin = _athlete(db_session, "ANA", "Zorro", club="B", gender="F")
    other = _athlete(db_session, "BERT", "Luc", club=TCN, gender="M")
    other_twin = _athlete(db_session, "LUC", "Bert", club="B", gender="F")

    assert _reasons(db_session) == [("swapped", [late.id, early_twin.id]), ("swapped", [other.id, other_twin.id])]


def test_the_count_matches_the_list(db_session):
    _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")

    assert athlete_identity_review.count(db_session) == len(athlete_identity_review.find_candidates(db_session)) == 1


@pytest.fixture
def admin(db_session):
    return user_repository.create(db_session, email="admin-clubs@exemple.fr")


@pytest.mark.parametrize("total_time", [None, "", "00:00:00"])
def test_a_dns_bib_without_time_or_rank_is_not_a_second_bib(db_session, total_time):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    course = _course(db_session)
    _result(db_session, member, course, "1", total_time="02:00:00", rank_overall=3)
    participation_repository.create(
        db_session, athlete_id=member.id, course_id=course.id, bib_number="2", status="DNS", total_time=total_time
    )

    assert _reasons(db_session) == []


@pytest.mark.parametrize("outcome", [{"total_time": "02:10:00"}, {"rank_overall": 40}])
def test_a_dns_bib_with_a_time_or_a_rank_stays_a_second_bib(db_session, outcome):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    course = _course(db_session)
    _result(db_session, member, course, "1", total_time="02:00:00")
    participation_repository.create(
        db_session, athlete_id=member.id, course_id=course.id, bib_number="2", status="DNS", **outcome
    )

    assert _reasons(db_session) == [("same_course_bibs", [member.id])]


@pytest.mark.parametrize("nom,prenom", [("JEAN", "Dupont"), ("DUPONT JEAN", "")])
def test_a_pair_outside_the_club_is_not_listed(db_session, nom, prenom):
    _athlete(db_session, "DUPONT", "Jean", club="A")
    _athlete(db_session, nom, prenom, club="B")

    assert _reasons(db_session) == []


def test_a_pair_is_listed_when_only_a_counted_result_ties_it_to_the_club(db_session):
    split = _athlete(db_session, "DUPONT", "Jean", club="A")
    whole = _athlete(db_session, "DUPONT JEAN", "", club="B")
    _result(db_session, whole, _course(db_session), "1", club=TCN)

    assert _reasons(db_session) == [("concatenated", [split.id, whole.id])]


@pytest.mark.parametrize(
    "label",
    [".", "-", "Fém", "Mas", "Femme", "Femmes", "Homme", "Hommes", "F", "M", "H", "INDIV LIGUE PAYS DE LA LOIRE", "LIGUE PAYS DE LOIRE"],
)
def test_a_label_that_is_no_club_opens_no_multi_club_case(db_session, label):
    _member_with_clubs(db_session, TCN, label)

    assert _reasons(db_session) == []


def _member_with_clubs(db, *clubs):
    member = _athlete(db, "MARTIN", "Thomas", club=TCN)
    for index, club in enumerate(clubs):
        _result(db, member, _course(db, f"Tri {index}"), str(index), club=club)
    return member


def test_a_member_record_with_another_unconfirmed_club_is_listed(db_session):
    member = _member_with_clubs(
        db_session, TCN, "Vendôme Triathlon", "Vendôme Triathlon", "VENDOME TRIATHLON", "nantes (44100)"
    )

    [candidate] = athlete_identity_review.find_candidates(db_session)

    assert (candidate["reason"], [a["id"] for a in candidate["athletes"]]) == ("multi_club", [member.id])
    assert candidate["clubs"] == [{"club": "Vendôme Triathlon", "club_key": "vendometriathlon", "results": 3}]


def test_a_record_outside_the_club_or_with_one_club_is_not_listed(db_session):
    outsider = _athlete(db_session, "DUPONT", "Jean")
    _result(db_session, outsider, _course(db_session, "Tri A"), "1", club="ASPTT")
    _result(db_session, outsider, _course(db_session, "Tri B"), "2", club="Vendôme Triathlon")
    _member_with_clubs(db_session, TCN, TCN)

    assert _reasons(db_session) == []


def test_a_confirmed_club_leaves_the_review(db_session, admin):
    member = _member_with_clubs(db_session, TCN, "Vendôme Triathlon")

    out = athlete_identity_review.confirm_club(
        db_session, athlete_id=member.id, club_key="vendometriathlon", user_id=admin.id
    )

    assert (out["athlete_id"], out["club_key"]) == (member.id, "vendometriathlon")
    assert _reasons(db_session) == []
    [log] = db_session.query(AdminActionLog).filter_by(action="athlete_identity.confirm_club").all()
    assert log.payload == {"club_key": "vendometriathlon"}
    with pytest.raises(DuplicateError):
        athlete_identity_review.confirm_club(
            db_session, athlete_id=member.id, club_key="vendometriathlon", user_id=admin.id
        )
    with pytest.raises(NotFoundError):
        athlete_identity_review.confirm_club(db_session, athlete_id=99999, club_key="x", user_id=admin.id)
    with pytest.raises(DomainError):
        athlete_identity_review.confirm_club(db_session, athlete_id=member.id, club_key=" ", user_id=admin.id)


def test_the_count_includes_multi_club_cases(db_session):
    _member_with_clubs(db_session, TCN, "Vendôme Triathlon")

    assert athlete_identity_review.count(db_session) == 1


def test_a_licence_only_member_with_one_foreign_club_is_listed(db_session):
    athlete = _athlete(db_session, "MARTIN", "Thomas")
    db_session.add(ClubMember(
        season=2026, nom="MARTIN", prenom="Thomas", athlete_id=athlete.id, link_status="manual", source="test"
    ))
    db_session.flush()
    _result(db_session, athlete, _course(db_session, "Tri A"), "1", club="Vendôme Triathlon")

    assert _reasons(db_session) == [("multi_club", [athlete.id])]


def test_only_the_unconfirmed_club_is_listed_when_another_is_confirmed(db_session, admin):
    member = _member_with_clubs(db_session, TCN, "Vendôme Triathlon", "ASPTT Nantes")
    athlete_identity_review.confirm_club(
        db_session, athlete_id=member.id, club_key="vendometriathlon", user_id=admin.id
    )

    [candidate] = athlete_identity_review.find_candidates(db_session)

    assert [club["club"] for club in candidate["clubs"]] == ["ASPTT Nantes"]


def test_a_club_alias_collapses_two_names_into_one_key(db_session):
    db_session.add(ClubAlias(alias_normalized="vendome tri", canonical_name="Vendôme Triathlon"))
    db_session.flush()
    _member_with_clubs(db_session, TCN, "Vendôme Triathlon", "VENDOME TRI")

    [candidate] = athlete_identity_review.find_candidates(db_session)

    assert [(club["club_key"], club["results"]) for club in candidate["clubs"]] == [("vendometriathlon", 2)]


def test_a_tie_between_two_labels_names_the_club_deterministically(db_session):
    _member_with_clubs(db_session, TCN, "VENDOME TRIATHLON", "Vendôme Triathlon")

    [candidate] = athlete_identity_review.find_candidates(db_session)

    assert candidate["clubs"][0]["club"] == "VENDOME TRIATHLON"


def test_confirming_a_club_the_record_does_not_carry_is_refused(db_session, admin):
    member = _member_with_clubs(db_session, TCN, "Vendôme Triathlon")

    with pytest.raises(DomainError):
        athlete_identity_review.confirm_club(
            db_session, athlete_id=member.id, club_key="unknownclub", user_id=admin.id
        )


def test_a_confirmed_club_is_named_by_its_most_frequent_label_on_the_record(db_session, admin):
    member = _member_with_clubs(db_session, TCN, "VENDOME TRIATHLON", "Vendôme Triathlon", "Vendôme Triathlon")
    athlete_identity_review.confirm_club(
        db_session, athlete_id=member.id, club_key="vendometriathlon", user_id=admin.id
    )

    [club] = athlete_identity_review.list_confirmed_clubs(db_session)

    assert (club["club_key"], club["club"]) == ("vendometriathlon", "Vendôme Triathlon")


def test_a_confirmed_club_the_record_no_longer_carries_is_named_from_the_whole_base(db_session, admin):
    member = _athlete(db_session, "MARTIN", "Thomas", club=TCN)
    other = _athlete(db_session, "DURAND", "Paul")
    _result(db_session, other, _course(db_session), "1", club="Vendôme Triathlon")
    athlete_known_club_repository.add(db_session, athlete_id=member.id, club_key="vendometriathlon", user_id=admin.id)
    athlete_known_club_repository.add(db_session, athlete_id=member.id, club_key="unknownclub", user_id=admin.id)

    clubs = athlete_identity_review.list_confirmed_clubs(db_session)

    assert sorted((club["club_key"], club["club"]) for club in clubs) == [
        ("unknownclub", "unknownclub"),
        ("vendometriathlon", "Vendôme Triathlon"),
    ]


def test_the_list_and_its_count_are_kept_in_memory_until_a_commit(db_session):
    # #1352, #1384 : ni la liste ni la pastille ne relancent la revue entière à chaque page.
    _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")
    assert athlete_identity_review.count(db_session) == 1

    _athlete(db_session, "MARTIN", "Paul", club=TCN, gender="M")
    _athlete(db_session, "PAUL", "Martin", club="B", gender="F")
    assert len(athlete_identity_review.cached_candidates(db_session)) == 1
    assert athlete_identity_review.count(db_session) == 1

    db_session.commit()
    assert len(athlete_identity_review.cached_candidates(db_session)) == 2
    assert athlete_identity_review.count(db_session) == 2


def test_an_arbitration_refreshes_the_count(db_session, admin):
    first = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    second = _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")
    assert athlete_identity_review.count(db_session) == 1

    athlete_identity_review.ignore_pair(
        db_session, athlete_id_a=first.id, athlete_id_b=second.id, user_id=admin.id
    )
    db_session.commit()

    assert athlete_identity_review.count(db_session) == 0


def test_merging_the_pair_refreshes_the_count(db_session, admin):
    from app.services import athlete_merge

    first = _athlete(db_session, "DUPONT", "Jean", club=TCN, gender="M")
    second = _athlete(db_session, "JEAN", "Dupont", club="B", gender="F")
    assert athlete_identity_review.count(db_session) == 1

    athlete_merge.merge_athletes(db_session, kept_id=first.id, absorbed_id=second.id, user_id=admin.id)
    db_session.commit()

    assert athlete_identity_review.count(db_session) == 0

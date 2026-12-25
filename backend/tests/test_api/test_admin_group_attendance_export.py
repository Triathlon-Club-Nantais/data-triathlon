"""CSV export of a training group's season attendance (#1958). Data about minors."""
import csv
import io
from datetime import date

import pytest

from app.api.v1.auth import session_cookie_name
from app.core.config import get_settings
from app.models.admin_action_log import AdminActionLog
from app.models.organisation import Organisation
from app.models.role_permission import RolePermission
from app.repositories import (
    profile_repository,
    role_repository,
    training_group_repository,
    training_session_repository,
    user_repository,
    user_role_repository,
)
from app.services.auth import session as session_service

GROUPS = "/api/v1/admin/training-groups"
HEADER = ["Nom", "Prénom", "Catégorie", "Séances pointées", "Présences", "Taux de présence (%)"]


@pytest.fixture
def organisation_id(db_session) -> int:
    return db_session.query(Organisation).filter_by(slug="tcn").one().id


@pytest.fixture
def group(db_session, organisation_id):
    created = training_group_repository.create(db_session, organisation_id=organisation_id, name="Benjamins")
    db_session.commit()
    return created


def _young(db_session, organisation_id, last_name, first_name="Alix", **fields):
    return profile_repository.create(
        db_session, organisation_id=organisation_id, first_name=first_name, last_name=last_name, **fields
    )


def _session(db_session, group, day: date, presences: dict):
    session = training_session_repository.create(db_session, date=day)
    training_session_repository.set_groups(db_session, session, [group] if group else [])
    for profile, present in presences.items():
        training_session_repository.add_participant(
            db_session, training_session_id=session.id, profile_id=profile.id, present=present
        )
    db_session.commit()


def _rows(response) -> list[list[str]]:
    assert response.content.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))


def test_one_row_per_young_over_the_chosen_season(client, db_session, organisation_id, group):
    martin = _young(db_session, organisation_id, "Martin", birth_date=date(2013, 4, 1))
    durand = _young(db_session, organisation_id, "Durand")
    _session(db_session, group, date(2024, 11, 2), {martin: True, durand: False})
    _session(db_session, group, date(2025, 3, 1), {martin: False, durand: None})
    _session(db_session, group, date(2025, 10, 31), {martin: True})
    _session(db_session, group, date(2025, 11, 1), {martin: True})  # next season
    _session(db_session, None, date(2025, 3, 2), {martin: True})  # not this group's

    response = client.get(f"{GROUPS}/{group.id}/attendance-export?season=2025")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"] == f'attachment; filename="assiduite-groupe-{group.id}-2024-2025.csv"'
    assert _rows(response) == [
        HEADER,
        ["Durand", "Alix", "", "1", "0", "0"],
        ["Martin", "Alix", "Pupille", "3", "2", "67"],
    ]


def test_the_current_season_also_lists_members_never_pointed(client, db_session, organisation_id, group):
    member = _young(db_session, organisation_id, "Martin")
    gone = _young(db_session, organisation_id, "Parti")
    gone.membership_ended_on = date(2000, 1, 1)
    for profile in (member, gone):
        training_group_repository.add_member(db_session, training_group_id=group.id, profile_id=profile.id)
    db_session.commit()
    today = date.today()
    season = today.year + 1 if today.month >= 11 else today.year

    current = client.get(f"{GROUPS}/{group.id}/attendance-export?season={season}")
    past = client.get(f"{GROUPS}/{group.id}/attendance-export?season={season - 1}")

    assert _rows(current) == [HEADER, ["Martin", "Alix", "", "0", "0", ""]]
    assert _rows(past) == [HEADER]


def test_neither_emergency_contact_nor_notes_and_formulas_are_neutralised(client, db_session, organisation_id, group):
    young = _young(
        db_session, organisation_id, "=cmd()", "@Alix", emergency_contact="06 00 00 00 00", notes="Asthme"
    )
    _session(db_session, group, date(2025, 3, 1), {young: True})

    response = client.get(f"{GROUPS}/{group.id}/attendance-export?season=2025")

    assert "06 00" not in response.text and "Asthme" not in response.text
    assert _rows(response)[1][:2] == ["'=cmd()", "'@Alix"]


def test_the_export_is_journalled_without_any_name(client, db_session, organisation_id, group):
    young = _young(db_session, organisation_id, "Martin")
    _session(db_session, group, date(2025, 3, 1), {young: True})

    client.get(f"{GROUPS}/{group.id}/attendance-export?season=2025")

    entry = db_session.query(AdminActionLog).one()
    assert (entry.action, entry.entity_type, entry.entity_id) == (
        "training_group.attendance_export", "training_group", group.id
    )
    assert entry.payload == {"season": 2025}


def test_the_export_is_refused_without_jeunes_read(client, db_session, organisation_id, group):
    role = role_repository.create(db_session, slug="encadrant", name="Encadrant")
    role.permissions.append(RolePermission(permission_code="jeunes:write"))
    user = user_repository.create(db_session, email="encadrant@exemple.fr")
    db_session.flush()
    user_role_repository.grant(db_session, user_id=user.id, role_id=role.id, organisation_id=organisation_id)
    client.cookies.set(session_cookie_name(get_settings()), session_service.open_for(db_session, user))
    db_session.commit()

    response = client.get(f"{GROUPS}/{group.id}/attendance-export?season=2025")

    assert response.status_code == 403
    assert db_session.query(AdminActionLog).count() == 0


@pytest.mark.parametrize("query", ["", "?season=abc", "?season=99999"])
def test_a_missing_or_absurd_season_is_refused(client, group, query):
    assert client.get(f"{GROUPS}/{group.id}/attendance-export{query}").status_code == 422


def test_an_unknown_group_is_not_found_and_leaves_no_trace(client, db_session):
    assert client.get(f"{GROUPS}/999/attendance-export?season=2025").status_code == 404
    assert db_session.query(AdminActionLog).count() == 0


def test_another_site_cannot_trigger_the_journalled_export(client, group):
    response = client.get(
        f"{GROUPS}/{group.id}/attendance-export?season=2025", headers={"Sec-Fetch-Site": "cross-site"}
    )

    assert response.status_code == 403

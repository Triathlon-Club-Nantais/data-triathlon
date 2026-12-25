"""Coaches of a youth session (#1957)."""
from datetime import date, timedelta

import pytest

from app.api.v1.auth import session_cookie_name
from app.core.config import get_settings
from app.models.organisation import Organisation
from app.models.role_permission import RolePermission
from app.models.user import SYSTEM_USER_EMAIL
from app.repositories import (
    allowed_email_repository,
    role_repository,
    user_repository,
    user_role_repository,
)
from app.services.auth import accounts
from app.services.auth import session as session_service

BASE = "/api/v1/admin/training-sessions"
COACHES = "/api/v1/admin/training-coaches"
TODAY = date.today().isoformat()
TOMORROW = (date.today() + timedelta(days=1)).isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()


def _account(db_session, name: str, *codes: str):
    organisation = db_session.query(Organisation).filter_by(slug="tcn").one()
    user = user_repository.create(db_session, email=f"{name.lower()}@exemple.fr")
    user.display_name = name
    role = role_repository.create(db_session, slug=f"role-{name.lower()}", name=name)
    for code in codes:
        role.permissions.append(RolePermission(permission_code=code))
    db_session.flush()
    user_role_repository.grant(db_session, user_id=user.id, role_id=role.id, organisation_id=organisation.id)
    db_session.commit()
    return user


@pytest.fixture
def coach(db_session):
    return _account(db_session, "Camille", "jeunes:write")


def _names(body) -> list[str]:
    return [c["name"] for c in body["coaches"]]


def test_eligible_coaches_are_the_active_holders_of_jeunes_write(client, db_session, coach):
    _account(db_session, "Lecteur", "jeunes:read")
    gone = _account(db_session, "Parti", "jeunes:write")
    gone.is_active = False
    db_session.commit()

    names = [c["name"] for c in client.get(COACHES).json()]

    assert "Camille" in names
    assert not {"Lecteur", "Parti"} & set(names)
    # The superuser of the test session holds every permission.
    assert len(names) == 2


def test_a_session_takes_coaches_at_creation_and_on_update(client, coach):
    created = client.post(BASE, json={"date": TOMORROW, "coach_ids": [coach.id]}).json()
    assert created["coaches"] == [{"id": coach.id, "name": "Camille"}]
    assert client.get(BASE).json()[0]["coaches"] == created["coaches"]

    untouched = client.patch(f"{BASE}/{created['id']}", json={"location": "Piscine"}).json()
    assert _names(untouched) == ["Camille"]

    emptied = client.patch(f"{BASE}/{created['id']}", json={"coach_ids": []}).json()
    assert emptied["coaches"] == []


def test_an_account_without_jeunes_write_cannot_coach(client, db_session):
    reader = _account(db_session, "Lecteur", "jeunes:read")

    response = client.post(BASE, json={"date": TOMORROW, "coach_ids": [reader.id]})

    assert response.status_code == 422
    assert client.get(BASE).json() == []


def _revoke_role(client, db_session, user):
    role = role_repository.find_in_scope(db_session, slug="role-camille", organisation_id=None)
    client.delete(f"/api/v1/admin/users/{user.id}/roles/{role.id}").raise_for_status()


def _strip_role_permission(client, db_session, user):
    role = role_repository.find_in_scope(db_session, slug="role-camille", organisation_id=None)
    client.patch(f"/api/v1/admin/roles/{role.id}", json={"permissions": ["jeunes:read"]}).raise_for_status()


def _remove_allowed_email(client, db_session, user):
    entry, _ = allowed_email_repository.add(db_session, email=user.email, created_by_user_id=None)
    db_session.commit()
    client.delete(f"/api/v1/admin/allowed-emails/{entry.id}").raise_for_status()


@pytest.mark.parametrize("lose_power", [_revoke_role, _strip_role_permission, _remove_allowed_email])
def test_losing_jeunes_write_uncovers_today_and_upcoming_sessions_only(client, db_session, coach, lose_power):
    past, today, upcoming = [
        client.post(BASE, json={"date": day, "coach_ids": [coach.id]}).json()
        for day in (YESTERDAY, TODAY, TOMORROW)
    ]

    lose_power(client, db_session, coach)

    assert _names(client.get(f"{BASE}/{past['id']}").json()) == ["Camille"]
    assert _names(client.get(f"{BASE}/{today['id']}").json()) == []
    assert _names(client.get(f"{BASE}/{upcoming['id']}").json()) == []
    # An already recorded coach can be saved again with the past session.
    assert client.patch(f"{BASE}/{past['id']}", json={"coach_ids": [coach.id]}).status_code == 200
    # Once over, the uncovered session does not get its former coach back.
    over = client.patch(f"{BASE}/{upcoming['id']}", json={"date": YESTERDAY}).json()
    assert over["coaches"] == []


def test_a_past_session_moved_ahead_drops_a_coach_who_lost_the_power(client, db_session, coach):
    past = client.post(BASE, json={"date": YESTERDAY, "coach_ids": [coach.id]}).json()
    _revoke_role(client, db_session, coach)

    moved = client.patch(f"{BASE}/{past['id']}", json={"date": TOMORROW}).json()

    assert moved["coaches"] == []


def test_a_coach_without_a_name_is_never_shown_as_an_email(client, db_session, coach):
    coach.display_name = ""
    db_session.commit()

    created = client.post(BASE, json={"date": TOMORROW, "coach_ids": [coach.id]}).json()

    assert _names(created) == [f"Compte n° {coach.id}"]
    assert coach.email not in client.get(COACHES).text


def test_deleting_a_coach_account_removes_it_from_the_sessions(client, db_session, coach):
    created = client.post(BASE, json={"date": YESTERDAY, "coach_ids": [coach.id]}).json()

    # The deletion is journalled under the system account, which a `create_all` base lacks.
    user_repository.create(db_session, email=SYSTEM_USER_EMAIL)
    accounts.delete_account(db_session, coach, origin="request")
    db_session.commit()

    assert client.get(f"{BASE}/{created['id']}").json()["coaches"] == []


def test_deleting_a_coached_session_works(client, coach):
    created = client.post(BASE, json={"date": TOMORROW, "coach_ids": [coach.id]}).json()

    assert client.delete(f"{BASE}/{created['id']}").status_code == 204


def test_coaches_of_a_recurring_session_do_not_detach_it(client, coach):
    client.post(
        "/api/v1/admin/training-recurrences",
        json={"weekday": date.fromisoformat(TOMORROW).weekday(), "starts_on": TOMORROW, "ends_on": TOMORROW},
    )
    generated = client.get(BASE).json()[0]
    assert generated["coaches"] == []

    updated = client.patch(f"{BASE}/{generated['id']}", json={"coach_ids": [coach.id]}).json()

    assert updated["detached"] is False
    client.patch(f"/api/v1/admin/training-recurrences/{generated['recurrence_id']}", json={"location": "Stade"})
    after = client.get(f"{BASE}/{generated['id']}").json()
    assert (after["location"], _names(after)) == ("Stade", ["Camille"])


def test_listing_eligible_coaches_needs_jeunes_write(client, db_session):
    reader = _account(db_session, "Lecteur", "jeunes:read")
    client.cookies.set(session_cookie_name(get_settings()), session_service.open_for(db_session, reader))
    db_session.commit()

    assert client.get(COACHES).status_code == 403

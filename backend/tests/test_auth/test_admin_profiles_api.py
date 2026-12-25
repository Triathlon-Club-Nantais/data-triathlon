"""Les cinq ressources de `/api/v1/admin/profiles` (#867, epic #863).

Trois volets : lecture (US1/US2), écriture (US3), journal de bord (US4), plus
les gardes de chacun. Patron `test_admin_groups_api.py`.
"""
from datetime import date, datetime
from unittest.mock import ANY

import pytest

from app.core.permissions import P
from app.models.admin_action_log import AdminActionLog
from app.models.profile_log_entry import ProfileLogEntry
from app.models.profile_measurement import ProfileMeasurement
from app.models.training_group import TrainingGroupMember
from app.models.training_participant import TrainingParticipant
from app.repositories import training_session_repository
from app.services import profile_service
from app.services.fftri_category import fftri_category

BASE = "/api/v1/admin/profiles"
SESSIONS = "/api/v1/admin/training-sessions"
MEASUREMENT = {"measured_on": "2026-10-03", "event": "50 m nage", "duration_tenths": 423}


@pytest.fixture
def profile(client, ouvrir_session):
    """Un profil créé par l'API, cookie laissé sur une session pleine (lecture
    et écriture) pour que le test qui suit puisse enchaîner un `GET`."""
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    response = client.post(BASE, json={"first_name": "Alix", "last_name": "Martin"})
    assert response.status_code == 201
    return response.json()


# --- US1/US2, volet lecture --------------------------------------------------


def test_the_list_comes_out_sorted_by_last_name(client, ouvrir_session):
    ouvrir_session(P.YOUTH_WRITE)
    client.post(BASE, json={"first_name": "Alix", "last_name": "Roux"})
    client.post(BASE, json={"first_name": "Zoé", "last_name": "Dupont"})
    ouvrir_session(P.YOUTH_READ)

    body = client.get(BASE).json()

    assert [p["last_name"] for p in body] == ["Dupont", "Roux"]
    assert "log_entries" not in body[0]


def test_the_detail_carries_the_empty_journal_of_a_fresh_profile(client, profile):
    body = client.get(f"{BASE}/{profile['id']}").json()

    assert body["log_entries"] == []
    assert body["emergency_contact"] == ""
    assert body["notes"] == ""


def test_an_unknown_profile_returns_404(client, ouvrir_session):
    ouvrir_session(P.YOUTH_READ)

    assert client.get(f"{BASE}/9999").status_code == 404


READS = [BASE, f"{BASE}/1", f"{BASE}/measurement-events", f"{BASE}/1/export"]


@pytest.mark.parametrize("path", READS)
def test_a_read_refuses_the_anonymous(client, path):
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", READS)
def test_a_read_refuses_a_session_without_privilege(client, ouvrir_session, path):
    ouvrir_session()

    assert client.get(path).status_code == 403


def test_jeunes_write_alone_does_not_pass_reading(client, ouvrir_session):
    """Les deux pouvoirs sont réellement distincts : écrire n'est pas consulter."""
    ouvrir_session(P.YOUTH_WRITE)

    assert client.get(BASE).status_code == 403


# --- US3, volet écriture ------------------------------------------------------


def test_a_profile_is_created_with_minimal_fields(client, ouvrir_session):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)

    response = client.post(BASE, json={"first_name": "Alix", "last_name": "Martin"})

    assert response.status_code == 201
    body = response.json()
    assert body["first_name"] == "Alix"
    assert body["organisation_id"] is not None
    assert body["log_entries"] == []


def test_an_empty_first_name_is_refused(client, ouvrir_session):
    ouvrir_session(P.YOUTH_WRITE)

    response = client.post(BASE, json={"first_name": "", "last_name": "Martin"})

    assert response.status_code == 422


def test_updating_a_profile_changes_only_the_given_field(client, ouvrir_session, profile):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)

    response = client.patch(
        f"{BASE}/{profile['id']}", json={"emergency_contact": "Mère — 06 00 00 00 00"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["emergency_contact"] == "Mère — 06 00 00 00 00"
    assert body["first_name"] == "Alix"


def test_the_membership_end_is_set_then_cleared(client, ouvrir_session, profile):
    """#1158 : la fin d'adhésion fait courir la purge ; une saisie erronée doit pouvoir s'effacer."""
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    assert client.get(f"{BASE}/{profile['id']}").json()["membership_ended_on"] is None

    posee = client.patch(f"{BASE}/{profile['id']}", json={"membership_ended_on": "2026-06-30"})
    assert posee.json()["membership_ended_on"] == "2026-06-30"

    autre_champ = client.patch(f"{BASE}/{profile['id']}", json={"notes": "x"})
    assert autre_champ.json()["membership_ended_on"] == "2026-06-30"

    effacee = client.patch(f"{BASE}/{profile['id']}", json={"membership_ended_on": None})
    assert effacee.json()["membership_ended_on"] is None


def test_a_membership_end_already_due_for_purge_needs_the_delete_right(client, ouvrir_session, profile):
    """La purge effacerait le profil : antidater la fin vaut une suppression."""
    url = f"{BASE}/{profile['id']}"
    assert client.patch(url, json={"membership_ended_on": "2000-01-01"}).status_code == 403
    assert client.get(url).json()["membership_ended_on"] is None

    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE, P.YOUTH_DELETE)
    assert client.patch(url, json={"membership_ended_on": "2000-01-01"}).status_code == 200

    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    unchanged = client.patch(url, json={"membership_ended_on": "2000-01-01", "notes": "x"})
    assert unchanged.status_code == 200


def test_late_august_the_guard_already_counts_next_season(client, profile, monkeypatch):
    """La purge passe après le 1er septembre, quand le seuil a avancé d'un an."""
    monkeypatch.setattr("app.api.v1.admin_profiles.utcnow", lambda: datetime(2027, 8, 31, 12))
    url = f"{BASE}/{profile['id']}"

    assert client.patch(url, json={"membership_ended_on": "2026-08-31"}).status_code == 403
    assert client.patch(url, json={"membership_ended_on": "2026-09-01"}).status_code == 200


def test_updating_an_unknown_profile_returns_404(client, ouvrir_session):
    ouvrir_session(P.YOUTH_WRITE)

    response = client.patch(f"{BASE}/9999", json={"notes": "x"})

    assert response.status_code == 404


WRITES = [
    ("POST", BASE, {"first_name": "X", "last_name": "Y"}),
    ("PATCH", f"{BASE}/1", {"notes": "x"}),
    ("POST", f"{BASE}/1/log-entries", {"text": "x"}),
    ("POST", f"{BASE}/1/measurements", {"measured_on": "2026-10-03", "event": "x", "duration_tenths": 1}),
    ("DELETE", f"{BASE}/1/measurements/1", None),
    ("DELETE", f"{BASE}/1/log-entries/1", None),
    ("DELETE", f"{BASE}/1", None),
]


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_a_write_resource_refuses_the_anonymous(client, method, path, body):
    response = client.request(method, path, json=body)

    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_a_write_resource_refuses_a_session_without_privilege(
    client, ouvrir_session, method, path, body
):
    ouvrir_session()

    response = client.request(method, path, json=body)

    assert response.status_code == 403


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_jeunes_read_alone_does_not_pass_any_write(client, ouvrir_session, method, path, body):
    ouvrir_session(P.YOUTH_READ)

    response = client.request(method, path, json=body)

    assert response.status_code == 403


# --- US4, volet journal de bord -----------------------------------------------


def test_adding_a_log_entry_makes_it_appear_first(client, ouvrir_session, profile):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)

    response = client.post(
        f"{BASE}/{profile['id']}/log-entries",
        json={"text": "Première séance, bon niveau natation."},
    )

    assert response.status_code == 201
    entries = response.json()["log_entries"]
    assert entries[0]["text"] == "Première séance, bon niveau natation."


def test_several_log_entries_all_remain_visible(client, ouvrir_session, profile):
    """FR-006 — aucune entrée n'écrase la précédente."""
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    path = f"{BASE}/{profile['id']}/log-entries"

    client.post(path, json={"text": "Première entrée"})
    response = client.post(path, json={"text": "Seconde entrée"})

    texts = [entry["text"] for entry in response.json()["log_entries"]]
    assert texts == ["Seconde entrée", "Première entrée"]


KEY = "4f1c2a9e0b7d4e6f8a1b2c3d4e5f6a7b"


def test_a_retried_log_entry_is_recorded_once(client, ouvrir_session, profile):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    path = f"{BASE}/{profile['id']}/log-entries"

    client.post(path, json={"text": "Bonne séance", "idempotency_key": KEY})
    response = client.post(path, json={"text": "Bonne séance", "idempotency_key": KEY})

    assert response.status_code == 201
    assert [entry["text"] for entry in response.json()["log_entries"]] == ["Bonne séance"]


@pytest.mark.parametrize("second", [{}, {"idempotency_key": "0" * 32}])
def test_the_same_text_sent_again_on_purpose_is_a_new_entry(client, ouvrir_session, profile, second):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    path = f"{BASE}/{profile['id']}/log-entries"

    client.post(path, json={"text": "Bonne séance", "idempotency_key": KEY})
    response = client.post(path, json={"text": "Bonne séance", **second})

    assert len(response.json()["log_entries"]) == 2


def test_a_key_reused_for_another_text_is_refused(client, ouvrir_session, profile):
    """Answering 201 would lose the second text without a word."""
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    path = f"{BASE}/{profile['id']}/log-entries"

    client.post(path, json={"text": "Bonne séance", "idempotency_key": KEY})
    response = client.post(path, json={"text": "Autre chose", "idempotency_key": KEY})

    assert response.status_code == 409
    assert len(client.get(f"{BASE}/{profile['id']}").json()["log_entries"]) == 1


def test_an_empty_log_entry_text_is_refused(client, ouvrir_session, profile):
    ouvrir_session(P.YOUTH_WRITE)

    response = client.post(f"{BASE}/{profile['id']}/log-entries", json={"text": "  "})

    assert response.status_code == 422


def test_a_log_entry_on_an_unknown_profile_returns_404(client, ouvrir_session):
    ouvrir_session(P.YOUTH_WRITE)

    response = client.post(f"{BASE}/9999/log-entries", json={"text": "x"})

    assert response.status_code == 404


def test_the_log_entry_author_is_named(client, ouvrir_session, profile):
    actor = ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE, nom="Encadrant Un")

    response = client.post(
        f"{BASE}/{profile['id']}/log-entries", json={"text": "Note de séance"}
    )

    assert response.json()["log_entries"][0]["created_by_name"] == "Encadrant Un"
    assert actor.display_name == "Encadrant Un"


def test_timestamps_are_serialized_as_utc(client, ouvrir_session, profile):
    """Colonnes naïves en UTC : sans suffixe `Z`, le client les lirait comme
    une heure locale (même sérialiseur que `ParticipantRead`)."""
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    client.post(f"{BASE}/{profile['id']}/log-entries", json={"text": "Bonne séance"})

    detail = client.get(f"{BASE}/{profile['id']}").json()
    liste = client.get(BASE).json()

    assert detail["created_at"].endswith("Z")
    assert detail["log_entries"][0]["created_at"].endswith("Z")
    assert liste[0]["created_at"].endswith("Z")


# --- #1291 : catégorie FFTri et groupes ----------------------------------------


def test_the_list_carries_the_fftri_category_and_membership_end(client, ouvrir_session):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    client.post(BASE, json={"first_name": "Alix", "last_name": "Martin", "birth_date": "2013-05-02"})
    client.post(BASE, json={"first_name": "Zoé", "last_name": "Roux"})

    alix, zoe = client.get(BASE).json()

    assert alix["category"] == fftri_category(date(2013, 5, 2), date.today())
    assert zoe["category"] is None
    assert zoe["membership_ended_on"] is None


def test_the_detail_lists_the_groups_of_the_profile(client, ouvrir_session, profile):
    beta = client.post("/api/v1/admin/training-groups", json={"name": "Beta"}).json()
    alpha = client.post("/api/v1/admin/training-groups", json={"name": "Alpha"}).json()
    for group in (beta, alpha):
        client.post(f"/api/v1/admin/training-groups/{group['id']}/members", json={"profile_id": profile["id"]})

    body = client.get(f"{BASE}/{profile['id']}").json()

    assert body["groups"] == [{"id": alpha["id"], "name": "Alpha"}, {"id": beta["id"], "name": "Beta"}]


def test_detail_reports_the_season_attendance(client, profile, db_session, monkeypatch):
    monkeypatch.setattr(profile_service, "utcnow", lambda: datetime(2026, 10, 15, 12, 0))
    upcoming = date(2026, 10, 22)
    for day, present in ((date(2026, 9, 2), True), (date(2026, 9, 9), False), (upcoming, False)):
        session = training_session_repository.create(db_session, date=day)
        training_session_repository.add_participant(
            db_session, training_session_id=session.id, profile_id=profile["id"], present=present
        )
    db_session.commit()

    body = client.get(f"{BASE}/{profile['id']}").json()

    assert body["attendance"] == {"attended": 1, "pointed": 2, "absence_streak": 1}


# --- #1472 : sans `jeunes:read`, les écritures taisent les données personnelles ---


PERSONAL_FIELDS = ("emergency_contact", "notes", "log_entries", "attendance", "measurements")


@pytest.fixture
def profile_with_personal_data(client, ouvrir_session):
    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE)
    created = client.post(
        BASE,
        json={
            "first_name": "Zoé",
            "last_name": "Roux",
            "emergency_contact": "Mère 06 12 34 56 78",
            "notes": "Asthme",
        },
    ).json()
    client.post(f"{BASE}/{created['id']}/log-entries", json={"text": "Bonne séance"})
    return created


def _profile_writes(client, profile_id: int):
    return [
        client.post(
            BASE,
            json={
                "first_name": "Alix",
                "last_name": "Martin",
                "emergency_contact": "Père 06 98 76 54 32",
                "notes": "Allergie",
            },
        ),
        client.patch(f"{BASE}/{profile_id}", json={}),
        client.post(f"{BASE}/{profile_id}/log-entries", json={"text": "Autre séance"}),
        client.post(f"{BASE}/{profile_id}/measurements", json=MEASUREMENT),
    ]


def test_writes_hide_personal_data_from_a_session_without_jeunes_read(
    client, ouvrir_session, profile_with_personal_data
):
    """Un `PATCH` vide ne doit pas lire ce que la garde de lecture refuse :
    contact d'urgence, notes et journal de bord (#1405)."""
    ouvrir_session(P.YOUTH_WRITE)

    responses = _profile_writes(client, profile_with_personal_data["id"])

    assert [response.status_code for response in responses] == [201, 200, 201, 201]
    for response in responses:
        body = response.json()
        for field in PERSONAL_FIELDS:
            assert body[field] is None, field


@pytest.mark.parametrize(
    "session",
    [
        pytest.param({"codes": (P.YOUTH_READ, P.YOUTH_WRITE)}, id="jeunes-read-write"),
        pytest.param({"codes": (), "superutilisateur": True}, id="superuser"),
    ],
)
def test_writes_show_personal_data_with_jeunes_read(
    client, ouvrir_session, profile_with_personal_data, session
):
    ouvrir_session(*session["codes"], superutilisateur=session.get("superutilisateur", False))

    created, patched, logged, _ = _profile_writes(client, profile_with_personal_data["id"])

    assert created.json()["emergency_contact"] == "Père 06 98 76 54 32"
    assert created.json()["notes"] == "Allergie"
    assert patched.json()["emergency_contact"] == "Mère 06 12 34 56 78"
    assert patched.json()["notes"] == "Asthme"
    assert [entry["text"] for entry in logged.json()["log_entries"]] == ["Autre séance", "Bonne séance"]


# --- #1365 : tests chronométrés ---------------------------------------------


def _session_on(client, day: str, profile_id: int | None = None) -> int:
    created = client.post(SESSIONS, json={"date": day}).json()
    if profile_id is not None:
        client.post(f"{SESSIONS}/{created['id']}/participants", json={"profile_id": profile_id})
    return created["id"]


def test_a_measurement_appears_in_the_detail(client, profile):
    response = client.post(
        f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT | {"event": " 50 m nage "}
    )

    assert response.status_code == 201
    assert response.json()["measurements"] == [
        {
            "id": ANY,
            "measured_on": "2026-10-03",
            "event": "50 m nage",
            "duration_tenths": 423,
            "training_session_id": None,
            "created_at": ANY,
        }
    ]


@pytest.mark.parametrize(
    "override",
    [{"duration_tenths": 0}, {"duration_tenths": 864001}, {"event": ""}, {"event": "x" * 101}],
)
def test_a_measurement_with_an_invalid_value_is_refused(client, profile, override):
    response = client.post(f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT | override)

    assert response.status_code == 422


def test_a_measurement_tied_to_a_session_of_the_youth_that_day(client, profile):
    session_id = _session_on(client, "2026-10-03", profile["id"])

    response = client.post(
        f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT | {"training_session_id": session_id}
    )

    assert response.status_code == 201
    assert response.json()["measurements"][0]["training_session_id"] == session_id


@pytest.mark.parametrize("case", ["other-date", "not-enrolled"])
def test_a_measurement_tied_to_a_foreign_session_is_refused(client, profile, case):
    if case == "other-date":
        session_id = _session_on(client, "2026-10-04", profile["id"])
    else:
        session_id = _session_on(client, "2026-10-03")

    response = client.post(
        f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT | {"training_session_id": session_id}
    )

    assert response.status_code == 422
    assert client.get(f"{BASE}/{profile['id']}").json()["measurements"] == []


def test_deleting_a_measurement(client, profile):
    client.patch(f"{BASE}/{profile['id']}", json={"notes": "Reste"})  # la fiche ne se vide pas
    created = client.post(f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT).json()
    measurement_id = created["measurements"][0]["id"]

    response = client.delete(f"{BASE}/{profile['id']}/measurements/{measurement_id}")

    assert response.status_code == 204
    assert client.get(f"{BASE}/{profile['id']}").json()["measurements"] == []


def test_deleting_a_measurement_of_another_profile_returns_404(client, profile):
    other = client.post(BASE, json={"first_name": "Bo", "last_name": "Durand"}).json()
    created = client.post(f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT).json()
    measurement_id = created["measurements"][0]["id"]

    response = client.delete(f"{BASE}/{other['id']}/measurements/{measurement_id}")

    assert response.status_code == 404
    assert len(client.get(f"{BASE}/{profile['id']}").json()["measurements"]) == 1


def test_measurement_events_are_suggested(client, profile):
    other = client.post(BASE, json={"first_name": "Bo", "last_name": "Durand"}).json()
    client.post(f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT)
    client.post(f"{BASE}/{other['id']}/measurements", json=MEASUREMENT | {"event": "1000 m"})

    assert client.get(f"{BASE}/measurement-events").json() == ["1000 m", "50 m nage"]


# --- #1966, suppression d'une entrée et d'un profil ---------------------------


def _log_entry(client, profile_id, text):
    body = client.post(f"{BASE}/{profile_id}/log-entries", json={"text": text}).json()
    return next(e["id"] for e in body["log_entries"] if e["text"] == text)


def _youth_log(db_session):
    return db_session.query(AdminActionLog).filter_by(entity_type="youth_profile").all()


def test_deleting_a_log_entry_keeps_the_others_and_is_logged_without_content(client, db_session, profile):
    wrong = _log_entry(client, profile["id"], "Versée au mauvais jeune")
    _log_entry(client, profile["id"], "À garder")

    response = client.delete(f"{BASE}/{profile['id']}/log-entries/{wrong}")

    assert response.status_code == 204
    entries = client.get(f"{BASE}/{profile['id']}").json()["log_entries"]
    assert [e["text"] for e in entries] == ["À garder"]
    [line] = _youth_log(db_session)
    assert (line.action, line.entity_id, line.payload) == (
        "youth_profile.log_entry_delete",
        profile["id"],
        {"log_entry_id": wrong},
    )


def test_a_log_entry_of_another_profile_is_not_deleted(client, db_session, profile):
    other = client.post(BASE, json={"first_name": "Zoé", "last_name": "Roux"}).json()
    entry = _log_entry(client, other["id"], "La sienne")

    assert client.delete(f"{BASE}/{profile['id']}/log-entries/{entry}").status_code == 404
    assert client.delete(f"{BASE}/{profile['id']}/log-entries/9999").status_code == 404
    assert len(client.get(f"{BASE}/{other['id']}").json()["log_entries"]) == 1
    assert _youth_log(db_session) == []


def test_deleting_a_profile_erases_every_row_that_carries_it(
    client, db_session, ouvrir_session, profile
):
    other = client.post(BASE, json={"first_name": "Zoé", "last_name": "Roux"}).json()
    group = client.post("/api/v1/admin/training-groups", json={"name": "Groupe test"}).json()
    session = client.post(SESSIONS, json={"date": "2026-10-03"}).json()
    for youth in (profile, other):
        _log_entry(client, youth["id"], "Note")
        client.post(f"{BASE}/{youth['id']}/measurements", json=MEASUREMENT)
        client.post(f"/api/v1/admin/training-groups/{group['id']}/members", json={"profile_id": youth["id"]})
        client.post(f"{SESSIONS}/{session['id']}/participants", json={"profile_id": youth["id"]})

    ouvrir_session(P.YOUTH_READ, P.YOUTH_DELETE)
    response = client.delete(f"{BASE}/{profile['id']}")

    assert response.status_code == 204
    assert client.get(f"{BASE}/{profile['id']}").status_code == 404
    for model in (ProfileLogEntry, ProfileMeasurement, TrainingGroupMember, TrainingParticipant):
        assert [row.profile_id for row in db_session.query(model)] == [other["id"]], model.__name__
    assert client.get(f"{SESSIONS}/{session['id']}").status_code == 200
    [line] = _youth_log(db_session)
    assert (line.action, line.entity_id, line.payload) == ("youth_profile.delete", profile["id"], None)


def test_jeunes_write_alone_does_not_delete_a_profile(client, db_session, profile):
    assert client.delete(f"{BASE}/{profile['id']}").status_code == 403
    assert client.get(f"{BASE}/{profile['id']}").status_code == 200
    assert _youth_log(db_session) == []


def test_deleting_an_unknown_profile_returns_404(client, ouvrir_session):
    ouvrir_session(P.YOUTH_DELETE)

    assert client.delete(f"{BASE}/9999").status_code == 404


# --- #1964, export d'un profil ------------------------------------------------


def test_the_export_carries_every_season_and_nothing_about_anyone_else(client, db_session, profile):
    other = client.post(BASE, json={"first_name": "Zoé", "last_name": "Roux"}).json()
    client.patch(f"{BASE}/{profile['id']}", json={"emergency_contact": "Parent X", "notes": "Note du profil"})
    group = client.post("/api/v1/admin/training-groups", json={"name": "Groupe test"}).json()
    for youth in (profile, other):
        client.post(f"/api/v1/admin/training-groups/{group['id']}/members", json={"profile_id": youth["id"]})
    old = client.post(SESSIONS, json={"date": "2023-10-03", "location": "Piscine"}).json()
    recent = client.post(SESSIONS, json={"date": "2026-10-03"}).json()
    client.patch(f"{SESSIONS}/{old['id']}", json={"note": "Zoé Roux était absente"})
    for youth in (profile, other):
        client.post(f"{SESSIONS}/{old['id']}/participants", json={"profile_id": youth["id"], "present": True})
    client.post(f"{SESSIONS}/{recent['id']}/participants", json={"profile_id": profile["id"]})
    _log_entry(client, profile["id"], "Entrée du profil")
    _log_entry(client, other["id"], "Entrée d'un autre")
    client.post(f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT)

    response = client.get(f"{BASE}/{profile['id']}/export")

    assert response.status_code == 200
    assert response.headers["content-disposition"] == f'attachment; filename="profil-jeune-{profile["id"]}.json"'
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "first_name": "Alix",
        "last_name": "Martin",
        "birth_date": None,
        "category": None,
        "membership_ended_on": None,
        "created_at": ANY,
        "updated_at": ANY,
        "emergency_contact": "Parent X",
        "notes": "Note du profil",
        "groups": ["Groupe test"],
        "log_entries": [{"entry_date": ANY, "text": "Entrée du profil", "created_at": ANY}],
        "measurements": [
            {
                "measured_on": "2026-10-03",
                "event": "50 m nage",
                "duration_tenths": 423,
                "during_session": False,
                "created_at": ANY,
            }
        ],
        "attendances": [
            {"date": "2023-10-03", "start_time": None, "location": "Piscine", "session_type": None, "present": True},
            {"date": "2026-10-03", "start_time": None, "location": None, "session_type": None, "present": None},
        ],
    }
    [line] = _youth_log(db_session)
    assert (line.action, line.entity_id, line.payload) == ("youth_profile.export", profile["id"], None)


def test_an_export_that_is_refused_or_finds_nothing_is_not_logged(client, db_session, ouvrir_session, profile):
    assert client.get(f"{BASE}/9999/export").status_code == 404
    ouvrir_session(P.YOUTH_WRITE)
    assert client.get(f"{BASE}/{profile['id']}/export").status_code == 403
    assert _youth_log(db_session) == []


@pytest.mark.parametrize("form", ["{}", "+{}", "{}.0", "%20{}"])
@pytest.mark.parametrize("site, status", [("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)])
def test_the_export_is_guarded_like_a_write_since_it_logs(client, db_session, profile, site, status, form):
    path = f"{BASE}/{form.format(profile['id'])}/export"
    response = client.get(path, headers={"Sec-Fetch-Site": site})

    assert response.status_code == status
    assert len(_youth_log(db_session)) == (status == 200)


# --- #2136, trace des fins d'adhésion et des tests supprimés -------------------


def test_membership_end_changes_are_logged_without_the_date(client, db_session, profile):
    url = f"{BASE}/{profile['id']}"
    for ended in ("2026-06-30", "2026-06-30", "2026-07-31", None, None):
        assert client.patch(url, json={"membership_ended_on": ended}).status_code == 200

    lines = _youth_log(db_session)

    assert sorted((line.action, line.payload) for line in lines) == [
        ("youth_profile.membership_end", None),
        ("youth_profile.membership_end", None),
        ("youth_profile.membership_end_clear", None),
    ]
    assert {line.entity_id for line in lines} == {profile["id"]}


def test_deleting_a_measurement_is_logged_without_its_values(client, db_session, profile):
    client.patch(f"{BASE}/{profile['id']}", json={"notes": "Reste"})
    created = client.post(f"{BASE}/{profile['id']}/measurements", json=MEASUREMENT).json()
    measurement_id = created["measurements"][0]["id"]

    client.delete(f"{BASE}/{profile['id']}/measurements/{measurement_id}")

    [line] = _youth_log(db_session)
    assert (line.action, line.entity_id, line.payload) == (
        "youth_profile.measurement_delete",
        profile["id"],
        {"measurement_id": measurement_id},
    )


# --- #2137, vider un profil vaut une suppression -------------------------------


@pytest.mark.parametrize("content", ["texts", "log-entries", "measurements"])
def test_emptying_a_profile_needs_the_delete_right(client, db_session, ouvrir_session, profile, content):
    url = f"{BASE}/{profile['id']}"
    if content == "texts":
        client.patch(url, json={"emergency_contact": "Parent X", "notes": "Note"})
        gesture = lambda: client.patch(url, json={"emergency_contact": "", "notes": ""})  # noqa: E731
    elif content == "log-entries":
        entry = _log_entry(client, profile["id"], "Seule entrée")
        gesture = lambda: client.delete(f"{url}/log-entries/{entry}")  # noqa: E731
    else:
        test_id = client.post(f"{url}/measurements", json=MEASUREMENT).json()["measurements"][0]["id"]
        gesture = lambda: client.delete(f"{url}/measurements/{test_id}")  # noqa: E731
    before = client.get(url).json()

    refused = gesture()

    assert refused.status_code == 403
    assert "responsable" in refused.json()["detail"]
    assert client.get(url).json() == before
    assert _youth_log(db_session) == []

    ouvrir_session(P.YOUTH_READ, P.YOUTH_WRITE, P.YOUTH_DELETE)
    assert gesture().status_code in (200, 204)


def test_clearing_one_field_stays_a_correction(client, profile):
    url = f"{BASE}/{profile['id']}"
    client.patch(url, json={"emergency_contact": "Parent X", "notes": "Note"})

    assert client.patch(url, json={"emergency_contact": ""}).status_code == 200
    _log_entry(client, profile["id"], "Une entrée")
    assert client.patch(url, json={"notes": ""}).status_code == 200
    # Une fiche déjà vide se corrige sans le droit de suppression.
    other = client.post(BASE, json={"first_name": "Bo", "last_name": "Durand"}).json()
    empty = client.patch(f"{BASE}/{other['id']}", json={"emergency_contact": "", "notes": ""})
    assert empty.status_code == 200


# --- #2138, notes de séance à relire -------------------------------------------


def test_the_detail_lists_the_sessions_of_the_youth_that_carry_a_note(client, profile):
    noted, blank, foreign = (
        client.post(SESSIONS, json={"date": day}).json() for day in ("2026-10-03", "2026-10-10", "2026-10-17")
    )
    for session in (noted, blank):
        client.post(f"{SESSIONS}/{session['id']}/participants", json={"profile_id": profile["id"]})
    for session in (noted, foreign):
        client.patch(f"{SESSIONS}/{session['id']}", json={"note": "Texte libre"})

    body = client.get(f"{BASE}/{profile['id']}").json()

    assert body["sessions_with_note"] == [{"id": noted["id"], "date": "2026-10-03", "start_time": None}]

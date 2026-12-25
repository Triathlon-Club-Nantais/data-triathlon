"""Profils individuels génériques et leur journal de bord (#867, epic #863).

Réservé au côté jeunes pour cette itération par la seule garde d'accès
(`jeunes:read`/`jeunes:write`) posée sur `app/api/v1/admin_profiles.py` —
rien ici ne nomme « jeune » (research.md D1 de la feature).

Patron `app/services/auth/groups.py` : vues en dict, 404 explicite, journal
technique en anglais.
"""
import logging
from datetime import date

from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, DuplicateError, NotFoundError
from app.core.time import utcnow
from app.models.personal_profile import PersonalProfile
from app.models.user import User
from app.repositories import (
    profile_repository,
    role_repository,
    training_group_repository,
    training_session_repository,
)
from app.services import audit, training_session_service
from app.services.fftri_category import fftri_category, fftri_season_to_date

#: Sentinelle de `update_profile` : le champ n'a pas été fourni, distinct d'un `None` qui efface.
UNCHANGED = object()

logger = logging.getLogger(__name__)


class NoOrganisationError(DomainError):
    """Patron `services/auth/authorization.NoOrganisationError` — aucune définition
    partagée entre les deux modules : chaque domaine RBAC porte la sienne,
    comme `GroupSlugTakenError`/`GroupInUseError` ne sont pas partagées non
    plus. Une base sans organisation ne devrait jamais se produire en
    exploitation (`tcn` est semée par migration) ; c'est un 422, pas un 500
    nu, le jour où une base de test ou de reprise en manque."""

    status_code = 422
    message = "Aucune organisation n'existe."


class MeasurementSessionError(DomainError):
    status_code = 422
    message = "Cette séance n'est pas une séance de ce jeune à cette date."


class EmptyingError(DomainError):
    status_code = 403
    message = "Ce geste viderait tout le profil, ce qui revient à le supprimer : demandez à un responsable."


def _refuse_emptying(db: Session, profile: PersonalProfile, *, texts: tuple[str, str], removed: int = 0) -> None:
    """Vider vaut supprimer (#2137) : contact, notes, journal ou tests, il doit rester quelque chose."""
    if any(text.strip() for text in texts):
        return
    kept = len(profile_repository.list_log_entries(db, profile.id)) + len(
        profile_repository.list_measurements(db, profile.id)
    )
    if kept <= removed:
        raise EmptyingError()


def default_organisation_id(db: Session) -> int:
    organisation = role_repository.default_organisation(db)
    if organisation is None:
        raise NoOrganisationError()
    return organisation.id


def get_profile_or_404(db: Session, profile_id: int) -> PersonalProfile:
    profile = profile_repository.get(db, profile_id)
    if profile is None:
        raise NotFoundError("Ce profil n'existe pas.")
    return profile


def _log_entry_view(entry) -> dict:
    return {
        "id": entry.id,
        "entry_date": entry.entry_date,
        "text": entry.text,
        "created_by_name": entry.created_by.display_name if entry.created_by else None,
        "created_at": entry.created_at,
    }


def _measurement_view(measurement) -> dict:
    return {
        "id": measurement.id,
        "measured_on": measurement.measured_on,
        "event": measurement.event,
        "duration_tenths": measurement.duration_tenths,
        "training_session_id": measurement.training_session_id,
        "created_at": measurement.created_at,
    }


def profile_view(profile: PersonalProfile) -> dict:
    """La forme rendue par la liste, `contracts/admin-profiles.md`."""
    return {
        "id": profile.id,
        "organisation_id": profile.organisation_id,
        "first_name": profile.first_name,
        "last_name": profile.last_name,
        "birth_date": profile.birth_date,
        "category": fftri_category(profile.birth_date, date.today()),
        "membership_ended_on": profile.membership_ended_on,
        "created_at": profile.created_at,
    }


def attendance_summary(history: list[bool]) -> dict:
    """Assiduité d'un jeune : `history` va de la séance pointée la plus récente
    à la plus ancienne ; la série d'absences compte les absences en tête."""
    absence_streak = next((i for i, present in enumerate(history) if present), len(history))
    return {"attended": sum(history), "pointed": len(history), "absence_streak": absence_streak}


def profile_detail_view(
    db: Session, profile: PersonalProfile, *, with_personal_data: bool = False
) -> dict:
    """Le profil **et** son journal (FR-002 de spec.md).

    Contact d'urgence, notes et journal, données personnelles, ne sont rendus
    qu'à la demande de l'appelant, qui s'est assuré du pouvoir `jeunes:read`
    (#1405, #1472) ; sinon `None`.
    """
    groups = [
        {"id": group.id, "name": group.name}
        for group in training_group_repository.list_groups_of_profile(db, profile.id)
    ]
    if not with_personal_data:
        return profile_view(profile) | {
            "emergency_contact": None,
            "notes": None,
            "groups": groups,
            "log_entries": None,
            "attendance": None,
            "measurements": None,
            "sessions_with_note": None,
        }
    date_from, date_to = fftri_season_to_date(utcnow().date())
    history = training_session_repository.presence_history_of_profile(
        db, profile.id, date_from=date_from, date_to=date_to
    )
    return profile_view(profile) | {
        "attendance": attendance_summary(history),
        "emergency_contact": profile.emergency_contact,
        "notes": profile.notes,
        "groups": groups,
        # La note porte sur la séance entière : un encadrant la relit, rien ne s'efface d'office (#2138).
        "sessions_with_note": [
            {
                "id": row.training_session.id,
                "date": row.training_session.date,
                "start_time": row.training_session.start_time,
            }
            for row in training_session_repository.list_participations_of_profile(db, profile.id)
            if row.training_session.note.strip()
        ],
        "log_entries": [
            _log_entry_view(entry)
            for entry in profile_repository.list_log_entries(db, profile.id)
        ],
        "measurements": [
            _measurement_view(measurement)
            for measurement in profile_repository.list_measurements(db, profile.id)
        ],
    }


def export_profile(db: Session, actor: User, profile: PersonalProfile) -> dict:
    """Tout ce que le profil porte, toutes saisons, et rien d'un tiers (#1964). Tracé au journal."""
    audit.record(db, actor.id, action="youth_profile.export", entity_type="youth_profile", entity_id=profile.id)
    return profile_view(profile) | {
        "updated_at": profile.updated_at,
        "emergency_contact": profile.emergency_contact,
        "notes": profile.notes,
        "groups": [group.name for group in training_group_repository.list_groups_of_profile(db, profile.id)],
        "log_entries": [_log_entry_view(entry) for entry in profile_repository.list_log_entries(db, profile.id)],
        "measurements": [
            _measurement_view(measurement) | {"during_session": measurement.training_session_id is not None}
            for measurement in profile_repository.list_measurements(db, profile.id)
        ],
        "attendances": [
            {
                "date": row.training_session.date,
                "start_time": row.training_session.start_time,
                "location": row.training_session.location,
                "session_type": row.training_session.session_type,
                "present": row.present,
            }
            for row in training_session_repository.list_participations_of_profile(db, profile.id)
        ],
    }


def list_profiles(db: Session) -> list[PersonalProfile]:
    return profile_repository.list_all(db)


def create_profile(
    db: Session,
    actor: User,
    *,
    first_name: str,
    last_name: str,
    birth_date=None,
    emergency_contact: str = "",
    notes: str = "",
) -> PersonalProfile:
    profile = profile_repository.create(
        db,
        organisation_id=default_organisation_id(db),
        first_name=first_name,
        last_name=last_name,
        birth_date=birth_date,
        emergency_contact=emergency_contact,
        notes=notes,
        created_by_user_id=actor.id,
    )
    logger.info(
        "PersonalProfile created: actor=%s profile=%s", actor.id, profile.id
    )
    return profile


def update_profile(
    db: Session,
    actor: User,
    profile: PersonalProfile,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    birth_date=None,
    emergency_contact: str | None = None,
    notes: str | None = None,
    membership_ended_on: date | None | object = UNCHANGED,
    may_empty: bool = False,
) -> PersonalProfile:
    """Corrige les champs fournis. Patron `PATCH` partiel de `GroupUpdate` :
    un champ nullable (`birth_date`) omis à `None` ne peut pas être **effacé**
    par cette route — hors périmètre de #867, qui ne le demande pas. Seule
    exception, `membership_ended_on` (#1158) : `None` l'efface, `UNCHANGED` le garde."""
    fields = {
        field: value
        for field, value in {
            "first_name": first_name,
            "last_name": last_name,
            "birth_date": birth_date,
            "emergency_contact": emergency_contact,
            "notes": notes,
        }.items()
        if value is not None
    }
    if membership_ended_on is not UNCHANGED:
        fields["membership_ended_on"] = membership_ended_on
    before = (profile.emergency_contact, profile.notes)
    after = (fields.get("emergency_contact", before[0]), fields.get("notes", before[1]))
    if not may_empty and any(text.strip() for text in before):
        _refuse_emptying(db, profile, texts=after)
    previous_end = profile.membership_ended_on
    profile_repository.update(db, profile, **fields)
    if profile.membership_ended_on != previous_end:
        training_session_service.sync_membership_end(
            db, profile.id, previous=previous_end, current=profile.membership_ended_on
        )
        # Sans la date : le journal se garde 12 mois.
        gesture = "membership_end" if profile.membership_ended_on else "membership_end_clear"
        audit.record(
            db, actor.id, action=f"youth_profile.{gesture}", entity_type="youth_profile", entity_id=profile.id
        )
    logger.info("PersonalProfile updated: actor=%s profile=%s", actor.id, profile.id)
    return profile


def add_log_entry(
    db: Session,
    actor: User,
    profile: PersonalProfile,
    *,
    text: str,
    entry_date=None,
    idempotency_key: str | None = None,
) -> PersonalProfile:
    """Ajoute une entrée. Le journal conserve **tout** son historique
    (FR-006 de spec.md) — cette fonction ne remplace jamais rien."""
    entry = profile_repository.add_log_entry(
        db,
        profile_id=profile.id,
        text=text,
        entry_date=entry_date,
        created_by_user_id=actor.id,
        idempotency_key=idempotency_key,
    )
    if entry.text != text:
        raise DuplicateError("Cet envoi a déjà servi pour une autre entrée : rechargez la page.")
    logger.info(
        "Profile log entry added: actor=%s profile=%s", actor.id, profile.id
    )
    return profile


def delete_log_entry(
    db: Session, actor: User, profile: PersonalProfile, entry_id: int, *, may_empty: bool = False
) -> None:
    entry = profile_repository.get_log_entry(db, profile.id, entry_id)
    if entry is None:
        raise NotFoundError("Cette entrée n'existe pas.")
    if not may_empty:
        _refuse_emptying(db, profile, texts=(profile.emergency_contact, profile.notes), removed=1)
    profile_repository.delete_log_entry(db, entry)
    audit.record(
        db,
        actor.id,
        action="youth_profile.log_entry_delete",
        entity_type="youth_profile",
        entity_id=profile.id,
        payload={"log_entry_id": entry_id},
    )


def erase_profile(db: Session, profile: PersonalProfile) -> None:
    """Efface un profil et tout ce qui le porte. Seule implémentation, partagée par la
    suppression à la demande (#1966) et la purge de rétention (#1158)."""
    training_session_repository.delete_participations_of_profile(db, profile.id)
    training_group_repository.delete_memberships_of_profile(db, profile.id)
    profile_repository.delete(db, profile)


def delete_profile(db: Session, actor: User, profile: PersonalProfile) -> None:
    # Ni nom ni contenu dans la trace : elle survit à l'effacement.
    audit.record(db, actor.id, action="youth_profile.delete", entity_type="youth_profile", entity_id=profile.id)
    erase_profile(db, profile)


def add_measurement(
    db: Session,
    actor: User,
    profile: PersonalProfile,
    *,
    measured_on: date,
    event: str,
    duration_tenths: int,
    training_session_id: int | None = None,
) -> PersonalProfile:
    """Enregistre un test chronométré. Une séance liée doit se tenir le jour du
    test et compter le jeune parmi ses inscrits."""
    if training_session_id is not None:
        training_session = training_session_repository.get(db, training_session_id)
        if (
            training_session is None
            or training_session.date != measured_on
            or training_session_repository.find_participant(
                db, training_session_id=training_session_id, profile_id=profile.id
            )
            is None
        ):
            raise MeasurementSessionError()
    profile_repository.add_measurement(
        db,
        profile_id=profile.id,
        measured_on=measured_on,
        event=event,
        duration_tenths=duration_tenths,
        training_session_id=training_session_id,
        created_by_user_id=actor.id,
    )
    logger.info("Profile measurement added: actor=%s profile=%s", actor.id, profile.id)
    return profile


def delete_measurement(
    db: Session, actor: User, profile: PersonalProfile, measurement_id: int, *, may_empty: bool = False
) -> None:
    measurement = profile_repository.get_measurement(db, profile.id, measurement_id)
    if measurement is None:
        raise NotFoundError("Ce test n'existe pas.")
    if not may_empty:
        _refuse_emptying(db, profile, texts=(profile.emergency_contact, profile.notes), removed=1)
    profile_repository.delete_measurement(db, measurement)
    audit.record(
        db,
        actor.id,
        action="youth_profile.measurement_delete",
        entity_type="youth_profile",
        entity_id=profile.id,
        payload={"measurement_id": measurement_id},
    )


def list_measurement_events(db: Session) -> list[str]:
    return profile_repository.list_measurement_events(db, default_organisation_id(db))

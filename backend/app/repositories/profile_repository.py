"""Accès données pour PersonalProfile et ProfileLogEntry — seule couche qui
touche la Session (#867).

La transaction reste portée par le service appelant (`services/profile_service.py`),
comme partout ailleurs : on `flush()` pour peupler l'id, on ne `commit()` jamais
ici. Patron `app/repositories/group_repository.py`.
"""
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.personal_profile import PersonalProfile
from app.models.profile_log_entry import ProfileLogEntry
from app.models.profile_measurement import ProfileMeasurement


def get(db: Session, profile_id: int) -> PersonalProfile | None:
    return db.get(PersonalProfile, profile_id)


def list_all(db: Session) -> list[PersonalProfile]:
    """Les profils, triés par nom puis prénom (US1 de spec.md)."""
    return list(
        db.scalars(
            select(PersonalProfile).order_by(
                PersonalProfile.last_name, PersonalProfile.first_name
            )
        )
    )


def names_not_born_by(db: Session, day: date) -> list[tuple[str, str]]:
    """(nom, prénom) des profils nés après `day`, ou sans date de naissance."""
    return list(db.execute(
        select(PersonalProfile.last_name, PersonalProfile.first_name)
        .where(or_(PersonalProfile.birth_date > day, PersonalProfile.birth_date.is_(None)))
    ).tuples())


def create(
    db: Session,
    *,
    organisation_id: int,
    first_name: str,
    last_name: str,
    birth_date: date | None = None,
    emergency_contact: str = "",
    notes: str = "",
    created_by_user_id: int | None = None,
) -> PersonalProfile:
    profile = PersonalProfile(
        organisation_id=organisation_id,
        first_name=first_name,
        last_name=last_name,
        birth_date=birth_date,
        emergency_contact=emergency_contact,
        notes=notes,
        created_by_user_id=created_by_user_id,
    )
    db.add(profile)
    db.flush()
    return profile


def update(db: Session, profile: PersonalProfile, **fields) -> PersonalProfile:
    """Modifie uniquement les champs fournis — `None` n'efface rien ici.

    C'est au service de décider ce qui est « fourni » (patron `PATCH` partiel
    de `services/auth/groups.update_group`) ; ce repository applique tel quel
    ce qu'on lui passe.
    """
    for field, value in fields.items():
        setattr(profile, field, value)
    db.flush()
    return profile


def list_log_entries(db: Session, profile_id: int) -> list[ProfileLogEntry]:
    """Les entrées d'un profil, la plus récente en premier (US2 de spec.md)."""
    return list(
        db.scalars(
            select(ProfileLogEntry)
            .where(ProfileLogEntry.profile_id == profile_id)
            .order_by(ProfileLogEntry.entry_date.desc(), ProfileLogEntry.created_at.desc())
        )
    )


def add_log_entry(
    db: Session,
    *,
    profile_id: int,
    text: str,
    entry_date: date | None = None,
    created_by_user_id: int | None = None,
    idempotency_key: str | None = None,
) -> ProfileLogEntry:
    """Rend l'entrée déjà écrite sous cette clé, sans rien ajouter. L'index unique fait
    attendre au second envoi la fin du premier : une lecture préalable ne le verrait pas."""
    entry = ProfileLogEntry(
        profile_id=profile_id,
        text=text,
        entry_date=entry_date or date.today(),
        created_by_user_id=created_by_user_id,
        idempotency_key=idempotency_key,
    )
    try:
        with db.begin_nested():
            db.add(entry)
    except IntegrityError:
        written = db.scalar(
            select(ProfileLogEntry).where(
                ProfileLogEntry.profile_id == profile_id,
                ProfileLogEntry.idempotency_key == idempotency_key,
            )
        )
        # Sans clé, ou pour une autre contrainte : rien n'est trouvé.
        if written is None:
            raise
        return written
    return entry


def get_log_entry(db: Session, profile_id: int, entry_id: int) -> ProfileLogEntry | None:
    """None si l'id existe sous un autre profil."""
    return db.scalar(
        select(ProfileLogEntry).where(ProfileLogEntry.id == entry_id, ProfileLogEntry.profile_id == profile_id)
    )


def delete_log_entry(db: Session, entry: ProfileLogEntry) -> None:
    db.delete(entry)
    db.flush()


def list_measurements(db: Session, profile_id: int) -> list[ProfileMeasurement]:
    """Les tests d'un profil, groupés par épreuve puis du plus ancien au plus récent."""
    return list(
        db.scalars(
            select(ProfileMeasurement)
            .where(ProfileMeasurement.profile_id == profile_id)
            .order_by(
                ProfileMeasurement.event,
                ProfileMeasurement.measured_on,
                ProfileMeasurement.created_at,
            )
        )
    )


def add_measurement(
    db: Session,
    *,
    profile_id: int,
    measured_on: date,
    event: str,
    duration_tenths: int,
    training_session_id: int | None = None,
    created_by_user_id: int | None = None,
) -> ProfileMeasurement:
    measurement = ProfileMeasurement(
        profile_id=profile_id,
        measured_on=measured_on,
        event=event,
        duration_tenths=duration_tenths,
        training_session_id=training_session_id,
        created_by_user_id=created_by_user_id,
    )
    db.add(measurement)
    db.flush()
    return measurement


def get_measurement(
    db: Session, profile_id: int, measurement_id: int
) -> ProfileMeasurement | None:
    """None si l'id existe sous un autre profil."""
    return db.scalar(
        select(ProfileMeasurement).where(
            ProfileMeasurement.id == measurement_id,
            ProfileMeasurement.profile_id == profile_id,
        )
    )


def delete_measurement(db: Session, measurement: ProfileMeasurement) -> None:
    db.delete(measurement)
    db.flush()


def list_measurement_events(db: Session, organisation_id: int) -> list[str]:
    """Les épreuves déjà saisies dans l'organisation, distinctes et triées."""
    return list(
        db.scalars(
            select(ProfileMeasurement.event)
            .join(PersonalProfile, PersonalProfile.id == ProfileMeasurement.profile_id)
            .where(PersonalProfile.organisation_id == organisation_id)
            .distinct()
            .order_by(ProfileMeasurement.event)
        )
    )


def list_membership_ended_before(db: Session, cutoff: date) -> list[PersonalProfile]:
    """Profils dont l'adhésion a pris fin avant `cutoff` (#1158)."""
    return list(db.scalars(select(PersonalProfile).where(PersonalProfile.membership_ended_on < cutoff)))


def delete(db: Session, profile: PersonalProfile) -> None:
    """Supprime le profil ; son journal et ses tests partent par la cascade ORM. Les présences
    aux séances et les appartenances de groupe, sans cascade, sont à retirer avant
    (`training_session_repository`, `training_group_repository`)."""
    db.delete(profile)
    db.flush()

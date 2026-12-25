"""Le calendrier des entraînements jeunes : consultation et gestion (#868,
epic #863).

Le modèle a d'abord été posé indépendamment du profil jeune (#867, en
parallèle) — `research.md` §Dépendance sur le profil jeune de la feature.
Depuis le merge de #867 dans `epic/863-jeunes`, `profile_id` référence
`personal_profiles.id` (contrainte de clé étrangère **et** vérification
Python ci-dessous — cf. `_ensure_profile_exists`).
"""
import logging
from datetime import date as date_

from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFoundError
from app.core.permissions import P
from app.models.training_group import TrainingGroup
from app.models.training_session import TrainingSession
from app.models.user import User
from app.repositories import (
    profile_repository,
    training_group_repository,
    training_session_repository,
    user_role_repository,
)
from app.services.fftri_category import fftri_category

logger = logging.getLogger(__name__)


def get_training_session_or_404(db: Session, training_session_id: int) -> TrainingSession:
    training_session = training_session_repository.get(db, training_session_id)
    if training_session is None:
        raise NotFoundError("Cet entraînement n'existe pas.")
    return training_session


def _ensure_profile_exists(db: Session, profile_id: int) -> None:
    """Vérifie l'existence du profil **en Python**, avant l'écriture.

    `core/database.py` n'active `PRAGMA foreign_keys=ON` sur aucun moteur : la
    contrainte SQL sur `profile_id` serait muette en SQLite de dev et
    lèverait une `IntegrityError` non attrapée en PostgreSQL — un chemin
    d'écriture qui diverge entre les deux moteurs, le défaut que
    `services/auth/authorization.existing_organisation` évite déjà pour la même
    raison.
    """
    if profile_repository.get(db, profile_id) is None:
        raise NotFoundError("Ce profil n'existe pas.")


class IneligibleCoachError(DomainError):
    status_code = 422
    message = "Un encadrant doit être un compte actif qui peut encadrer les jeunes."


def _coach_view(user: User) -> dict:
    # Jamais l'adresse à la place d'un nom vide : elle n'a pas à circuler ici.
    return {"id": user.id, "name": user.display_name or f"Compte n° {user.id}"}


def _eligible_coaches(db: Session) -> list[User]:
    return user_role_repository.list_active_holders(db, P.YOUTH_WRITE.code)


def list_eligible_coaches(db: Session) -> list[dict]:
    return [_coach_view(user) for user in _eligible_coaches(db)]


def _coaches_or_422(db: Session, coach_ids: list[int], *, current: list[User]) -> list[User]:
    """Un compte déjà noté sur la séance peut le rester ; un ajout exige `jeunes:write`."""
    allowed = {user.id: user for user in [*current, *_eligible_coaches(db)]}
    if not set(coach_ids) <= allowed.keys():
        raise IneligibleCoachError()
    return [allowed[coach_id] for coach_id in set(coach_ids)]


def training_session_view(
    training_session: TrainingSession, participant_count: int, eligible_ids: set[int]
) -> dict:
    """La forme rendue par la liste, `contracts/api.md`.

    Une séance passée garde ses encadrants ; à venir, un compte qui n'a plus
    `jeunes:write` n'y compte plus (#1957).
    """
    upcoming = training_session.date >= date_.today()
    return {
        "id": training_session.id,
        "date": training_session.date,
        "start_time": training_session.start_time,
        "location": training_session.location,
        "session_type": training_session.session_type,
        "note": training_session.note,
        "participant_count": participant_count,
        "group_ids": [group.id for group in training_session.groups],
        "recurrence_id": training_session.recurrence_id,
        "detached": training_session.detached,
        "coaches": [
            _coach_view(user)
            for user in training_session.coaches
            if not upcoming or user.id in eligible_ids
        ],
    }


def training_session_detail_view(
    db: Session, training_session: TrainingSession, *, with_emergency_contact: bool = False
) -> dict:
    """La forme rendue par le détail : l'entraînement **et** ses inscrits.

    Le contact d'urgence (#1405), donnée personnelle, n'est rendu qu'à la
    demande de l'appelant, qui s'est assuré du pouvoir `jeunes:read` ; sinon `None`.
    """
    participants = training_session_repository.list_participants(db, training_session.id)
    eligible_ids = {user.id for user in _eligible_coaches(db)}
    return training_session_view(training_session, len(participants), eligible_ids) | {
        "participants": [
            {
                "profile_id": participant.profile_id,
                "present": participant.present,
                "added_manually": participant.added_manually,
                "category": fftri_category(participant.profile.birth_date, date_.today()),
                "created_at": participant.created_at,
                "emergency_contact": participant.profile.emergency_contact if with_emergency_contact else None,
            }
            for participant in participants
        ]
    }


def list_training_session_views(
    db: Session, *, profile_id: int | None = None, on: date_ | None = None
) -> list[dict]:
    """Toute la liste du calendrier en trois requêtes, quel que soit le nombre
    de séances : les séances et leurs groupes, puis leurs comptes d'inscrits agrégés."""
    training_sessions = training_session_repository.list_all(db, profile_id=profile_id, on=on)
    counts = training_session_repository.count_participants_by_training_session(
        db, [training_session.id for training_session in training_sessions]
    )
    eligible_ids = {user.id for user in _eligible_coaches(db)}
    return [
        training_session_view(training_session, counts.get(training_session.id, 0), eligible_ids)
        for training_session in training_sessions
    ]


def groups_or_404(db: Session, group_ids: list[int]) -> list[TrainingGroup]:
    groups = training_group_repository.list_by_ids(db, group_ids)
    if len(groups) != len(set(group_ids)):
        raise NotFoundError("Ce groupe n'existe pas.")
    return groups


def is_syncable(db: Session, training_session: TrainingSession) -> bool:
    """À venir et sans appel commencé (data-model, états dérivés)."""
    return training_session.date >= date_.today() and not training_session_repository.roll_call_started(
        db, training_session.id
    )


def sync_group_enrolment(
    db: Session, training_session: TrainingSession, *, profile_id: int | None = None
) -> None:
    """La règle unique de l'inscription d'office (#1291, research R3).

    Sur une séance à venir dont l'appel n'a pas commencé : inscrit les membres
    actifs des groupes visés qui manquent, désinscrit les inscrits d'office
    qui n'en font plus partie. Une inscription manuelle n'est jamais retirée.

    Elle n'est appelée que sur ce qui a changé (groupes ou date d'une séance,
    un `profile_id` pour un changement de composition) : un jeune retiré à la
    main d'une séance n'y revient pas à la modification suivante (US2.3).
    """
    if not is_syncable(db, training_session):
        return
    wanted = training_group_repository.active_member_ids(
        db, [group.id for group in training_session.groups], on=training_session.date
    )
    enrolled = training_session_repository.list_participants(db, training_session.id)
    if profile_id is not None:
        wanted &= {profile_id}
        enrolled = [participant for participant in enrolled if participant.profile_id == profile_id]
    for profile_id in wanted - {participant.profile_id for participant in enrolled}:
        training_session_repository.add_participant(
            db, training_session_id=training_session.id, profile_id=profile_id, added_manually=False
        )
    for participant in enrolled:
        if not participant.added_manually and participant.profile_id not in wanted:
            training_session_repository.remove_participant(
                db, training_session_id=training_session.id, profile_id=participant.profile_id
            )


def sync_member_of_group(db: Session, group: TrainingGroup, profile_id: int) -> None:
    """Après un ajout ou un retrait de membre : ce seul jeune, sur les séances à venir du groupe."""
    for training_session in training_session_repository.list_upcoming_targeting_group(
        db, group.id, today=date_.today()
    ):
        sync_group_enrolment(db, training_session, profile_id=profile_id)


def sync_membership_end(
    db: Session, profile_id: int, *, previous: date_ | None, current: date_ | None
) -> None:
    """Après un changement de fin d'adhésion (#1967) : seulement les séances à venir dont il
    change la réponse, pour ne pas réinscrire un jeune retiré à la main des autres."""
    for group in training_group_repository.list_groups_of_profile(db, profile_id):
        for training_session in training_session_repository.list_upcoming_targeting_group(
            db, group.id, today=date_.today()
        ):
            day = training_session.date
            if (previous is None or day <= previous) != (current is None or day <= current):
                sync_group_enrolment(db, training_session, profile_id=profile_id)


def create_training_session(
    db: Session,
    actor: User,
    *,
    date,
    start_time=None,
    location: str | None = None,
    session_type: str | None = None,
    group_ids: list[int] | None = None,
    coach_ids: list[int] | None = None,
) -> TrainingSession:
    """Crée un entraînement, note vide (`""`) : la note de séance (#869)
    s'ajoute après coup. Les membres des groupes visés y sont inscrits d'office."""
    groups = groups_or_404(db, group_ids or [])
    coaches = _coaches_or_422(db, coach_ids or [], current=[])
    training_session = training_session_repository.create(
        db, date=date, start_time=start_time, location=location, session_type=session_type
    )
    training_session_repository.set_groups(db, training_session, groups)
    training_session_repository.set_coaches(db, training_session, coaches)
    sync_group_enrolment(db, training_session)
    logger.info(
        "Training session created: actor=%s training_session=%s date=%s", actor.id, training_session.id, date
    )
    return training_session


def update_training_session(
    db: Session,
    actor: User,
    training_session: TrainingSession,
    *,
    date=None,
    start_time=...,
    location=...,
    session_type=...,
    note=...,
    group_ids: list[int] | None = None,
    coach_ids: list[int] | None = None,
) -> TrainingSession:
    """Corrige un entraînement. Seuls les champs fournis sont écrits ;
    `group_ids` absent laisse les groupes visés inchangés. Une séance issue
    d'une récurrence réellement modifiée seule (hors note et encadrants) en devient détachée (FR-009)."""
    groups = groups_or_404(db, group_ids) if group_ids is not None else None
    groups_changed = groups is not None and set(groups) != set(training_session.groups)
    coaches = (
        _coaches_or_422(db, coach_ids, current=training_session.coaches) if coach_ids is not None else None
    )
    date_changed = date is not None and date != training_session.date
    fields_changed = any(
        value is not ... and value != getattr(training_session, name)
        for name, value in (("start_time", start_time), ("location", location), ("session_type", session_type))
    )
    if training_session.recurrence_id is not None and (groups_changed or date_changed or fields_changed):
        training_session_repository.mark_detached(db, training_session)
    if groups_changed:
        training_session_repository.set_groups(db, training_session, groups)
    if coaches is not None:
        training_session_repository.set_coaches(db, training_session, coaches)
    training_session_repository.update(
        db,
        training_session,
        date=date,
        start_time=start_time,
        location=location,
        session_type=session_type,
        note=note,
    )
    if groups_changed or date_changed:
        sync_group_enrolment(db, training_session)
    logger.info("Training session updated: actor=%s training_session=%s", actor.id, training_session.id)
    return training_session


def delete_training_session(db: Session, actor: User, training_session: TrainingSession) -> None:
    """Supprime une séance, inscriptions et présences comprises (#1290)."""
    training_session_id = training_session.id
    training_session_repository.delete_training_session(db, training_session)
    logger.info("Training session deleted: actor=%s training_session=%s", actor.id, training_session_id)


def add_participant(
    db: Session,
    actor: User,
    training_session: TrainingSession,
    *,
    profile_id: int,
    present: bool | None = None,
) -> None:
    """Inscrit un jeune. **Idempotent** — réinscrire est un succès.

    404 si le jeune n'existe pas (`_ensure_profile_exists`) — jamais laissé à la
    seule contrainte SQL. `present` (#869) pointe le jeune au même geste que
    son inscription — cf. `training_session_repository.add_participant`.
    """
    _ensure_profile_exists(db, profile_id)
    _, created = training_session_repository.add_participant(
        db, training_session_id=training_session.id, profile_id=profile_id, present=present
    )
    logger.info(
        "Participant added: actor=%s training_session=%s profile=%s new=%s present=%s",
        actor.id,
        training_session.id,
        profile_id,
        created,
        present,
    )


def set_presence(
    db: Session, actor: User, training_session: TrainingSession, *, profile_id: int, present: bool
) -> None:
    """Pointe un jeune déjà inscrit présent ou absent (#869, appel de début).

    404 si le jeune n'est pas inscrit à cette séance — cohérent avec le 404
    d'`add_participant` sur un profil inexistant : cette route ne crée jamais
    d'inscription.
    """
    result = training_session_repository.set_presence(
        db, training_session_id=training_session.id, profile_id=profile_id, present=present
    )
    if result is None:
        raise NotFoundError("Ce profil n'est pas inscrit à cette séance.")
    logger.info(
        "Presence set: actor=%s training_session=%s profile=%s present=%s",
        actor.id,
        training_session.id,
        profile_id,
        present,
    )


def remove_participant(
    db: Session, actor: User, training_session: TrainingSession, *, profile_id: int
) -> None:
    """Désinscrit un jeune. Idempotent — sans effet s'il n'était pas inscrit."""
    training_session_repository.remove_participant(
        db, training_session_id=training_session.id, profile_id=profile_id
    )
    logger.info(
        "Participant removed: actor=%s training_session=%s profile=%s",
        actor.id,
        training_session.id,
        profile_id,
    )

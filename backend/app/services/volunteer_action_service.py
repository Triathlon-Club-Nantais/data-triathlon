"""Logique métier du formulaire public de déclaration de bénévolat (#778) et
de son workflow de validation admin (#779)."""
from sqlalchemy.orm import Session

from app.core import season as season_module
from app.core.exceptions import DomainError, NotFoundError
from app.models.volunteer_action import VolunteerAction
from app.repositories import (
    admin_action_log_repository,
    athlete_repository,
    volunteer_action_repository,
)
from app.services.not_found import athlete_or_404


class NoPersonError(DomainError):
    status_code = 409
    message = (
        "Cette fiche ne désigne personne (nom masqué, dossard non attribué ou fiche sans nom) : "
        "refusez cette déclaration."
    )


def create_pending(
    db: Session, *, declared_by_user_id: int | None, athlete_id: int, title: str, description: str
) -> VolunteerAction:
    """Un adhérent connecté crédite l'athlète de son choix pour la saison en
    cours, toujours à l'état « en attente » (FR-001 à FR-004, FR-009)."""
    # Route publique : une fiche masquée répond comme une absente (#1615).
    athlete_or_404(db, athlete_id, hide_pending_only=True)
    if athlete_repository.stands_for_no_person(db, athlete_id):
        raise NotFoundError("Athlète introuvable.")

    return volunteer_action_repository.create_pending(
        db,
        athlete_id=athlete_id,
        season=season_module.current_season(),
        declared_by_user_id=declared_by_user_id,
        title=title,
        description=description,
    )


def list_pending(db: Session) -> list[VolunteerAction]:
    """File d'attente admin (#779 FR-001)."""
    return volunteer_action_repository.list_pending(db)


def list_validated_for_athlete(db: Session, *, athlete_id: int) -> list[VolunteerAction]:
    """Fiche athlète (#781 FR-001/FR-002/FR-004)."""
    return volunteer_action_repository.list_validated_for_athlete(db, athlete_id=athlete_id)


def list_declared_by(db: Session, *, user_id: int) -> list[VolunteerAction]:
    return volunteer_action_repository.list_declared_by(db, user_id=user_id)


def _get_action_or_404(db: Session, action_id: int) -> VolunteerAction:
    action = volunteer_action_repository.get(db, action_id)
    if action is None:
        raise NotFoundError("Déclaration introuvable.")
    return action


def accept(db: Session, *, admin_user_id: int, action_id: int) -> VolunteerAction:
    """Fait passer une déclaration « en attente » à « validée » (FR-003).

    No-op pour tout autre statut de départ — déjà « validée » (FR-004) ou
    « refusée » (#779, research.md D6/`/speckit-analyze` finding U1) —,
    jamais d'erreur ni de transition."""
    action = _get_action_or_404(db, action_id)
    if action.status != "en_attente":
        return action
    if athlete_repository.stands_for_no_person(db, action.athlete_id):
        raise NoPersonError()

    updated = volunteer_action_repository.set_status(db, action_id, "validee")
    admin_action_log_repository.create(
        db,
        user_id=admin_user_id,
        action="athlete.volunteer_action.accept",
        entity_type="athlete",
        entity_id=action.athlete_id,
        payload={"season": action.season, "action_id": action_id},
    )
    return updated


def reject(db: Session, *, admin_user_id: int, action_id: int) -> VolunteerAction:
    """Fait passer une déclaration « en attente » ou « validée » à
    « refusée » (FR-005, research.md D6) ; idempotent si déjà « refusée »
    (FR-006)."""
    action = _get_action_or_404(db, action_id)
    if action.status == "refusee":
        return action

    updated = volunteer_action_repository.set_status(db, action_id, "refusee")
    admin_action_log_repository.create(
        db,
        user_id=admin_user_id,
        action="athlete.volunteer_action.reject",
        entity_type="athlete",
        entity_id=action.athlete_id,
        payload={"season": action.season, "action_id": action_id},
    )
    return updated


def delete(db: Session, *, admin_user_id: int, action_id: int) -> None:
    """Supprime une déclaration, quel que soit son statut (#818 FR-001)."""
    action = _get_action_or_404(db, action_id)
    payload = {"season": action.season, "action_id": action_id, "status": action.status}
    athlete_id = action.athlete_id

    volunteer_action_repository.delete(db, action)
    admin_action_log_repository.create(
        db,
        user_id=admin_user_id,
        action="athlete.volunteer_action.delete",
        entity_type="athlete",
        entity_id=athlete_id,
        payload=payload,
    )

"""Router d'administration des profils individuels (#867, epic #863).

Des ressources gardées individuellement par `jeunes:read`,
`jeunes:write` ou `jeunes:delete` (FR-007 de spec.md) — jamais par préfixe, patron
`admin_groups.py`. Le schéma est générique (research.md D1), la restriction
« jeunes uniquement » pour cette itération vit **entièrement** ici, dans la
garde, et nulle part dans `profile_service`/`profile_repository`.

Le club vise le seul de l'installation (`role_repository.default_organisation`),
comme l'attribution d'un rôle et la création d'un groupe : `ProfileCreate` ne
porte pas de champ `organisation_id`, une seule organisation existant à ce
jour (research.md, assumptions de spec.md).
"""
from datetime import timedelta

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.exceptions import DomainError
from app.core.permissions import P
from app.core.time import utcnow
from app.models.personal_profile import PersonalProfile
from app.models.user import User
from app.schemas.ids import DbId
from app.schemas.profile import (
    ProfileCreate,
    ProfileDetailRead,
    ProfileExport,
    ProfileLogEntryCreate,
    ProfileMeasurementCreate,
    ProfileRead,
    ProfileUpdate,
)
from app.services import profile_service
from app.services.auth import authorization
from app.services.retention_service import youth_profile_cutoff

router = APIRouter(tags=["admin"])


def _may_delete(db: Session, actor: User) -> bool:
    return authorization.has_permission(db, actor, P.YOUTH_DELETE)


class PurgeDueError(DomainError):
    status_code = 403
    message = (
        "Avec cette fin d'adhésion, le profil serait supprimé à la prochaine purge : "
        "demandez à un responsable de la saisir."
    )


def _detail_for(db: Session, actor: User, profile: PersonalProfile) -> dict:
    """Le détail rendu par une écriture : `jeunes:write` seul n'ouvre ni le
    contact d'urgence, ni les notes, ni le journal, que seul `jeunes:read`
    laisse lire (#1405, #1472)."""
    return profile_service.profile_detail_view(
        db,
        profile,
        with_personal_data=authorization.has_permission(db, actor, P.YOUTH_READ),
    )


@router.get("/admin/profiles", response_model=list[ProfileRead])
def list_profiles(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.YOUTH_READ)),
):
    return [profile_service.profile_view(p) for p in profile_service.list_profiles(db)]


@router.get("/admin/profiles/measurement-events", response_model=list[str])
def list_measurement_events(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.YOUTH_READ)),
):
    """Les épreuves déjà saisies, pour la suggestion à la saisie ; déclarée avant
    `/{profile_id}` pour ne pas être prise pour un identifiant."""
    return profile_service.list_measurement_events(db)


@router.get("/admin/profiles/{profile_id}", response_model=ProfileDetailRead)
def get_profile(
    profile_id: DbId,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.YOUTH_READ)),
):
    profile = profile_service.get_profile_or_404(db, profile_id)
    return profile_service.profile_detail_view(db, profile, with_personal_data=True)


@router.get("/admin/profiles/{profile_id}/export", response_model=ProfileExport)
def export_profile(
    profile_id: DbId,
    response: Response,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_READ)),
):
    """La copie d'un profil en pièce jointe (#1964), pour répondre à une demande d'accès. Ni le
    nom de fichier ni le journal ne portent le nom du jeune."""
    profile = profile_service.get_profile_or_404(db, profile_id)
    export = ProfileExport.model_validate(profile_service.export_profile(db, actor, profile))
    db.commit()
    response.headers["Content-Disposition"] = f'attachment; filename="profil-jeune-{profile_id}.json"'
    response.headers["Cache-Control"] = "no-store"
    return export


@router.post("/admin/profiles", response_model=ProfileDetailRead, status_code=201)
def create_profile(
    body: ProfileCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_WRITE)),
):
    profile = profile_service.create_profile(
        db,
        actor,
        first_name=body.first_name,
        last_name=body.last_name,
        birth_date=body.birth_date,
        emergency_contact=body.emergency_contact,
        notes=body.notes,
    )
    view = _detail_for(db, actor, profile)
    db.commit()
    return view


@router.patch("/admin/profiles/{profile_id}", response_model=ProfileDetailRead)
def update_profile(
    profile_id: DbId,
    body: ProfileUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_WRITE)),
):
    profile = profile_service.get_profile_or_404(db, profile_id)
    ended = body.membership_ended_on
    # Une fin déjà échue fait effacer le profil par la purge : c'est une suppression.
    if (
        ended is not None
        and ended != profile.membership_ended_on
        # Marge : le seuil avance d'un an le 1er septembre, la purge passe après la saisie.
        and ended < youth_profile_cutoff((utcnow() + timedelta(days=30)).date())
        and not _may_delete(db, actor)
    ):
        raise PurgeDueError()
    profile_service.update_profile(
        db,
        actor,
        profile,
        first_name=body.first_name,
        last_name=body.last_name,
        birth_date=body.birth_date,
        emergency_contact=body.emergency_contact,
        notes=body.notes,
        membership_ended_on=(
            body.membership_ended_on
            if "membership_ended_on" in body.model_fields_set
            else profile_service.UNCHANGED
        ),
        may_empty=_may_delete(db, actor),
    )
    view = _detail_for(db, actor, profile)
    db.commit()
    return view


@router.delete("/admin/profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: DbId,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_DELETE)),
):
    profile = profile_service.get_profile_or_404(db, profile_id)
    profile_service.delete_profile(db, actor, profile)
    db.commit()
    return Response(status_code=204)


@router.delete("/admin/profiles/{profile_id}/log-entries/{entry_id}", status_code=204)
def delete_log_entry(
    profile_id: DbId,
    entry_id: DbId,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_WRITE)),
):
    profile = profile_service.get_profile_or_404(db, profile_id)
    profile_service.delete_log_entry(db, actor, profile, entry_id, may_empty=_may_delete(db, actor))
    db.commit()
    return Response(status_code=204)


@router.post(
    "/admin/profiles/{profile_id}/log-entries",
    response_model=ProfileDetailRead,
    status_code=201,
)
def add_log_entry(
    profile_id: DbId,
    body: ProfileLogEntryCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_WRITE)),
):
    """Rend le détail (complet avec `jeunes:read`), pas seulement l'entrée créée (patron
    `add_member` de `admin_groups.py`) : le front n'a besoin que d'un seul
    appel après l'ajout."""
    profile = profile_service.get_profile_or_404(db, profile_id)
    profile_service.add_log_entry(
        db,
        actor,
        profile,
        text=body.text,
        entry_date=body.entry_date,
        idempotency_key=str(body.idempotency_key) if body.idempotency_key else None,
    )
    view = _detail_for(db, actor, profile)
    db.commit()
    return view


@router.post(
    "/admin/profiles/{profile_id}/measurements",
    response_model=ProfileDetailRead,
    status_code=201,
)
def add_measurement(
    profile_id: DbId,
    body: ProfileMeasurementCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_WRITE)),
):
    profile = profile_service.get_profile_or_404(db, profile_id)
    profile_service.add_measurement(
        db,
        actor,
        profile,
        measured_on=body.measured_on,
        event=body.event,
        duration_tenths=body.duration_tenths,
        training_session_id=body.training_session_id,
    )
    view = _detail_for(db, actor, profile)
    db.commit()
    return view


@router.delete("/admin/profiles/{profile_id}/measurements/{measurement_id}", status_code=204)
def delete_measurement(
    profile_id: DbId,
    measurement_id: DbId,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission(P.YOUTH_WRITE)),
):
    profile = profile_service.get_profile_or_404(db, profile_id)
    profile_service.delete_measurement(db, actor, profile, measurement_id, may_empty=_may_delete(db, actor))
    db.commit()
    return Response(status_code=204)

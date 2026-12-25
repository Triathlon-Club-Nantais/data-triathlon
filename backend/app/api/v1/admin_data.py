"""Router d'administration des données (#117) — neuf ressources, dix gardes
(les deux lectures de `athletes:read` partagent une ressource, pas leur garde).

**Chacune porte sa garde individuellement, et nomme un pouvoir, jamais un rôle**
(#115, FR-017/FR-018). Aucune garde de préfixe, et ce n'est pas une préférence
de style : `admin.py` monte sous le même `/admin/` le signalement **anonyme** du
site public, qu'une garde posée sur le préfixe supprimerait sans que rien ne la
nomme.

Couche mince : validation, délégation à `services/admin_actions.py`, traduction
en HTTP. La transaction se clôt ici — le service `flush`, la route `commit` —,
ce qui rend l'action et sa trace indissociables (FR-015) : un refus lève avant
le commit, et rien n'est écrit, ni la donnée ni le journal.
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import MAX_PAGE, require_permission
from app.core.analytics import capture_event
from app.core.database import get_db
from app.core.permissions import P
from app.core.season import SEASON_MAX, SEASON_MIN, parse_seasons
from app.models.user import User
from app.repositories import athlete_repository, participation_repository
from app.schemas.admin import (
    AdminAthleteRead,
    AdminAthleteUpdate,
    AdminCourseUpdate,
    AthleteAliasList,
    AthleteDetachRequest,
    AthleteMergeImpact,
    AthleteMergeRequest,
    CourseDeletionImpact,
    CoursesWipeImpact,
    CoursesWipeResult,
    ParticipationReassign,
    ParticipationsWipeImpact,
    ParticipationsWipeResult,
    SeasonQuota,
    SeasonValidationCreate,
    SeasonValidationOut,
    TeammatesUpdate,
)
from app.schemas.course import CourseBrief
from app.schemas.ids import DbId
from app.schemas.participation import ParticipationOut
from app.services import admin_actions, athlete_csv, athlete_detach, athlete_merge
from app.services.auth import authorization

router = APIRouter(tags=["admin"])


def _athlete_record(athlete, participations: int, *, show_birth_date: bool = True) -> AdminAthleteRead:
    """Une fiche coureur prête à servir. Trois routes la construisent.

    Le compte est **fourni**, jamais déduit d'`athlete.participations` : lire la
    longueur de la relation hydraterait toute la collection pour n'en garder que
    la taille.
    """
    return AdminAthleteRead(
        id=athlete.id,
        nom=athlete.nom,
        prenom=athlete.prenom,
        birth_date=athlete.birth_date if show_birth_date else None,
        gender=athlete.gender,
        club=athlete.club,
        participations=participations,
    )


@router.get("/admin/athletes", response_model=list[AdminAthleteRead])
def search_athletes(
    search: str | None = Query(None, description="Filtre sur le nom et le prénom."),
    page: int = Query(1, ge=1, le=MAX_PAGE),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.ATHLETES_READ)),
):
    """Recherche de coureurs **avec leur identité complète** (FR-024).

    C'est la seule ressource du site qui rend une date de naissance, et c'est ce
    pouvoir qui la garde (FR-025). La lecture publique `GET /athletes` ne
    l'expose pas — l'y ajouter viderait cette garde de son objet.
    """
    return [
        _athlete_record(athlete, count)
        for athlete, count in athlete_repository.search_admin(
            db, search=search, page=page, page_size=page_size
        )
    ]


def _written_athlete(db: Session, athlete, user: User) -> AdminAthleteRead:
    """La fiche rendue par une écriture : `athletes:write` seul ne lit pas la
    date de naissance, qui ne sort que derrière `athletes:read` (FR-025)."""
    return _athlete_record(
        athlete,
        participation_repository.count_for_athlete(db, athlete.id),
        show_birth_date=authorization.has_permission(db, user, P.ATHLETES_READ),
    )


@router.get("/admin/athletes/{athlete_id}", response_model=AdminAthleteRead)
def get_athlete(
    athlete_id: DbId,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.ATHLETES_READ)),
):
    """Une fiche coureur **complète**, par son identifiant.

    Sans elle, l'écran d'édition atteint depuis un résultat n'aurait que
    l'`AthleteBrief` de la participation — **sans `birth_date`** — et
    l'enregistrement effacerait une date de naissance qu'il n'a jamais lue.
    """
    athlete = admin_actions.get_athlete(db, athlete_id=athlete_id)
    return _athlete_record(athlete, participation_repository.count_for_athlete(db, athlete_id))


@router.post(
    "/admin/participations/{participation_id}/reassign", response_model=ParticipationOut
)
def reassign_participation(
    participation_id: DbId,
    body: ParticipationReassign,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.PARTICIPATIONS_REASSIGN)),
):
    """Rattache un résultat au bon coureur.

    `POST` et non `PATCH` : ce n'est pas l'édition d'un champ, c'est un geste
    nommé qui déplace un rattachement et peut détruire une fiche coureur au
    passage.
    """
    participation = admin_actions.reassign_participation(
        db, participation_id=participation_id, athlete_id=body.athlete_id, user_id=user.id
    )
    db.commit()
    capture_event(
        "participation_reassigned",
        distinct_id=str(user.id),
        properties={"participation_id": participation_id},
    )
    return participation


@router.put(
    "/admin/participations/{participation_id}/teammates", response_model=ParticipationOut
)
def set_participation_teammates(
    participation_id: DbId,
    body: TeammatesUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.PARTICIPATIONS_REASSIGN)),
):
    """Attribue un résultat de relais à ses équipiers (#894).

    `PUT` : le corps est la composition voulue, et la rejouer ne change rien.
    """
    participation = admin_actions.set_teammates(
        db,
        participation_id=participation_id,
        teammates=[
            ref.athlete_id
            if ref.athlete_id is not None
            else admin_actions.NewTeammate(ref.athlete_name.strip(), ref.athlete_firstname.strip())
            for ref in body.teammates
        ],
        user_id=user.id,
    )
    db.commit()
    capture_event(
        "participation_teammates_set",
        distinct_id=str(user.id),
        properties={"participation_id": participation_id, "teammates": len(body.teammates)},
    )
    return participation


@router.get("/admin/courses/{course_id}/deletion-impact", response_model=CourseDeletionImpact)
def course_deletion_impact(
    course_id: DbId,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.COURSES_DELETE)),
):
    """Chiffre l'ampleur d'une suppression **avant** de la commettre (FR-026).

    Gardée par `courses:delete` et non par un pouvoir de lecture : qui peut
    détruire peut mesurer, et l'inverse n'aurait pas d'usage.
    """
    return admin_actions.course_deletion_impact(db, course_id=course_id)


@router.delete("/admin/courses/{course_id}", status_code=204)
def delete_course(
    course_id: DbId,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.COURSES_DELETE)),
):
    """Supprime une épreuve, ses résultats et les fiches coureur qu'elle laisse vides.

    Irréversible et sans corps de réponse : ce qui reste du geste est son entrée
    au journal (FR-018).
    """
    admin_actions.delete_course(db, course_id=course_id, user_id=user.id)
    db.commit()
    capture_event(
        "course_deleted",
        distinct_id=str(user.id),
        properties={"course_id": course_id},
    )


@router.get("/admin/courses/wipe-impact", response_model=CoursesWipeImpact)
def courses_wipe_impact(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.COURSES_WIPE_ALL)),
):
    """Chiffre l'ampleur d'une purge totale des épreuves **avant** de la commettre (#384).

    Gardée par `courses:wipe_all`, même logique que `course_deletion_impact` :
    qui peut détruire peut mesurer.
    """
    return admin_actions.courses_wipe_impact(db)


@router.delete("/admin/courses", response_model=CoursesWipeResult)
def wipe_all_courses(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.COURSES_WIPE_ALL)),
):
    """Vide le catalogue d'épreuves — sources et résultats compris (#384, suite).

    Strictement plus destructeur que `DELETE /admin/participations` : ici,
    les épreuves elles-mêmes et leurs sources disparaissent aussi. Irréversible,
    et rend désormais le décompte réel (#501) — ce qui reste du geste est son
    entrée au journal, mais l'administrateur qui vient d'agir doit pouvoir le
    lire sans y aller.
    """
    resume = admin_actions.wipe_all_courses(db, user_id=user.id)
    db.commit()
    return resume


@router.get("/admin/participations/wipe-impact", response_model=ParticipationsWipeImpact)
def participations_wipe_impact(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.PARTICIPATIONS_WIPE_ALL)),
):
    """Chiffre l'ampleur d'une purge totale des résultats **avant** de la commettre (#384).

    Gardée par `participations:wipe_all` et non par un pouvoir de lecture,
    même logique que `course_deletion_impact` : qui peut détruire peut
    mesurer, l'inverse n'aurait pas d'usage.
    """
    return admin_actions.wipe_impact(db)


@router.delete("/admin/participations", response_model=ParticipationsWipeResult)
def wipe_all_participations(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.PARTICIPATIONS_WIPE_ALL)),
):
    """Vide `participations`, purge les fiches devenues vides, force un rescrape (#384).

    `Course` et `course_sources` restent intacts. Irréversible, et rend
    désormais le décompte réel (#501) au lieu d'un `204` vide.
    """
    resume = admin_actions.wipe_all_participations(db, user_id=user.id)
    db.commit()
    return resume


@router.patch("/admin/athletes/{athlete_id}", response_model=AdminAthleteRead)
def update_athlete(
    athlete_id: DbId,
    body: AdminAthleteUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_WRITE)),
):
    """Corrige l'identité d'un coureur.

    `exclude_unset` et non `exclude_none` : `birth_date: null` est une mise à
    `NULL` légitime, et seule la présence du champ la distingue d'une absence.
    """
    changed_fields = body.model_dump(exclude_unset=True)
    athlete = admin_actions.update_athlete(
        db,
        athlete_id=athlete_id,
        fields=changed_fields,
        user_id=user.id,
    )
    db.commit()
    capture_event(
        "athlete_updated",
        distinct_id=str(user.id),
        properties={"fields_changed": list(changed_fields.keys())},
    )
    return _written_athlete(db, athlete, user)


@router.get("/admin/athletes/{athlete_id}/merge-impact", response_model=AthleteMergeImpact)
def athlete_merge_impact(
    athlete_id: DbId,
    absorbed_id: Annotated[DbId, Query()],
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_WRITE)),
    _lecture: User = Depends(require_permission(P.ATHLETES_READ)),
):
    """Aperçu de la fusion de `absorbed_id` dans cette fiche, sans écriture (#908).

    `athletes:read` en plus : l'aperçu montre la date de naissance des deux
    fiches, qui ne sort que derrière ce pouvoir (FR-025 de #117)."""
    return athlete_merge.merge_impact(db, kept_id=athlete_id, absorbed_id=absorbed_id)


@router.post("/admin/athletes/{athlete_id}/merge", response_model=AdminAthleteRead)
def merge_athlete(
    athlete_id: DbId,
    body: AthleteMergeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_WRITE)),
):
    """Absorbe `absorbed_id` dans cette fiche (#908) ; 409 si la fusion est refusée."""
    athlete = athlete_merge.merge_athletes(db, kept_id=athlete_id, absorbed_id=body.absorbed_id, user_id=user.id)
    db.commit()
    capture_event("athletes_merged", distinct_id=str(user.id), properties={})
    return _written_athlete(db, athlete, user)


@router.post("/admin/athletes/{athlete_id}/detach", response_model=AdminAthleteRead, status_code=201)
def detach_athlete_results(
    athlete_id: DbId,
    body: AthleteDetachRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_WRITE)),
    _reassign_actor: User = Depends(require_permission(P.PARTICIPATIONS_REASSIGN)),
):
    """Sépare des résultats vers une nouvelle fiche d'homonyme (#1209) et la rend.

    Deux pouvoirs : le geste crée une fiche (`athletes:write`) et déplace des
    résultats (`participations:reassign`)."""
    created = athlete_detach.detach_participations(
        db, athlete_id=athlete_id, participation_ids=body.participation_ids, user_id=user.id
    )
    db.commit()
    capture_event("athlete_detached", distinct_id=str(user.id), properties={"results": len(body.participation_ids)})
    return _athlete_record(created, participation_repository.count_for_athlete(db, created.id))


@router.get("/admin/athletes/{athlete_id}/aliases", response_model=AthleteAliasList)
def list_athlete_aliases(
    athlete_id: DbId,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.ATHLETES_WRITE)),
):
    """Les variantes de graphie de la fiche, que l'import lui rattache (#1242)."""
    return AthleteAliasList(aliases=athlete_merge.list_aliases(db, athlete_id=athlete_id))


@router.delete("/admin/athletes/{athlete_id}/aliases/{alias_id}", status_code=204)
def remove_athlete_alias(
    athlete_id: DbId,
    alias_id: DbId,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_WRITE)),
):
    """Retire une variante de la fiche (#1242) ; 404 si elle n'est pas la sienne."""
    athlete_merge.remove_alias(db, athlete_id=athlete_id, alias_id=alias_id, user_id=user.id)
    db.commit()


@router.get("/admin/athletes/{athlete_id}/season-quota", response_model=SeasonQuota)
def get_season_quota(
    athlete_id: DbId,
    season: int = Query(..., ge=SEASON_MIN, le=SEASON_MAX),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_SEASON_VALIDATE)),
):
    """Les trois signaux du barème de validation d'une saison (#709, FR-012)."""
    return admin_actions.season_quota(db, athlete_id=athlete_id, season=season)


@router.post(
    "/admin/athletes/{athlete_id}/season-validations",
    response_model=SeasonValidationOut,
    status_code=201,
)
def validate_season(
    athlete_id: DbId,
    body: SeasonValidationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_SEASON_VALIDATE)),
):
    """Valide la saison d'un coureur du club (#709)."""
    validation = admin_actions.validate_season(
        db, athlete_id=athlete_id, season=body.season, user_id=user.id
    )
    db.commit()
    return validation


@router.get(
    "/admin/season-validations.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_season_validations(
    seasons: str | None = Query(None),
    federal_only: bool = Query(False, description="Retire les disciplines hors fédération triathlon (liste réglée en admin)."),
    gender: Literal["M", "F"] | None = Query(None),
    q: str | None = Query(None, description="Recherche par nom et prénom, mot à mot.", max_length=100),
    status: Literal["validated", "not_validated", "quota_met_unvalidated"] | None = Query(None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.ATHLETES_SEASON_VALIDATE)),
):
    """La liste « Athlètes par saison » en CSV, avec ses filtres, pour le bureau (#1953)."""
    parsed_seasons = parse_seasons(seasons)
    rows = admin_actions.season_validations_export(
        db, seasons=parsed_seasons, federal_only=federal_only, gender=gender, q=q, status=status
    )
    suffix = "_".join(str(year) for year in sorted(parsed_seasons))
    if len(parsed_seasons) == 1:
        suffix = f"{parsed_seasons[0]}-{parsed_seasons[0] + 1}"
    return Response(
        athlete_csv.render_season_validations(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="athletes-{suffix or 'saisons'}.csv"'},
    )


@router.delete(
    "/admin/athletes/{athlete_id}/season-validations/{season}",
    status_code=204,
)
def unvalidate_season(
    athlete_id: DbId,
    season: int = Path(ge=SEASON_MIN, le=SEASON_MAX),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.ATHLETES_SEASON_VALIDATE)),
):
    """Dévalide la saison d'un coureur du club (#709)."""
    admin_actions.unvalidate_season(db, athlete_id=athlete_id, season=season, user_id=user.id)
    db.commit()


@router.patch("/admin/courses/{course_id}", response_model=CourseBrief)
def update_course(
    course_id: DbId,
    body: AdminCourseUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission(P.COURSES_WRITE)),
):
    """Corrige le libellé d'une épreuve — les quatre champs de son identité."""
    course = admin_actions.update_course(
        db,
        course_id=course_id,
        fields=body.model_dump(exclude_unset=True),
        user_id=user.id,
    )
    db.commit()
    return course

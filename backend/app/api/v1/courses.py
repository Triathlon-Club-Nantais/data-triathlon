"""Router Courses : liste, détail paginé avec participants, épreuves agrégées."""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app.api.deps import MAX_PAGE, is_volunteer
from app.core.club import is_club_scope
from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.season import parse_date as _parse_date
from app.core.season import parse_seasons
from app.repositories import (
    course_repository,
    course_source_repository,
    participation_repository,
)
from app.schemas.course import (
    CourseBrief,
    CourseCount,
    CourseSourceOut,
    CourseSummary,
    EventPage,
)
from app.schemas.ids import DbId
from app.schemas.participation import CourseParticipationPage, ParticipationOut
from app.services import challenge_service, quality, stats_service

router = APIRouter(tags=["courses"])


@router.get("/courses/events", response_model=EventPage)
def list_events(
    name: str | None = Query(None),
    event_type: str | None = Query(None),
    event_name: str | None = Query(None),
    scope: str | None = Query(None, description="« club » restreint aux membres du TCN."),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    seasons: str | None = Query(None),
    federal_only: bool = Query(
        False,
        description="Exclut les disciplines hors fédération triathlon (trail, course à pied, cyclisme).",
    ),
    sort: Literal["date_desc", "date_asc", "name", "imported_desc", "tcn_desc"] = Query("date_desc"),
    page: int = Query(1, ge=1, le=MAX_PAGE),
    page_size: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_db),
    volunteer: bool = Depends(is_volunteer),
):
    """Page d'épreuves distinctes (scroll infini) avec compteurs participants + TCN.

    Une épreuve qui n'a que des résultats en attente, et `pending_count`, ne
    sont rendus qu'aux bénévoles (#1519)."""
    return stats_service.list_events(
        db,
        name=name,
        event_type=event_type,
        event_name=event_name,
        club_only=is_club_scope(scope),
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
        seasons=parse_seasons(seasons),
        federal_only=federal_only,
        sort=sort,
        page=page,
        page_size=page_size,
        include_pending=volunteer,
    )


@router.get("/courses", response_model=list[CourseBrief])
def list_courses(
    course_id: DbId | None = Query(
        None, alias="id", description="Filtre exact par identifiant d'épreuve."
    ),
    name: str | None = Query(None, description="Recherche partielle sur le nom de l'épreuve."),
    event_type: str | None = Query(None),
    scope: str | None = Query(None, description="« club » restreint aux membres du TCN."),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    unreliable: bool = Query(
        False,
        description="Ne garde que les épreuves à revalider (indice de fiabilité défavorable).",
    ),
    awaiting_review: bool = Query(
        False,
        description="Ne garde que les épreuves calculées non fiables sans avis humain (#1232).",
    ),
    event_type_to_review: bool = Query(
        False,
        description="Ne garde que les épreuves dont le type vient du repli triathlon, à vérifier (#1744).",
    ),
    page: int = Query(1, ge=1, le=MAX_PAGE),
    page_size: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    volunteer: bool = Depends(is_volunteer),
):
    """Le catalogue d'épreuves, filtrable.

    `unreliable=true` sert la file de revalidation (#119) : une route dédiée
    aurait dupliqué cette pagination, ce tri et cette sérialisation pour le seul
    bénéfice d'un préfixe d'URL. Le paramètre n'expose rien de neuf —
    `CourseBrief` rend `is_reliable` et `quality_issues` depuis l'origine.
    `awaiting_review=true` (#1232) restreint la file à ce que compte sa
    pastille : les épreuves qu'aucun avis humain n'a encore tranchées.

    `id` (#718) retrouve une épreuve précise sans deviner son nom exact —
    utile quand on part d'un identifiant lu ailleurs (URL publique, journal
    d'administration). Il se cumule avec les autres filters comme eux tous,
    même si en pratique une seule épreuve porte un `id` donné.

    Une épreuve que seules des saisies en attente font exister n'est listée
    qu'aux bénévoles (#1615), ici comme dans `GET /courses/count`.
    """
    return course_repository.list_all(
        db,
        course_id=course_id,
        name=name,
        event_type=event_type,
        club_only=is_club_scope(scope),
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
        unreliable=unreliable,
        awaiting_review=awaiting_review,
        event_type_to_review=event_type_to_review,
        page=page,
        page_size=page_size,
        hide_pending_only=not volunteer,
    )


@router.get("/courses/count", response_model=CourseCount)
def count_courses(
    course_id: DbId | None = Query(
        None, alias="id", description="Filtre exact par identifiant d'épreuve."
    ),
    name: str | None = Query(None, description="Recherche partielle sur le nom de l'épreuve."),
    event_type: str | None = Query(None),
    scope: str | None = Query(None, description="« club » restreint aux membres du TCN."),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    unreliable: bool = Query(
        False,
        description="Ne garde que les épreuves à revalider (indice de fiabilité défavorable).",
    ),
    awaiting_review: bool = Query(
        False,
        description="Ne garde que les épreuves calculées non fiables sans avis humain (#1232).",
    ),
    event_type_to_review: bool = Query(
        False,
        description="Ne garde que les épreuves dont le type vient du repli triathlon, à vérifier (#1744).",
    ),
    db: Session = Depends(get_db),
    volunteer: bool = Depends(is_volunteer),
):
    """Combien d'épreuves `GET /courses` rendrait aux mêmes filters.

    Une route à part plutôt qu'un `total` ajouté à `GET /courses` : cette
    dernière rend une **liste**, l'envelopper serait un changement de contrat de
    v1 que le Principe IV réserve à une v2. Comptée séparément, la donnée est
    aussi mieux cachée côté front — elle ne dépend pas de `page`, donc feuilleter
    ne la recalcule pas.
    """
    return CourseCount(
        total=course_repository.count_all(
            db,
            course_id=course_id,
            name=name,
            event_type=event_type,
            club_only=is_club_scope(scope),
            date_from=_parse_date(date_from),
            date_to=_parse_date(date_to),
            unreliable=unreliable,
            awaiting_review=awaiting_review,
            event_type_to_review=event_type_to_review,
            hide_pending_only=not volunteer,
        )
    )


#: Plafond de la taille de tranche demandable, aligné sur `/courses/events`.
_MAX_PAGE_SIZE = 200

#: Valeur de `page_size` demandant le classement entier en une page.
_PAGE_SIZE_ALL = "all"


def _resolve_page_size(page_size: int | Literal["all"]) -> int | None:
    """Traduit `page_size` en taille de tranche, `None` valant « pas de découpage ».

    Le plafond ne peut pas être porté par `Query(ge=…, le=…)` : le paramètre est
    une union, et les bornes ne s'appliqueraient pas à la branche littérale.
    """
    if page_size == _PAGE_SIZE_ALL:
        return None
    if not 1 <= page_size <= _MAX_PAGE_SIZE:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("query", "page_size"),
                    "msg": (
                        f"page_size doit être compris entre 1 et {_MAX_PAGE_SIZE}, "
                        f"ou valoir « {_PAGE_SIZE_ALL} »."
                    ),
                    "input": page_size,
                }
            ]
        )
    return page_size


@router.get("/courses/{course_id}/summary", response_model=CourseSummary)
def get_course_summary(
    course_id: DbId, db: Session = Depends(get_db), volunteer: bool = Depends(is_volunteer)
):
    """Synthèse d'une épreuve **entière** (#163).

    N'accepte aucun paramètre, et c'est structurant : les agrégats ne dépendent
    ni de la recherche ni de la portée club en cours, sans quoi chercher un nom
    ferait tomber l'histogramme à une barre.
    """
    if not course_repository.get(db, course_id, hide_pending_only=not volunteer):
        raise NotFoundError("Course introuvable")
    summary = stats_service.course_summary(db, course_id)
    summary["challenges"] = challenge_service.for_course(db, course_id)
    return summary


@router.get("/courses/{course_id}/sources", response_model=list[CourseSourceOut])
def list_course_sources(
    course_id: DbId, db: Session = Depends(get_db), volunteer: bool = Depends(is_volunteer)
):
    """Les sources de chronométrage de l'épreuve, **non authentifié** (#284, D4).

    Ouverte comme le reste de l'API de lecture : savoir qu'une épreuve a deux
    chronométreurs et laquelle des deux alimente le classement affiché est une
    information de lecture, pas d'exploitation. Ce qui reste fermé, c'est
    l'écriture (soumettre, basculer l'active) et le nom du soumetteur, absent du
    schéma.

    **Le 404 précède la liste vide**, et les deux sont distincts : une épreuve
    inconnue est une erreur d'adresse, une épreuve sans source est une réponse
    valide (`[]`) — c'est l'état d'une épreuve saisie à la main. D'où la lecture
    préalable de l'épreuve, sur le patron des deux routes voisines ; sans elle,
    un identifiant inventé rendrait `[]` et se lirait comme « aucune source ».
    """
    if not course_repository.get(db, course_id, hide_pending_only=not volunteer):
        raise NotFoundError("Course introuvable")
    return course_source_repository.list_for_course(db, course_id)


@router.get("/courses/{course_id}", response_model=CourseParticipationPage)
def get_course(
    course_id: DbId,
    page: int = Query(1, ge=1, le=MAX_PAGE),
    page_size: int | Literal["all"] = Query(
        20, description="Taille de tranche, ou « all » pour le classement entier."
    ),
    q: str | None = Query(None, description="Recherche sur le nom ou le prénom de l'athlète."),
    scope: str | None = Query(None, description="« club » restreint aux membres du TCN."),
    club: str | None = Query(
        None,
        description="Libellé **exact** du club, tel que rendu par `/summary`.",
    ),
    category: str | None = Query(
        None,
        description="Code **exact** de catégorie, tel que rendu par `/summary`.",
    ),
    gender: Literal["M", "F"] | None = Query(
        None, description="Sexe de l'athlète ; ajoute la place par sexe à chaque ligne classée."
    ),
    db: Session = Depends(get_db),
    volunteer: bool = Depends(is_volunteer),
):
    """Classement d'une épreuve, **paginé par défaut**.

    C'est un changement de comportement de cette route, assumé (#163) : elle
    rendait l'intégralité des participations, soit plus de 2500 lignes sur les
    grosses épreuves. `page_size=all` laisse ce comportement atteignable à qui
    le demande explicitement.

    `club` et `category` ouvrent l'exploration depuis les cartes de synthèse
    (#486) : on y lit « BLAIN TRIATHLON 33 » ou « V2 12,0 % », on veut voir ces
    athlètes. Facultatifs et à défaut neutre (Principe V), ils se cumulent entre
    eux, avec `q` et avec `scope`. Une valeur qui ne correspond à personne rend
    une sélection vide, **jamais** un 404 : l'épreuve existe.

    `pending_participations` (#1273) : les résultats en attente de validation,
    aux mêmes filtres, hors de `participations` et de `total`. Lisibles des
    seuls bénévoles (#1519), vides pour le public ; comptés nulle part.

    `gender` (#1645) restreint au sexe demandé et pose `gender_place` sur les
    finishers classés, rangés en tête ; les autres lignes du sexe suivent.
    """
    # Une épreuve que seules des saisies en attente font exister : 404 au public (#1615).
    course = course_repository.get(db, course_id, hide_pending_only=not volunteer)
    if not course:
        raise NotFoundError("Course introuvable")
    resolved_page_size = _resolve_page_size(page_size)
    filters = {
        "q": q, "club_only": is_club_scope(scope), "club": club, "category": category, "gender": gender,
    }
    places, official = (
        participation_repository.gender_places(
            db, course_id, gender, complete=quality.has_complete_ranking(course.quality_issues)
        )
        if gender
        else ({}, False)
    )
    participations, total = participation_repository.list_page_for_course(
        db, course_id, page=page, page_size=resolved_page_size, official_gender_order=official, **filters
    )
    pending = (
        participation_repository.list_pending_for_course(db, course_id, **filters) if volunteer else []
    )
    rows = [ParticipationOut.model_validate(p) for p in participations]
    return {
        "course": CourseBrief.model_validate(course),
        "participations": [
            row.model_copy(update={"gender_place": places[row.id], "gender_place_official": official})
            if row.id in places
            else row
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": resolved_page_size,
        "pending_participations": [ParticipationOut.model_validate(p) for p in pending],
    }

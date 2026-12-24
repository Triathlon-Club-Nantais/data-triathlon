"""Agrégation des épreuves : une ligne par course avec ses compteurs."""
from datetime import date

from sqlalchemy import and_, case, func, literal, literal_column, or_, select
from sqlalchemy.orm import (
    Session,
)

from app.core.validation import validated_clause
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import course_repository
from app.repositories.dialect import is_postgres
from app.repositories.participation_repository import (
    _apply_course_filters,
    _apply_filters,
    _shown_awaiting,
)


def _grouped_events_query(
    db: Session,
    *,
    name=None,
    event_type=None,
    event_name=None,
    club_only=False,
    date_from=None,
    date_to=None,
    seasons=None,
    federal_only=False,
    include_pending=False,
):
    """Requête de base : une ligne par épreuve (course) avec compteurs total + TCN.

    Les comptes ne retiennent que les lignes validées, même quand
    `include_pending` fait entrer les lignes en attente dans la jointure : ces
    dernières ne sont comptées que dans `pending_count` (#1273).
    """
    validated = validated_clause(Participation.is_pending_validation)
    q = db.query(
        Course.id.label("course_id"),
        Course.name.label("event_name"),
        Course.event_date.label("event_date"),
        Course.event_type.label("event_type"),
        Course.is_relay.label("is_relay"),
        Course.distance_km.label("distance_km"),
        # Fiabilité (#486) : sélectionnées, mais **jamais ajoutées au `GROUP BY`**.
        # `quality_issues` est une colonne JSON, et PostgreSQL n'a pas d'opérateur
        # d'égalité sur ce type — la grouper passerait en SQLite et échouerait en
        # production. Le `GROUP BY Course.id` suffit par dépendance fonctionnelle,
        # ce qui rend d'ailleurs les cinq colonnes déjà listées redondantes.
        Course.is_reliable.label("is_reliable"),
        Course.quality_issues.label("quality_issues"),
        func.sum(case((validated, 1), else_=0)).label("total"),
        func.sum(
            case((and_(validated, Participation.counts_for_tcn.is_(True)), 1), else_=0)
        ).label("tcn_count"),
        func.sum(case((_shown_awaiting(db), 1), else_=0)).label("pending_count"),
    )
    q = _apply_filters(
        q,
        db,
        name=name,
        event_type=event_type,
        event_name=event_name,
        club_only=club_only,
        date_from=date_from,
        date_to=date_to,
        seasons=seasons,
        federal_only=federal_only,
        include_pending=include_pending,
    )
    return q.group_by(
        Course.id,
        Course.name,
        Course.event_date,
        Course.event_type,
        Course.is_relay,
        Course.distance_km,
    )


def _events_query_fast(
    db: Session,
    *,
    event_type=None,
    event_name=None,
    date_from=None,
    date_to=None,
    seasons=None,
    federal_only=False,
    include_pending=False,
):
    """Même forme de ligne que `_grouped_events_query`, lue sur les compteurs
    dénormalisés de `Course` (#623) — **aucune jointure** `Participation`/
    `Athlete`, donc valable seulement sans `name` ni `club_only` : les deux
    filtrent au niveau de la participation, avant l'agrégat, ce qu'un compteur
    déjà agrégé par épreuve ne peut plus reproduire (cf. `events_page`).

    `Course.participation_count > 0` reproduit l'exclusion que la jointure
    interne de `_grouped_events_query` fait par construction : une épreuve
    sans aucune participation validée (#270) n'y apparaît jamais, faute de
    ligne `Participation` à joindre.

    `include_pending` (#1273) l'y fait apparaître si elle porte un résultat en
    attente non refusé, et lit `pending_count` en sous-requête corrélée : pas
    de compteur dénormalisé pour une poignée de lignes (17 en production),
    qu'il faudrait tenir à chaque saisie, validation, refus et suppression.
    """
    pending_rows = (
        select(func.count(Participation.id))
        .where(Participation.course_id == Course.id, _shown_awaiting(db))
        .correlate(Course)
        .scalar_subquery()
    )
    q = db.query(
        Course.id.label("course_id"),
        Course.name.label("event_name"),
        Course.event_date.label("event_date"),
        Course.event_type.label("event_type"),
        Course.is_relay.label("is_relay"),
        Course.distance_km.label("distance_km"),
        Course.is_reliable.label("is_reliable"),
        Course.quality_issues.label("quality_issues"),
        Course.participation_count.label("total"),
        Course.tcn_count.label("tcn_count"),
        (pending_rows if include_pending else literal(0)).label("pending_count"),
    )
    if include_pending:
        q = q.filter(or_(Course.participation_count > 0, pending_rows > 0))
    else:
        q = q.filter(Course.participation_count > 0)
    return _apply_course_filters(
        q,
        db,
        event_type=event_type,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
        seasons=seasons,
        federal_only=federal_only,
    )


def events_with_counts(
    db: Session,
    *,
    name: str | None = None,
    event_type: str | None = None,
    event_name: str | None = None,
    club_only: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    seasons: list[int] | None = None,
    federal_only: bool = False,
) -> list:
    """Épreuves distinctes avec total participants et compte TCN (non paginé — carte/stats).

    Chemin rapide (#623) sans `name` ni `club_only` : lit les compteurs
    dénormalisés de `Course`, sans jointure `Participation`/`Athlete` — cf.
    `_events_query_fast`.
    """
    if name is None and not club_only:
        q = _events_query_fast(
            db,
            event_type=event_type,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
            seasons=seasons,
            federal_only=federal_only,
        )
    else:
        q = _grouped_events_query(
            db,
            name=name,
            event_type=event_type,
            event_name=event_name,
            club_only=club_only,
            date_from=date_from,
            date_to=date_to,
            seasons=seasons,
            federal_only=federal_only,
        )
    return q.order_by(Course.event_date.desc().nullslast(), Course.name).all()


def _events_order(db: Session, sort: str, event_name: str | None):
    """Ordre de tri des épreuves, toujours terminé par `Course.id` (#567).

    `_grouped_events_query` rend une ligne par `Course.id`, et plusieurs
    `Course` peuvent partager nom et date (six heats TimePulse, cas Mesquer —
    cf. `services/course_duplicates`) : sans clé de départage unique, ces
    lignes sont entièrement à égalité et `LIMIT/OFFSET` peut en rendre une
    deux fois, ou aucune.

    Si une recherche fuzzy est active (Postgres), la similarité **complète**
    le tri demandé au lieu de le remplacer — `sort` reste consulté, et
    `courses.name` reste dans l'ordre : le regroupement par compétition du
    front (#568) en dépend.
    """
    if sort == "date_asc":
        order = (Course.event_date.asc().nullslast(), Course.name, Course.id)
    elif sort == "name":
        order = (Course.name.asc(), Course.event_date.desc().nullslast(), Course.id)
    elif sort == "tcn_desc":
        # Trie sur l'alias `tcn_count`, que les deux requêtes de base exposent
        # (compteur dénormalisé ou agrégat filtré) : même nombre que la colonne rendue.
        order = (
            literal_column("tcn_count").desc(),
            Course.event_date.desc().nullslast(),
            Course.name,
            Course.id,
        )
    elif sort == "imported_desc":
        # « Derniers résultats enregistrés » de /ajouter (#201) : trier par date
        # d'entrée en base, pas par date d'épreuve — une épreuve ancienne qu'on
        # vient d'importer doit apparaître en tête, sans quoi la carte semble ne
        # rien avoir enregistré. `created_at` est figé au premier import (un
        # re-scrape ne le bouge pas, cf. modèle `Course`).
        order = (Course.created_at.desc(), Course.name, Course.id)
    else:
        # date_desc par défaut : dates nulles en dernier.
        order = (Course.event_date.desc().nullslast(), Course.name, Course.id)
    if event_name and is_postgres(db):
        return (course_repository.name_similarity(event_name).desc(), *order)
    return order


def events_page(
    db: Session,
    *,
    name: str | None = None,
    event_type: str | None = None,
    event_name: str | None = None,
    club_only: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    sort: str = "date_desc",
    page: int = 1,
    page_size: int = 30,
    include_pending: bool = False,
) -> dict:
    """Page d'épreuves (scroll infini) + total épreuves et total participations.

    **Chemin rapide (#623), sans `name` ni `club_only`** — le cas par défaut de
    `/resultats` et de son défilement infini. `_grouped_events_query` joint
    `Participation ⋈ Athlete ⋈ Course` et agrège **tout** l'ensemble filtré
    avant d'appliquer `OFFSET/LIMIT` : rendre 30 lignes de la page 3 coûte
    alors autant que rendre le classement entier, un coût proportionnel au
    nombre de participations filtrées et non à `page_size` (mesuré : 6 s sur
    la preview au chargement initial). `_events_query_fast` lit à la place les
    compteurs dénormalisés de `Course` (#623), sans aucune jointure.

    `name`/`club_only` restent sur l'ancien chemin, plus lent mais correct :
    ils filtrent au niveau de la participation, avant l'agrégat par épreuve,
    ce qu'un compteur déjà agrégé ne peut pas reproduire.

    Sous `include_pending` (un bénévole, #1519), les deux chemins listent aussi
    une épreuve qui n'a que des résultats en attente non refusés (#1273), avec
    `pending_count` ; `total`, `tcn_count`
    et `total_participations` ne comptent toujours que des résultats validés.
    `total_events` compte les épreuves listées, c'est sur lui que s'arrête le
    défilement infini.
    """
    offset = (page - 1) * page_size
    if name is None and not club_only:
        q = _events_query_fast(
            db,
            event_type=event_type,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
            seasons=seasons,
            federal_only=federal_only,
            include_pending=include_pending,
        )
        totals = q.with_entities(
            func.count(Course.id).label("total_events"),
            func.coalesce(func.sum(Course.participation_count), 0).label("total_participations"),
        ).one()
        total_events = totals.total_events or 0
        total_participations = totals.total_participations or 0
        rows = (
            q.order_by(*_events_order(db, sort, event_name))
            .offset(offset)
            .limit(page_size)
            .all()
        )
        return {
            "items": rows,
            "total_events": int(total_events),
            "total_participations": int(total_participations),
        }

    grouped = _grouped_events_query(
        db,
        name=name,
        event_type=event_type,
        event_name=event_name,
        club_only=club_only,
        date_from=date_from,
        date_to=date_to,
        seasons=seasons,
        federal_only=federal_only,
        include_pending=include_pending,
    )

    # `total_events` : COUNT(DISTINCT course_id) sur la requête filtrée plutôt
    # qu'un COUNT sur la sous-requête groupée — même valeur (`_apply_filters`
    # est la clause partagée des deux requêtes, prouvé par
    # tests/test_repositories/test_events_page_total_events.py), 12× moins
    # cher : #584 mesure 70 ms contre 6 ms sur 31 280 participations, la
    # moitié du temps de la route qui recalculait ce que la page groupée
    # venait de produire.
    counts = _apply_filters(
        db.query(
            func.count(func.distinct(Participation.course_id)).label("total_events"),
            func.coalesce(
                func.sum(case((validated_clause(Participation.is_pending_validation), 1), else_=0)), 0
            ).label("total_participations"),
        ),
        db,
        name=name,
        event_type=event_type,
        event_name=event_name,
        club_only=club_only,
        date_from=date_from,
        date_to=date_to,
        seasons=seasons,
        federal_only=federal_only,
        include_pending=include_pending,
    ).one()
    total_events = counts.total_events or 0
    total_participations = counts.total_participations or 0

    rows = (
        grouped.order_by(*_events_order(db, sort, event_name))
        .offset(offset)
        .limit(page_size)
        .all()
    )
    return {
        "items": rows,
        "total_events": int(total_events),
        "total_participations": int(total_participations),
    }

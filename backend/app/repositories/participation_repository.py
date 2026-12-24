"""Accès données pour Participation, incluant les filtres de la liste publique."""
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Literal, NamedTuple

from sqlalchemy import and_, case, exists, func, literal, literal_column, or_, select, union_all
from sqlalchemy import update as sql_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import (
    Session,
    aliased,
    contains_eager,
    joinedload,
    lazyload,
    selectinload,
    undefer,
)

from app.core import counter_scope

# `_normalize_sql` est module-privé (`core/club.py`) mais réutilisé tel quel —
# même miroir SQL que `tcn_clause`, single source of truth (cf. plan #635).
from app.core.club import _normalize_sql, broad_club_key, is_tcn, normalize_club
from app.core.discipline import federal_clause
from app.core.gender import GENDERS
from app.core.gender import gender_places as core_gender_places
from app.core.season import season_bounds, season_of
from app.core.text import deaccent
from app.core.validation import awaiting_validation_clause, validated_clause
from app.core.youth import is_youth
from app.models.admin_action_log import AdminActionLog
from app.models.athlete import Athlete
from app.models.course import Course
from app.models.participation import Participation, ParticipationTeammate
from app.repositories import club_alias_repository, course_repository
from app.repositories.athlete_repository import escape_like, name_filter, unaccent_like
from app.repositories.dialect import is_postgres
from app.scrapers.base import STATUS_DNF, STATUS_DNS, STATUS_DSQ, STATUS_FINISHER
from app.scrapers.classify import CANONICAL_TYPES
from app.scrapers.utils import MAX_RELAY_TEAMMATES


def get(db: Session, participation_id: int) -> Participation | None:
    return (
        db.query(Participation)
        .options(joinedload(Participation.athlete), joinedload(Participation.course))
        .filter(Participation.id == participation_id)
        .first()
    )


def exists_for_bib(db: Session, course_id: int, bib_number: str | None) -> bool:
    if not bib_number:
        return False
    return (
        db.query(Participation.id)
        .filter(Participation.course_id == course_id, Participation.bib_number == bib_number)
        .first()
        is not None
    )


def get_by_bib(db: Session, course_id: int, bib_number: str) -> Participation | None:
    return (
        db.query(Participation)
        .filter(Participation.course_id == course_id, Participation.bib_number == bib_number)
        .first()
    )


def carried_by(athlete_id: int):
    """Résultats de ce coureur : portés en direct, ou comme équipier d'un relais (#894)."""
    # Un `OR` entre les deux branches fait parcourir toute la table à PostgreSQL ;
    # une seule liste d'ids sert chaque branche par son index (#1391).
    direct = aliased(Participation)
    return Participation.id.in_(
        union_all(
            select(direct.id).where(direct.athlete_id == athlete_id),
            select(ParticipationTeammate.participation_id).where(
                ParticipationTeammate.athlete_id == athlete_id
            ),
        )
    )


def athlete_ids_on_course(db: Session, course_id: int) -> list[int]:
    """Tous les athlètes porteurs d'un résultat de l'épreuve, avant une suppression
    dont le verdict du club de leurs autres résultats dépend (#1206)."""
    return list(
        db.scalars(
            select(Participation.athlete_id).where(Participation.course_id == course_id).distinct()
        )
    )


def teammate_athlete_ids(db: Session, participation_id: int) -> list[int]:
    return [
        athlete_id
        for (athlete_id,) in db.query(ParticipationTeammate.athlete_id)
        .filter(ParticipationTeammate.participation_id == participation_id)
        .order_by(ParticipationTeammate.position)
    ]


def teammate_identities(db: Session, participation_ids: Iterable[int]) -> dict[int, list[tuple]]:
    """`(prénom, nom, date de naissance)` des équipiers de ces résultats, dans l'ordre (#894).

    Une requête pour toute une liste ; un résultat sans équipiers est absent.
    """
    ids = list(participation_ids)
    if not ids:
        return {}
    teams: dict[int, list[tuple]] = {}
    rows = (
        db.query(ParticipationTeammate.participation_id, Athlete.prenom, Athlete.nom, Athlete.birth_date)
        .join(Athlete, Athlete.id == ParticipationTeammate.athlete_id)
        .filter(ParticipationTeammate.participation_id.in_(ids))
        .order_by(ParticipationTeammate.participation_id, ParticipationTeammate.position)
    )
    for participation_id, *identity in rows:
        teams.setdefault(participation_id, []).append(tuple(identity))
    return teams


def teammate_names(db: Session, participation_ids: Iterable[int]) -> dict[int, list[str]]:
    """Noms « Prénom NOM » des équipiers, mêmes clés que `teammate_identities`."""
    return {
        participation_id: [f"{first_name} {last_name}".strip() for first_name, last_name, _ in team]
        for participation_id, team in teammate_identities(db, participation_ids).items()
    }


def replace_teammates(
    db: Session, participation: Participation, athlete_ids: Sequence[int]
) -> Participation:
    """Pose la composition d'un relais, dans l'ordre donné. Une liste vide l'efface."""
    participation.teammate_links.clear()
    db.flush()
    participation.teammate_links.extend(
        ParticipationTeammate(athlete_id=athlete_id, position=position)
        for position, athlete_id in enumerate(athlete_ids)
    )
    db.flush()
    return participation


def exists_for_athlete_on_course(
    db: Session, *, athlete_id: int, course_id: int, exclude_participation_id: int | None = None,
    validated_only: bool = False,
) -> bool:
    """Ce coureur a-t-il déjà un résultat sur cette épreuve ? (#117, FR-006)

    **Aucune contrainte de base ne couvre ce cas** : `uq_participation_bib` porte
    sur `(course_id, bib_number)`, pas sur l'athlète. Sans cette vérification, un
    rattachement peut classer deux fois la même personne sur une même course —
    une incohérence visible publiquement, dans les classements.

    `exclude_participation_id` écarte le résultat qu'on déplace : rattaché par
    la liaison d'un relais (#894), il se retrouverait lui-même.
    """
    q = db.query(Participation.id).filter(
        Participation.course_id == course_id, carried_by(athlete_id)
    )
    if exclude_participation_id is not None:
        q = q.filter(Participation.id != exclude_participation_id)
    if validated_only:
        q = q.filter(validated_clause(Participation.is_pending_validation))
    return q.first() is not None


def has_identical_bibless_entry(db: Session, fields: dict) -> bool:
    """Cette saisie sans dossard est-elle déjà gardée, quel que soit son état (#1980) ?"""
    # shortcut: read-then-write, two simultaneous sends both pass; validation refuses the second.
    rows = db.query(Participation).options(undefer(Participation.raw_data)).filter(
        Participation.athlete_id == fields["athlete_id"],
        Participation.course_id == fields["course_id"],
        Participation.bib_number.is_(None),
    )
    compared = fields.keys() - {"is_pending_validation"}
    return any(all(getattr(row, key) == fields[key] for key in compared) for row in rows)


def reassign(
    db: Session, participation: Participation, *, athlete_id: int, lock: bool = False
) -> Participation:
    """Rattache ce résultat à un autre coureur. **Ne touche rien d'autre** (#117).

    Ni les temps, ni les rangs, ni le statut, ni `course_id` : déplacer un
    résultat vers une autre *épreuve* n'est pas dans le périmètre de #117, et le
    silence sur les valeurs mesurées est délibéré. `lock` fige la fiche contre
    les imports à venir (#896).
    """
    participation.athlete_id = athlete_id
    if lock:
        participation.athlete_locked = True
    db.flush()
    return participation


def count_for_course(db: Session, course_id: int) -> int:
    """Nombre de participations d'une course — avec ou sans dossard."""
    return (
        db.query(func.count(Participation.id))
        .filter(Participation.course_id == course_id)
        .scalar()
        or 0
    )


def count_all(db: Session) -> int:
    """Nombre total de participations en base (#384)."""
    return db.query(func.count(Participation.id)).scalar() or 0


def manual_work_clauses() -> dict:
    """Ce qu'un humain a posé et qu'aucune source ne republie (#1972, #1897)."""
    return {
        "manual_entries": and_(
            Participation.is_rejected.is_(False),
            or_(
                Participation.is_pending_validation.is_(True),
                Participation.validated_at.is_not(None),
                Participation.evidence_url.is_not(None),
            ),
        ),
        "locked_results": Participation.athlete_locked.is_(True),
        # L'import compose aussi des relais (#895), et la source les republie : seul le journal dit
        # lesquels un admin a posés.
        # shortcut: un relais composé il y a plus de 12 mois n'est plus compté (journal purgé), à
        # marquer sur la participation si cela arrive.
        "composed_relays": and_(
            Participation.teammate_links.any(),
            Participation.id.in_(
                select(AdminActionLog.entity_id).where(AdminActionLog.action == "participation.set_teammates")
            ),
        ),
    }


def is_human_attributed(db: Session, participation_id: int) -> bool:
    """Fiche choisie par un admin, ou relais composé par lui (#1906)."""
    clauses = manual_work_clauses()
    return db.scalar(
        select(Participation.id).where(
            Participation.id == participation_id,
            or_(clauses["locked_results"], clauses["composed_relays"]),
        )
    ) is not None


def is_manual_entry(db: Session, participation_id: int) -> bool:
    """Saisie manuelle en attente ou validée, jamais refusée."""
    return db.scalar(
        select(Participation.id).where(
            Participation.id == participation_id, manual_work_clauses()["manual_entries"]
        )
    ) is not None


def count_manual_work(db: Session, *, course_id: int | None = None) -> dict[str, int]:
    """Lignes de chaque sorte, d'une épreuve ou de toute la base."""
    query = select(*(func.count().filter(clause).label(kind) for kind, clause in manual_work_clauses().items()))
    query = query.select_from(Participation)
    if course_id is not None:
        query = query.where(Participation.course_id == course_id)
    return dict(db.execute(query).one()._mapping)


def list_manual_work(db: Session, course_id: int) -> dict[str, list[Participation]]:
    """Les lignes que `count_manual_work` compte sur cette épreuve."""
    return {
        kind: list(db.scalars(
            select(Participation)
            .options(joinedload(Participation.athlete))
            .where(Participation.course_id == course_id, clause)
            .order_by(Participation.id)
        ))
        for kind, clause in manual_work_clauses().items()
    }


def delete(db: Session, participation: Participation) -> None:
    """Supprime **un** résultat, et lui seul (#439).

    Prend l'entité et non un identifiant : l'appelant l'a déjà hydratée pour en
    construire la trace au journal, la relire ici serait un aller-retour de plus.
    Aucune purge de fiche coureur — c'est la décision D5, pas un oubli.
    """
    db.delete(participation)
    db.flush()


def delete_teammates(db: Session, *, course_id: int | None = None) -> None:
    """Efface les compositions de relais (#894), d'une épreuve ou de toute la base.

    À appeler avant tout `DELETE` de masse sur `participations` : le
    `ON DELETE CASCADE` de la liaison est inerte en SQLite (aucun
    `PRAGMA foreign_keys=ON`), et un id de participation réutilisé hériterait
    d'équipiers fantômes.
    """
    q = db.query(ParticipationTeammate)
    if course_id is not None:
        q = q.filter(
            ParticipationTeammate.participation_id.in_(
                select(Participation.id).where(Participation.course_id == course_id)
            )
        )
    q.delete(synchronize_session=False)


def delete_all(db: Session) -> int:
    """Supprime **toutes** les participations de la base. Rend le nombre effacé (#384).

    Patron de `delete_for_course`, sans filtre : une purge totale n'a pas de
    course à périmer une par une — `Course` et `course_sources` restent
    strictement intacts, seule `participations` se vide.
    """
    delete_teammates(db)
    deleted = db.query(Participation).delete(synchronize_session=False)
    db.flush()
    return deleted


def delete_for_course(db: Session, course: Course) -> int:
    """Supprime **toutes** les participations de l'épreuve. Rend le nombre effacé (#285).

    Un `DELETE` d'ensemble et non une boucle sur la collection : une bascule de
    source réécrit des classements de 1811 lignes, et les hydrater une à une pour
    les jeter est un aller-retour par ligne.

    Prend l'entité et non un `course_id`, parce qu'il faut la **périmer** après
    coup : `synchronize_session=False` est le seul mode qui n'ait pas de coût, mais
    il laisse `course.participations` sur son contenu d'avant. Or l'appelant
    ré-importe juste derrière, et le persister lit cette collection — il y verrait
    les lignes qu'on vient d'effacer, et les compterait comme déjà en base.
    """
    delete_teammates(db, course_id=course.id)
    deleted = (
        db.query(Participation)
        .filter(Participation.course_id == course.id)
        .delete(synchronize_session=False)
    )
    db.expire(course, ["participations"])
    db.flush()
    return deleted


def shared_finisher_counts(db: Session, *, minimum: int) -> list[tuple[int, int, int]]:
    """`(course_a, course_b, partagés)` : finishers au même athlète **et** au même temps.

    Signal du motif « mêmes participants » de la détection de doublons (#910),
    indépendant du nom, du provider et de `is_relay`. `course_a < course_b`, et
    seules les paires d'au moins `minimum` lignes partagées sortent.
    """
    other = aliased(Participation)
    return [
        tuple(row)
        for row in (
            db.query(Participation.course_id, other.course_id, func.count())
            .join(
                other,
                and_(
                    other.athlete_id == Participation.athlete_id,
                    other.course_id > Participation.course_id,
                    other.total_time == Participation.total_time,
                ),
            )
            .filter(
                Participation.status == STATUS_FINISHER,
                other.status == STATUS_FINISHER,
                Participation.total_time.isnot(None),
                validated_clause(Participation.is_pending_validation),
                validated_clause(other.is_pending_validation),
            )
            .group_by(Participation.course_id, other.course_id)
            .having(func.count() >= minimum)
            .all()
        )
    ]


def named_bibs_by_course(db: Session, course_ids: Sequence[int]) -> dict[int, set[str]]:
    """Dossards des partants **nommés** de chaque épreuve (#1004).

    Une ligne sans dossard ou sans nom d'athlète n'y entre pas : c'est l'entrée
    fantôme que le scraper timepulse ignore depuis #784.
    """
    if not course_ids:
        return {}
    rows = (
        db.query(Participation.course_id, Participation.bib_number)
        .join(Athlete, Athlete.id == Participation.athlete_id)
        .filter(
            Participation.course_id.in_(course_ids),
            Participation.bib_number.isnot(None),
            Participation.bib_number != "",
            Athlete.nom != "",
        )
        .all()
    )
    bibs: dict[int, set[str]] = {course_id: set() for course_id in course_ids}
    for course_id, bib in rows:
        bibs[course_id].add(bib)
    return bibs


def count_bibs_absent_from(
    db: Session, *, course_id: int, other_course_id: int
) -> tuple[int, int]:
    """Participations de `course_id` sans jumeau de dossard dans `other_course_id`.

    Rend `(total, tcn)` : ce que la fusion de #287 perdrait, et **combien
    concernent des membres du club** — le second chiffre est celui qui décide en
    pratique, deux chronométreurs ne publiant pas les mêmes partants (#261).

    Le rapprochement se fait par **dossard**, la clé de `uq_participation_bib` :
    c'est la seule identité qu'un même partant garde d'un chronométreur à
    l'autre, l'orthographe des noms, elle, variant d'une source à l'autre.

    **Un dossard absent ou vide n'a pas d'équivalent, par construction** — il n'y
    a rien pour le rapprocher, et deux chaînes vides ne sont pas le même coureur.
    Les compter comme rapprochés annoncerait des résultats sauvés qui
    disparaîtraient.

    `NOT EXISTS` corrélé, et non `NOT IN` : un `NULL` dans la sous-requête rend
    un `NOT IN` **toujours faux**, donc l'aperçu annoncerait « aucune perte » dès
    qu'un seul partant de la cible n'a pas de dossard. Une seule requête
    agrégée, deux colonnes : compter en Python supposerait de charger les deux
    classements, soit 1811 lignes sur la plus chargée des épreuves en base.
    """
    twin = aliased(Participation)
    has_twin = (
        db.query(twin.id)
        .filter(
            twin.course_id == other_course_id,
            twin.bib_number == Participation.bib_number,
        )
        .exists()
    )
    total, tcn = (
        db.query(
            func.count(Participation.id),
            func.sum(case((Participation.counts_for_tcn.is_(True), 1), else_=0)),
        )
        .filter(
            Participation.course_id == course_id,
            or_(
                Participation.bib_number.is_(None),
                Participation.bib_number == "",
                ~has_twin,
            ),
        )
        .one()
    )
    return int(total or 0), int(tcn or 0)


def count_for_athlete(db: Session, athlete_id: int) -> int:
    """Nombre de résultats portés par un coureur — le poids de sa fiche.

    Un `COUNT()` et non `len(athlete.participations)` : ce dernier hydrate la
    collection entière pour n'en garder que la taille, et un coureur prolifique
    en porte des dizaines.
    """
    return (
        db.query(func.count(Participation.id))
        .filter(carried_by(athlete_id))
        .scalar()
        or 0
    )


def finishers_count_by_group(
    db: Session, course_ids: Iterable[int]
) -> dict[tuple[int, bool], int]:
    """Nombre de finishers classés par (course, solo/relais).

    Seule population comparable à `rank_overall` : les DNF/DNS/DSQ n'ont pas de
    rang, et solos et relais sont classés séparément (deux « rang 1 » légitimes
    dans une même course, cf. `services/quality.py`). Un groupe sans finisher
    classé est absent du résultat — l'appelant distingue « zéro classé » de
    « compte inconnu ».

    Exclut les résultats en attente de validation (#270, FR-021) : la taille du
    classement annoncée sur la fiche athlète (`course_finishers`) doit rester
    celle du classement publié.
    """
    ids = list(dict.fromkeys(course_ids))
    if not ids:
        return {}
    rows = (
        db.query(
            Participation.course_id,
            Participation.is_relay,
            func.count(Participation.id),
        )
        .filter(
            Participation.course_id.in_(ids),
            func.lower(Participation.status) == STATUS_FINISHER,
            Participation.rank_overall.isnot(None),
            validated_clause(Participation.is_pending_validation),
        )
        .group_by(Participation.course_id, Participation.is_relay)
        .all()
    )
    return {(course_id, bool(is_relay)): count for course_id, is_relay, count in rows}


def create_unless_bib_taken(db: Session, **fields) -> Participation | None:
    """`create` sous point de reprise : `None` si `uq_participation_bib` cède, la
    transaction en cours restant utilisable. Une lecture préalable (`get_by_bib`)
    est franchie par deux saisies simultanées, la contrainte jamais (#1519)."""
    try:
        with db.begin_nested():
            participation = create(db, **fields)
    except IntegrityError:
        return None
    return participation


def create(db: Session, **fields) -> Participation:
    participation = Participation(**fields)
    db.add(participation)
    db.flush()
    return participation


def create_batch(db: Session, participations_fields: Sequence[dict]) -> list[Participation]:
    """Crée un lot de participations neuves en un seul aller-retour DB (#706).

    Même contrat que `athlete_repository.create_batch` : un seul `db.flush()`
    pour tout le lot, instances restant suivies par la session. La clé optionnelle
    `teammate_ids` pose la composition d'un relais (#895) dans ce même `flush`.
    """
    if not participations_fields:
        return []
    created = [_new_participation(dict(fields)) for fields in participations_fields]
    db.add_all(created)
    db.flush()
    return created


def _new_participation(fields: dict) -> Participation:
    teammate_ids = fields.pop("teammate_ids", ())
    participation = Participation(**fields)
    participation.teammate_links = [
        ParticipationTeammate(athlete_id=athlete_id, position=position)
        for position, athlete_id in enumerate(teammate_ids)
    ]
    return participation


def update(db: Session, participation: Participation, *, flush: bool = True, **fields) -> Participation:
    """Écrit les `fields` fournis sur une participation existante.

    Ne touche que les colonnes passées : le persister a déjà décidé, champ par
    champ, lesquelles la source a le droit de réécrire (fusion prudente).
    `flush=False` laisse l'UPDATE au prochain flush de l'appelant : le persister
    regroupe ainsi les lignes d'une tranche en un seul `executemany` (#1503).
    """
    for key, value in fields.items():
        setattr(participation, key, value)
    if flush:
        db.flush()
    return participation


def season_clause(seasons: list[int]):
    """OU de plages de dates pour les saisons demandées (event_date NULL exclu).

    Publique (pas de `_`) : réutilisée telle quelle par `athlete_repository`
    (#274) plutôt que recopiée — `core/season.py` reste pur (aucune dépendance
    SQLAlchemy), donc cette clause vit ici, au plus près de `Course.event_date`.
    """
    bounds = [season_bounds(y) for y in seasons]
    return or_(
        *[and_(Course.event_date >= start, Course.event_date <= end) for start, end in bounds]
    )


def _apply_course_filters(
    q, db, *, event_type, event_name, date_from, date_to, seasons, federal_only
):
    """Les filtres qui ne portent que sur `Course` — jamais sur une jointure.

    Extrait d'`_apply_filters` pour `events_page`/`events_with_counts` (#623) :
    ces six-là suffisent à filtrer `Course` seule, contrairement à `name`
    (`Athlete`) et `club_only` (`Participation.club`), qui exigent la
    jointure et sont incompatibles avec la lecture directe des compteurs
    dénormalisés — cf. `_events_query_fast`.
    """
    if event_type:
        q = q.filter(Course.event_type == event_type)
    if event_name:
        q = q.filter(course_repository.name_filter(db, event_name))
    if date_from:
        q = q.filter(Course.event_date >= date_from)
    if date_to:
        q = q.filter(Course.event_date <= date_to)
    if seasons:
        q = q.filter(season_clause(seasons))
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    return q


def _apply_filters(
    q,
    db,
    *,
    name,
    event_type,
    event_name,
    club_only,
    date_from,
    date_to,
    course_id=None,
    seasons=None,
    federal_only=False,
    include_pending=False,
    gender=None,
):
    """Joint Athlete + Course et applique les filtres communs (liste + épreuves).

    `validated_clause` exclut systématiquement les résultats en attente de
    validation (#270, FR-021) : cette fonction alimente `list_participations`
    et, via `_grouped_events_query`, `events_with_counts`/`events_page` — soit
    trois surfaces publiques agrégées.

    `include_pending` (#1273, `events_page` seulement) garde en plus les lignes
    en attente non refusées, pour qu'une épreuve qui n'a qu'elles soit listée.
    Les comptes restent alors à la charge de l'appelant, sous `validated_clause`.
    """
    kept = validated_clause(Participation.is_pending_validation)
    if include_pending:
        kept = or_(kept, _shown_awaiting(db))
    q = q.join(Athlete, Participation.athlete_id == Athlete.id).join(
        Course, Participation.course_id == Course.id
    ).filter(kept)
    if course_id is not None:
        q = q.filter(Participation.course_id == course_id)
    if name:
        q = q.filter(name_filter(name))
    if club_only:
        q = q.filter(Participation.counts_for_tcn.is_(True))
    if gender:
        q = q.filter(_gender_clause(gender))
    q = _apply_course_filters(
        q,
        db,
        event_type=event_type,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
        seasons=seasons,
        federal_only=federal_only,
    )
    return q


def list_participations(
    db: Session,
    *,
    name: str | None = None,
    event_type: str | None = None,
    event_name: str | None = None,
    club_only: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    course_id: int | None = None,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    gender: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> list[Participation]:
    q = db.query(Participation).options(
        joinedload(Participation.athlete),
        joinedload(Participation.course).selectinload(Course.sources),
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
        course_id=course_id,
        seasons=seasons,
        federal_only=federal_only,
        gender=gender,
    )
    offset = (page - 1) * page_size
    # Pour le détail d'une épreuve, trier par classement ; sinon par date d'import.
    order = (
        (Participation.rank_overall.is_(None), Participation.rank_overall)
        if course_id
        else (Participation.created_at.desc(),)
    )
    return q.order_by(*order).offset(offset).limit(page_size).all()


def list_for_athlete(
    db: Session,
    athlete_id: int,
    *,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    include_pending: bool = False,
) -> list[Participation]:
    """Participations d'un athlète, filtrables comme les agrégats du club (#502).

    `include_pending` y fait entrer les lignes en attente et refusées : la fiche
    ne les montre qu'à un bénévole (#1519, FR-019).

    Les deux filtres sont **neutres par défaut** : la fiche athlète
    (`GET /athletes/{id}` sans paramètre) continue de rendre une carrière
    entière. Ils n'existent que pour Mon espace,
    qui doit compter sur exactement la même base que les compteurs club — d'où
    les mêmes clauses que `for_stats`, et non une recopie.
    """
    q = (
        db.query(Participation)
        .options(joinedload(Participation.course).selectinload(Course.sources))
        .filter(carried_by(athlete_id))
    )
    if not include_pending:
        q = q.filter(validated_clause(Participation.is_pending_validation))
    if seasons or federal_only:
        q = q.join(Course, Participation.course_id == Course.id)
    if seasons:
        q = q.filter(season_clause(seasons))
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    return q.order_by(Participation.created_at.desc()).all()


def list_pending(db: Session) -> list[Participation]:
    """Résultats déclarés en attente de validation, tous clubs confondus (#271).

    Aucun filtre `tcn_clause`/`scope` : les bénévoles valident les saisies de
    leurs propres membres (research.md §D5 de la feature).

    Exclut les entrées rejetées (#437) : une entrée rejetée reste
    `is_pending_validation=True` pour toujours, mais n'a plus sa place dans
    la file — c'est `list_rejected` ci-dessous qui la rend visible.
    """
    return (
        db.query(Participation)
        .options(joinedload(Participation.athlete), joinedload(Participation.course).selectinload(Course.sources))
        .filter(Participation.is_pending_validation.is_(True), Participation.is_rejected.is_(False))
        .order_by(Participation.created_at.desc())
        .all()
    )


def count_pending(db: Session) -> int:
    """La taille de `list_pending`, pour la pastille de la nav (#1232)."""
    return (
        db.query(Participation)
        .filter(Participation.is_pending_validation.is_(True), Participation.is_rejected.is_(False))
        .count()
    )


def list_rejected(db: Session) -> list[Participation]:
    """Résultats signalés non conformes par un bénévole, tous clubs confondus (#437)."""
    return (
        db.query(Participation)
        .options(joinedload(Participation.athlete), joinedload(Participation.course).selectinload(Course.sources))
        .filter(Participation.is_pending_validation.is_(True), Participation.is_rejected.is_(True))
        .order_by(Participation.created_at.desc())
        .all()
    )


class ValidationQueueTimestamps(NamedTuple):
    """Trois populations disjointes, lues telles quelles (US13, #466).

    Le calcul de l'arriéré par jour et du délai moyen de résolution vit dans
    le service — cette fonction ne fait que lire, sens unique de l'archi
    (Principe II).
    """

    #: Encore actionnable (`list_pending`) : une seule date, la file ne connaît pas de sortie.
    actionable_since: list[datetime]
    #: `(created_at, validated_at)` — résolutions validées dont le timestamp existe.
    validated: list[tuple[datetime, datetime]]
    #: `(created_at, rejected_at)` — résolutions rejetées dont le timestamp existe.
    rejected: list[tuple[datetime, datetime]]


def validation_queue_timestamps(db: Session) -> ValidationQueueTimestamps:
    """Données brutes de l'historique de la file bénévole (US13, #466).

    Une résolution antérieure au déploiement de `validated_at`/`rejected_at`
    n'a pas de timestamp : elle est **exclue** plutôt que reconstituée à
    l'aveugle (`data-model.md` de la feature) — d'où le filtre `isnot(None)`
    sur `validated`/`rejected`, qui ne reprend pas simplement
    `is_pending_validation`/`is_rejected`.
    """
    actionable_since = [
        created_at
        for (created_at,) in db.query(Participation.created_at).filter(
            Participation.is_pending_validation.is_(True),
            Participation.is_rejected.is_(False),
        )
    ]
    validated = list(
        db.query(Participation.created_at, Participation.validated_at).filter(
            Participation.validated_at.isnot(None)
        )
    )
    rejected = list(
        db.query(Participation.created_at, Participation.rejected_at).filter(
            Participation.rejected_at.isnot(None)
        )
    )
    return ValidationQueueTimestamps(actionable_since=actionable_since, validated=validated, rejected=rejected)


def has_pending_for_course(db: Session, course_id: int) -> bool:
    """Cette épreuve porte-t-elle au moins un résultat en attente actionnable ? (#271, #437)

    Scope la portée du renommage bénévole. Exclut les rejetées, sur la même
    logique que `list_pending` : une épreuve dont l'unique résultat en
    attente a été rejeté n'a plus de raison d'être renommable depuis cette
    page tant qu'il n'est pas d'abord dé-rejeté.
    """
    return (
        db.query(Participation.id)
        .filter(
            Participation.course_id == course_id,
            Participation.is_pending_validation.is_(True),
            Participation.is_rejected.is_(False),
        )
        .first()
        is not None
    )


def categories_and_clubs_for_course(db: Session, course_id: int) -> list[tuple[str | None, str | None]]:
    """(catégorie, club) de chaque ligne de l'épreuve, tous statuts (#1287)."""
    return [
        tuple(row)
        for row in db.query(Participation.category, Participation.club)
        .filter(Participation.course_id == course_id)
        .all()
    ]


def course_category_rows(db: Session) -> list[tuple]:
    """Distinct `(course_id, category, course name, event date)` of every stored result."""
    return (
        db.query(Participation.course_id, Participation.category, Course.name, Course.event_date)
        .join(Course, Participation.course_id == Course.id)
        .distinct()
        .all()
    )


def list_for_course(db: Session, course_id: int) -> list[Participation]:
    """Les lignes qu'un import relit et compare, `raw_data` comprise."""
    return (
        db.query(Participation)
        .options(joinedload(Participation.athlete), undefer(Participation.raw_data))
        .filter(Participation.course_id == course_id)
        .order_by(Participation.rank_overall.is_(None), Participation.rank_overall)
        .all()
    )


def list_ranking_for_course(db: Session, course_id: int) -> list[Participation]:
    """Classement de référence des statistiques détaillées (#938) : sans les
    résultats en attente, qui n'en reçoivent pas non plus (#1281).

    Les statistiques ne lisent pas les équipiers : pas de chargement par tranche (#2005).
    """
    return (
        db.query(Participation)
        .options(lazyload(Participation.teammate_links))
        .filter(
            Participation.course_id == course_id,
            validated_clause(Participation.is_pending_validation),
        )
        .order_by(Participation.rank_overall.is_(None), Participation.rank_overall, Participation.id)
        .all()
    )


# Groupes d'affichage : finishers, puis DNF, DSQ, DNS. Un statut vide ou inconnu
# est un finisher potentiel et reste dans le groupe 0 (cf. `raceOrder.groupRank`).
_DISPLAY_GROUP = case(
    (func.upper(func.coalesce(Participation.status, "")) == "DNF", 1),
    (func.upper(func.coalesce(Participation.status, "")) == "DSQ", 2),
    (func.upper(func.coalesce(Participation.status, "")) == "DNS", 3),
    else_=0,
)

# Un temps vide ou `00:00:00` vaut temps absent — sémantique partagée avec le front.
_MISSING_TIME = or_(
    Participation.total_time.is_(None),
    Participation.total_time == "",
    Participation.total_time == "00:00:00",
)


def _display_order():
    """Ordre du classement d'une épreuve, **seule** définition du projet.

    Il vivait en JavaScript (`orderParticipations`) tant que le classement
    entier arrivait d'un coup ; paginé, un ordre de requête différent de l'ordre
    d'écran fait que la tranche N servie n'est pas la tranche N affichée (#163).

    Les clés « valeur absente » sont des booléens 0/1 et non un `NULLS LAST` :
    SQLite place les `NULL` en tête en tri croissant, PostgreSQL en queue, et un
    `ORDER BY` nu diverge donc entre le développement et la production.

    La comparaison alphabétique des temps vaut comparaison chronologique : ils
    sont normalisés en `HH:MM:SS` à deux chiffres d'heures à l'import.
    """
    return (
        _DISPLAY_GROUP,
        # Finishers : rang croissant, les non classés en fin.
        case((and_(_DISPLAY_GROUP == 0, Participation.rank_overall.is_(None)), 1), else_=0),
        case((_DISPLAY_GROUP == 0, Participation.rank_overall), else_=None),
        # Non-finishers : temps croissant, les temps absents en fin.
        case((and_(_DISPLAY_GROUP != 0, _MISSING_TIME), 1), else_=0),
        case(
            (and_(_DISPLAY_GROUP != 0, ~_MISSING_TIME), Participation.total_time),
            else_="",
        ),
        func.lower(Athlete.nom),
        func.lower(Athlete.prenom),
        # Départage final : deux homonymes exacts (même nom/prénom, même groupe,
        # même rang, même temps) ne sont sinon départagés par rien, et un
        # feuilletage peut alors voir la même ligne deux fois ou pas du tout
        # (#566). `Participation.id` ne peut jamais être à égalité.
        Participation.id,
    )


#: Population classée par sexe (#1645) : finishers individuels portant un rang.
_GENDER_RANKED = and_(
    _DISPLAY_GROUP == 0,
    Participation.rank_overall.is_not(None),
    Participation.is_relay.is_(False),
)


def gender_places(
    db: Session, course_id: int, gender: Literal["M", "F"], *, complete: bool
) -> tuple[dict[int, int], bool]:
    """Place par sexe de chaque ligne classée de l'épreuve, et son caractère officiel.

    La règle est `core.gender.gender_places`, appliquée à la population classée
    dans `_display_order`. Calculée sur l'épreuve entière, une recherche ou une
    page ne la décale donc pas.
    """
    rows = db.execute(
        select(Participation.id, Participation.rank_gender)
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .where(
            Participation.course_id == course_id,
            validated_clause(Participation.is_pending_validation),
            Athlete.gender == gender,
            _GENDER_RANKED,
        )
        .order_by(*_display_order())
    ).all()
    return core_gender_places([tuple(row) for row in rows], complete=complete)


def _club_filter_targets(db: Session, club: str, course_id: int) -> set[str]:
    """Les formes normalisées qu'un filtre `club=` doit retenir (#635).

    Additif par rapport à l'égalité stricte d'avant #635 : un libellé sans
    alias déclaré retombe sur sa seule forme normalisée — comportement
    inchangé, rien de ce qui matchait avant ne cesse de matcher (Principe IV).
    Le TCN reste gouverné par son propre registre
    (`counter_scope.tcn_club_labels`), jamais par `club_alias` : les deux
    mécanismes restent séparés (cf. design #635).

    Depuis #1127, les graphies de l'épreuve qui partagent la clé large de
    « Top clubs » (`broad_club_key`) s'y ajoutent, sauf celles que la synthèse
    range ailleurs (TCN, alias déclaré) : le lien d'une ligne rend son total.
    La clé large n'est pas indexée, d'où sa résolution en verbatims plutôt
    qu'une expression SQL.
    """
    if is_tcn(club):
        return set(counter_scope.tcn_club_labels())
    targets = club_alias_repository.aliases_for_canonical(db, club) | {normalize_club(club)}
    key = broad_club_key(club)
    if not key:
        return targets
    aliased_labels = club_alias_repository.canonical_map(db)
    labels = db.scalars(
        select(Participation.club).where(Participation.course_id == course_id).distinct()
    )
    for label in labels:
        normalized = normalize_club(label)
        if broad_club_key(label) == key and not is_tcn(label) and normalized not in aliased_labels:
            targets.add(normalized)
    return targets


def list_page_for_course(
    db: Session,
    course_id: int,
    *,
    page: int = 1,
    page_size: int | None = 20,
    q: str | None = None,
    club_only: bool = False,
    club: str | None = None,
    category: str | None = None,
    gender: Literal["M", "F"] | None = None,
    official_gender_order: bool = False,
) -> tuple[list[Participation], int]:
    """Tranche ordonnée du classement d'une épreuve, et total de la sélection.

    `page_size=None` rend tout le classement en une page (`page_size=all` côté
    API). Le total porte sur la sélection — recherche, portée club, club et
    catégorie comprises —, pas sur l'épreuve : les décomptes d'épreuve vivent
    dans la synthèse.

    `category` filtre en **égalité exacte** (#486) : les valeurs proposées à
    l'écran sont littéralement les chaînes stockées, puisqu'elles viennent
    d'un `Counter` sur cette colonne. `club`, lui, compare des formes
    **normalisées** depuis #635 (`_club_filter_targets`) : un alias déclaré
    dans `club_aliases`, ou — pour le TCN — le registre séparé
    `counter_scope.tcn_club_labels`, élargit la comparaison au-delà de la
    valeur brute demandée. Additif : un libellé sans alias déclaré retombe sur
    sa seule forme normalisée, donc un « BLAIN TRIATHLON JEUNES » stocké ne
    se fait toujours pas ramasser par un filtre « BLAIN TRIATHLON » tant
    qu'aucun alias ne les relie explicitement — le défaut que le lot #485
    avait corrigé reste corrigé.

    `club` n'a rien à voir avec `club_only`, qui porte la sémantique **TCN**
    arbitrée par `app/core/club.py` (dépositaire unique, #76). Les deux se
    cumulent, et leur intersection peut légitimement être vide.

    Exclut les résultats en attente de validation (#270, FR-021) : c'est le
    classement publié d'une épreuve. Ses lignes en attente se lisent à part,
    par `list_pending_for_course` (#1273).
    """
    query = _course_rows(
        db, course_id, q=q, club_only=club_only, club=club, category=category, gender=gender
    ).filter(validated_clause(Participation.is_pending_validation))
    total = query.count()
    if gender:
        # La population classée d'abord, dans l'ordre de `gender_places`.
        query = query.order_by(case((_GENDER_RANKED, 0), else_=1))
        if official_gender_order:
            # Nul hors population : les lignes suivantes gardent l'ordre actuel.
            query = query.order_by(case((_GENDER_RANKED, Participation.rank_gender), else_=None))
    query = query.order_by(*_display_order())
    if page_size is not None:
        query = query.offset((page - 1) * page_size).limit(page_size)
    return query.all(), total


#: Plafond des lignes en attente rendues par épreuve (#1273). `POST /participations`
#: n'est gardé que par le mot de passe du site, et la liste repart à chaque page
#: du classement : sans borne, des saisies répétées gonfleraient chaque réponse.
PENDING_ROWS_CAP = 50


def _youth_pending_ids(db: Session) -> list[int]:
    """Résultats en attente d'une épreuve ou d'une catégorie jeune (#881, RGPD).

    `core.youth.is_youth` est une règle Python (mots, tranches d'âge, années de
    naissance) sans équivalent SQL : on l'applique ici à la file d'attente,
    petite par nature (celle que la page bénévoles charge en entier), pour en
    tirer des identifiants à exclure en SQL. L'import et la saisie manuelle
    (#1280) écartent désormais ces lignes : le filtre sert au stock déjà en base.
    """
    rows = (
        db.query(Participation.id, Participation.category, Course.name, Course.event_date)
        .join(Course, Participation.course_id == Course.id)
        .filter(awaiting_validation_clause(Participation.is_pending_validation, Participation.is_rejected))
    )
    return [
        participation_id
        for participation_id, category, name, event_date in rows
        if is_youth(name, category, event_year=event_date.year if event_date else None)
    ]


def _shown_awaiting(db: Session):
    """Lignes en attente **affichables** (#1273) : non refusées, hors jeunes."""
    clause = awaiting_validation_clause(Participation.is_pending_validation, Participation.is_rejected)
    youth = _youth_pending_ids(db)
    return and_(clause, Participation.id.not_in(youth)) if youth else clause


def list_pending_for_course(
    db: Session,
    course_id: int,
    *,
    q: str | None = None,
    club_only: bool = False,
    club: str | None = None,
    category: str | None = None,
    gender: Literal["M", "F"] | None = None,
) -> list[Participation]:
    """Les résultats en attente non refusés d'une épreuve, à afficher (#1273).

    Mêmes filtres que `list_page_for_course` : une recherche trouve ou masque
    une ligne en attente comme une ligne validée. Triés par nom et non par
    `_display_order` : un rang déclaré n'est ni affiché ni comparé tant que
    la ligne n'est pas validée. Ni paginés ni comptés : ces lignes n'entrent
    dans aucun total (FR-006), elles s'ajoutent en fin de classement.
    Plafonnés à `PENDING_ROWS_CAP`, catégories et épreuves jeunes exclues.
    """
    return (
        _course_rows(db, course_id, q=q, club_only=club_only, club=club, category=category, gender=gender)
        .filter(_shown_awaiting(db))
        .order_by(func.lower(Athlete.nom), func.lower(Athlete.prenom), Participation.id)
        .limit(PENDING_ROWS_CAP)
        .all()
    )


def _course_rows(db: Session, course_id: int, *, q, club_only, club, category, gender=None):
    """Lignes d'une épreuve aux filtres du classement, **sans** clause de validation :
    chaque appelant pose la sienne."""
    query = (
        db.query(Participation)
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .options(
            # `contains_eager` et non `joinedload` : la jointure sur `Athlete`
            # existe déjà (l'ordre et la recherche en dépendent), un `joinedload`
            # en ajouterait une seconde vers la même table. `Course`, lui, n'a
            # pas de jointure préexistante — `joinedload` classique, chaîné avec
            # `selectinload` pour ses sources (#350) : sans lui, `Course.provider`
            # et `.source_url`, lus à la sérialisation, lazy-loadaient
            # `course_sources` par course distincte de la page.
            contains_eager(Participation.athlete),
            joinedload(Participation.course).selectinload(Course.sources),
        )
        .filter(Participation.course_id == course_id)
    )
    if club_only:
        query = query.filter(Participation.counts_for_tcn.is_(True))
    if club:
        query = query.filter(_normalize_sql(Participation.club).in_(_club_filter_targets(db, club, course_id)))
    if category:
        query = query.filter(Participation.category == category)
    if gender:
        query = query.filter(Athlete.gender == gender)
    term = (q or "").strip()
    if term:
        query = query.filter(name_filter(term, also=_relay_name_matches))
    return query


def _relay_name_matches(pattern: str) -> list:
    """Un relais attribué se trouve par ce que sa ligne affiche (#894) : le nom
    d'équipe et chacun de ses équipiers, pas seulement le porteur."""
    teammate = aliased(Athlete)
    return [
        unaccent_like(Participation.team_name, pattern),
        exists().where(
            ParticipationTeammate.participation_id == Participation.id,
            ParticipationTeammate.athlete_id == teammate.id,
            or_(unaccent_like(teammate.nom, pattern), unaccent_like(teammate.prenom, pattern)),
        ),
    ]


def search_team_results(db: Session, *, term: str, exclude_athlete_id: int, limit: int = 10) -> list[Participation]:
    """Relais validés qu'un adhérent peut demander à rejoindre (#1739), trouvés
    par le nom d'équipe ou le nom de la fiche d'équipe qui les porte.

    Mot à mot, comme `name_filter` : « mollets d acier » trouve « LES MOLLETS
    D'ACIER ». Les relais découpés sur des fiches de personnes sans composition
    sont exclus, chacun y a déjà sa ligne.
    """
    words = deaccent(term).split()
    if not words:
        return []
    # Anonymised fiches ("Anonyme ...", cf. opposition_service.is_anonymous) never carry a claimable team.
    anonymised = and_(func.trim(Athlete.prenom) == "", Athlete.nom.startswith("Anonyme "))
    team_record = and_(func.trim(Athlete.prenom) == "", func.trim(Athlete.nom) != "")
    links = ParticipationTeammate.participation_id == Participation.id
    matches = []
    for word in words:
        pattern = f"%{escape_like(word).lower()}%"
        matches.append(or_(
            unaccent_like(Participation.team_name, pattern),
            and_(team_record, unaccent_like(Athlete.nom, pattern)),
        ))
    query = (
        select(Participation)
        .join(Participation.course)
        .join(Participation.athlete)
        .options(contains_eager(Participation.course), contains_eager(Participation.athlete))
        .where(
            or_(Participation.is_relay.is_(True), Course.is_relay.is_(True)),
            validated_clause(Participation.is_pending_validation),
            Participation.athlete_id != exclude_athlete_id,
            ~anonymised,
            ~exists().where(links, ParticipationTeammate.athlete_id == exclude_athlete_id),
            or_(team_record, exists().where(links)),
            # A full relay cannot take one more teammate: set_teammates would refuse the claim.
            select(func.count()).where(links).scalar_subquery() < MAX_RELAY_TEAMMATES,
            *matches,
        )
        .order_by(Course.event_date.desc().nullslast(), Participation.id.desc())
        .limit(limit)
    )
    return list(db.scalars(query))


def summary_rows_for_course(db: Session, course_id: int) -> list[tuple]:
    """Colonnes nécessaires à la synthèse d'une épreuve, en **une** requête.

    Rend des tuples, jamais des `Participation` : hydrater le modèle et joindre
    l'athlète est précisément le coût que la pagination supprime (#163).

    L'ordre **compte**, malgré l'agrégation : les clés de `split_keys` hors
    gabarit de sport (libellés de la source) gardent leur ordre d'apparition
    (#880), et le contrat de la route en fait l'ordre des colonnes du tableau.
    Sans `ORDER BY`, l'ordre du tas PostgreSQL n'est pas stable (UPDATE,
    VACUUM) et ces colonnes pourraient se réordonner entre deux pages.

    `splits` est de loin la plus lourde des six colonnes, et la seule chargée
    pour une raison indirecte : en déduire les clés de colonnes du tableau.
    Aucun des deux moteurs n'offre d'extraction portable des clés d'un objet
    JSON, donc on lit la colonne.

    Exclut les résultats en attente de validation (#270, FR-021) : la synthèse
    ne doit pas compter un résultat que le classement paginé n'affiche pas.

    La septième colonne est le verdict stocké du club (#1206).
    """
    return (
        db.query(
            Participation.status,
            Participation.club,
            Participation.category,
            Participation.total_time,
            Participation.splits,
            Athlete.gender,
            Participation.counts_for_tcn,
        )
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .filter(Participation.course_id == course_id)
        .filter(validated_clause(Participation.is_pending_validation))
        .order_by(Participation.id)
        .all()
    )


# ── Stats agrégées (issue #580) ──────────────────────────────────────────────
#
# `for_stats` chargeait les participations entières (avec `course`/`athlete`
# joints) pour que `stats_service.get_stats` fasse en Python ce que cinq
# `GROUP BY` triviaux, un `ORDER BY … LIMIT 20` et un balayage de tuples
# réduits font en SQL — mesuré à 724 ms contre 8 ms pour les mêmes compteurs en
# SQL agrégé, sur 31 280 participations (#580). Les cinq fonctions ci-dessous
# la remplacent, chacune sur le patron d'une des quatre pistes de l'issue.
# `for_stats` n'a plus d'appelant et a été supprimée.


def _gender_clause(gender: str):
    """Participations of athletes of that sex, without depending on any join."""
    return Participation.athlete_id.in_(select(Athlete.id).where(Athlete.gender == gender))


def _stats_filters(
    q,
    *,
    club_only: bool,
    seasons: list[int] | None,
    federal_only: bool,
    dates: tuple[date, date] | None = None,
    gender: str | None = None,
):
    """Filtres communs à toutes les stats agrégées, `Course` déjà joint.

    Toujours après `validated_clause` (#270, FR-021) et `Course` déjà présent
    dans `q` — appliqué par chaque appelante selon qu'elle a ou non déjà besoin
    de la jointure pour ses propres colonnes.
    """
    if club_only:
        q = q.filter(Participation.counts_for_tcn.is_(True))
    if seasons:
        q = q.filter(season_clause(seasons))
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    if dates:
        q = q.filter(Course.event_date >= dates[0], Course.event_date <= dates[1])
    if gender:
        q = q.filter(_gender_clause(gender))
    return q


def stats_totals(
    db: Session,
    *,
    club_only: bool = False,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    gender: str | None = None,
    dates: tuple[date, date] | None = None,
) -> tuple[int, int, int]:
    """`(total, athlètes distincts, épreuves distinctes)` en une requête agrégée.

    Chaque équipier d'un relais attribué (#894) compte comme un athlète, d'où
    les `DISTINCT` sur les deux autres comptes, la jointure dupliquant la ligne
    par équipier. Même définition que `credits()`, sans la joindre : PostgreSQL
    ne restreint pas cette union aux lignes filtrées et parcourt toute la table
    (#1999).
    """
    athlete_id = func.coalesce(ParticipationTeammate.athlete_id, Participation.athlete_id)
    q = (
        db.query(
            func.count(func.distinct(Participation.id)),
            func.count(func.distinct(athlete_id)),
            func.count(func.distinct(Participation.course_id)),
        )
        .select_from(Participation)
        .outerjoin(ParticipationTeammate, ParticipationTeammate.participation_id == Participation.id)
        .filter(validated_clause(Participation.is_pending_validation))
    )
    if seasons or federal_only or dates:
        q = q.join(Course, Participation.course_id == Course.id)
    q = _stats_filters(
        q, club_only=club_only, seasons=seasons, federal_only=federal_only, dates=dates, gender=gender
    )
    total, athletes, events = q.one()
    return int(total or 0), int(athletes or 0), int(events or 0)


def stats_by_type(
    db: Session,
    *,
    club_only: bool = False,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    gender: str | None = None,
) -> list[tuple[str, int]]:
    """Nombre de participations par `event_type`, un `GROUP BY`.

    Un `event_type` vide ou absent n'entre pas dans la répartition, comme
    l'ancien repli Python (`if course and course.event_type`).  Ordre
    secondaire alphabétique pour départager les égalités de compte de façon
    déterministe : `stats_service.get_stats` trie ensuite par compte
    décroissant, ce que `sorted` (stable) préserve pour les non-égalités.
    """
    q = (
        db.query(Course.event_type, func.count(Participation.id))
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Course.event_type.isnot(None), Course.event_type != "")
    )
    q = _stats_filters(q, club_only=club_only, seasons=seasons, federal_only=federal_only, gender=gender)
    return q.group_by(Course.event_type).order_by(Course.event_type).all()


def stats_by_month_rows(
    db: Session,
    *,
    club_only: bool = False,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    gender: str | None = None,
) -> list[tuple]:
    """Une ligne par épreuve datée : `(event_date, nombre de participations)`.

    Même patron que `distinct_seasons` : l'extraction du mois (`YYYY-MM`) n'a
    pas d'expression SQL portable SQLite/PostgreSQL, donc `stats_service`
    replie ce jeu **agrégé** (une ligne par épreuve, pas par participation) en
    Python. Un `event_date` absent n'entre pas dans la répartition, comme
    l'ancien repli Python (`if course and course.event_date`).
    """
    q = (
        db.query(Course.event_date, func.count(Participation.id))
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Course.event_date.isnot(None))
    )
    q = _stats_filters(q, club_only=club_only, seasons=seasons, federal_only=federal_only, gender=gender)
    return q.group_by(Course.id, Course.event_date).all()


def stats_recent_rows(
    db: Session,
    *,
    club_only: bool = False,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    gender: str | None = None,
    limit: int = 20,
) -> list[tuple]:
    """Les `limit` participations les plus récentes, triées et bornées en SQL.

    Rend des tuples (`id`, nom, prénom, club, nom d'épreuve, type, date,
    temps, `created_at`) — les seules colonnes que rend le tableau de bord —
    et non des `Participation` : trier 31 280 objets en mémoire pour en garder
    20 est exactement le coût que #580 supprime. Départage à compte égal (rare
    en pratique, `created_at` portant les microsecondes) par `id` décroissant,
    pour un ordre déterministe qu'un `ORDER BY` sur la seule date ne garantit
    pas d'un moteur à l'autre.
    """
    q = (
        db.query(
            Participation.id,
            Athlete.nom,
            Athlete.prenom,
            Participation.club,
            Course.name,
            Course.event_type,
            Course.event_date,
            Participation.total_time,
            Participation.created_at,
        )
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Participation.created_at.isnot(None))
    )
    q = _stats_filters(q, club_only=club_only, seasons=seasons, federal_only=federal_only, gender=gender)
    return (
        q.order_by(Participation.created_at.desc(), Participation.id.desc())
        .limit(limit)
        .all()
    )


def stats_rank_rows(
    db: Session,
    *,
    club_only: bool = False,
    seasons: list[int] | None = None,
    federal_only: bool = False,
    gender: str | None = None,
    dates: tuple[date, date] | None = None,
) -> list[tuple]:
    """`(rank_overall, rank_category, rank_gender, gender)` — un balayage réduit.

    Alimente `stats_service._rank_counters`, qui fait les douze compteurs en
    une passe Python sur ces tuples plutôt que sur des `Participation`
    entières avec leur `course`/`athlete` joints (#580) — le patron déjà suivi
    par `summary_rows_for_course`.
    """
    q = (
        db.query(
            Participation.rank_overall,
            Participation.rank_category,
            Participation.rank_gender,
            Athlete.gender,
        )
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .filter(validated_clause(Participation.is_pending_validation))
    )
    if seasons or federal_only or dates:
        q = q.join(Course, Participation.course_id == Course.id)
    q = _stats_filters(
        q, club_only=club_only, seasons=seasons, federal_only=federal_only, dates=dates, gender=gender
    )
    return q.all()


def club_outing_rank_rows(
    db: Session,
    *,
    seasons: list[int],
    federal_only: bool,
    dates: tuple[date, date],
) -> list[tuple]:
    """`(course_id, nom, type, rank_overall, rank_category, rank_gender, gender)`
    des résultats TCN validés de la fenêtre, une ligne par participation (#1660)."""
    q = (
        db.query(
            Course.id, Course.name, Course.event_type,
            Participation.rank_overall, Participation.rank_category,
            Participation.rank_gender, Athlete.gender,
        )
        .select_from(Participation)
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
    )
    return _stats_filters(
        q, club_only=True, seasons=seasons, federal_only=federal_only, dates=dates
    ).all()


def latest_club_event_date(db: Session, *, seasons: list[int], federal_only: bool = False) -> date | None:
    """Date de la dernière épreuve des `seasons` portant un résultat TCN validé (#1619)."""
    q = (
        db.query(func.max(Course.event_date))
        .select_from(Participation)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
    )
    q = _stats_filters(q, club_only=True, seasons=seasons, federal_only=federal_only)
    return q.scalar()


def weekend_digest_rows(db: Session, course_ids: list[int]):
    """Résultats TCN validés des épreuves données, colonnes utiles seulement (#1363)."""
    if not course_ids:
        return []
    return (
        db.query(
            Participation.id,
            Participation.course_id,
            Participation.status,
            Participation.rank_overall,
            Participation.rank_gender,
            Participation.rank_category,
            Participation.category,
            Athlete.prenom,
            Athlete.nom,
            Athlete.gender,
            Athlete.birth_date,
        )
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .filter(Participation.course_id.in_(course_ids))
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Participation.counts_for_tcn.is_(True))
        .all()
    )


def club_podiums(
    db: Session, *, federal_only: bool = False, seasons: list[int] | None = None, gender: str | None = None
):
    """Participations podium du club (rang ≤3 sur au moins une portée), #581.

    Colonnes utiles seulement — jamais l'entité `Participation` complète
    (même logique que `summary_rows_for_course`). Pas de tri ni de plafond
    ici : la ventilation par mode de rang et le tri se font en Python, côté
    `app.services.club_service` — `PodiumsList` promet la liste complète.
    `Athlete.gender` est inclus pour permettre au service de restreindre le
    bucket "gender" aux F/M, en miroir de `stats_service._rank_counters`.
    """
    q = (
        db.query(
            Participation.id,
            Participation.rank_overall,
            Participation.rank_gender,
            Participation.rank_category,
            Participation.total_time,
            Athlete.id,
            Athlete.prenom,
            Athlete.nom,
            Course.name,
            Course.event_type,
            # Relais du résultat **ou** de l'épreuve : une épreuve mixte (TimePulse)
            # porte des relais que seul le résultat signale.
            or_(Participation.is_relay.is_(True), Course.is_relay.is_(True)),
            Course.event_date,
            Athlete.gender,
        )
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Participation.counts_for_tcn.is_(True))
        .filter(
            or_(
                Participation.rank_overall.between(1, 3),
                Participation.rank_gender.between(1, 3),
                Participation.rank_category.between(1, 3),
            )
        )
    )
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    if seasons:
        q = q.filter(season_clause(seasons))
    if gender:
        q = q.filter(_gender_clause(gender))
    return q.all()


#: Tailles normalisées d'un format, de la plus courte à la plus longue (#1588).
SIZES = ("xs", "s", "m", "l", "xl")
#: Les seuls formats où deux temps se comparent : une taille normalisée.
SIZED_EVENT_TYPES = sorted(t for t in CANONICAL_TYPES if t.rsplit("-", 1)[-1] in SIZES)


def club_best_time_rows(db: Session, *, season: int | None = None, federal_only: bool = False):
    """Candidats au meilleur temps du club (#1588), colonnes seules.

    Mêmes exclusions que `performanceExclusion` (front, #1361) : en attente,
    relais, épreuve non fiable (inconnue compte), non classé. Le choix du plus
    rapide se fait côté service : `total_time` est une chaîne.
    """
    q = (
        db.query(
            Participation.id.label("participation_id"),
            Participation.total_time,
            Athlete.id.label("athlete_id"),
            Athlete.prenom,
            Athlete.nom,
            Athlete.gender,
            Course.id.label("course_id"),
            Course.name.label("event_name"),
            Course.event_type,
            Course.event_date,
        )
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Participation.counts_for_tcn.is_(True))
        .filter(Participation.is_relay.is_(False), func.coalesce(Course.is_relay, False).is_(False))
        .filter(func.coalesce(Course.is_reliable, True).is_(True))
        .filter(
            func.upper(func.coalesce(Participation.status, "")).notin_(
                (STATUS_DNF, STATUS_DNS, STATUS_DSQ)
            )
        )
        .filter(Course.event_type.in_(SIZED_EVENT_TYPES))
        .filter(Athlete.gender.in_(GENDERS))
    )
    if season is not None:
        q = q.filter(Course.event_date.between(*season_bounds(season)))
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    return q.all()


def club_split_rows(db: Session, *, event_type: str, federal_only: bool = False, seasons: list[int] | None = None):
    """`(id, course_id, total_time, splits, Course)` des résultats du club d'un format (#1699).

    Mêmes exclusions de ligne que `club_best_time_rows`. La fiabilité du fournisseur
    (`Course.provider` n'a pas d'expression SQL) se juge côté service, sur l'épreuve.
    """
    q = (
        db.query(
            Participation.id, Participation.course_id, Participation.total_time, Participation.splits, Course
        )
        .join(Course, Participation.course_id == Course.id)
        .options(selectinload(Course.sources))
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Participation.counts_for_tcn.is_(True))
        .filter(Participation.is_relay.is_(False), func.coalesce(Course.is_relay, False).is_(False))
        .filter(Participation.status == STATUS_FINISHER)
        .filter(Participation.splits.isnot(None))
        .filter(Course.event_type == event_type)
    )
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    if seasons:
        q = q.filter(season_clause(seasons))
    return q.all()


def teammate_rows(db: Session, *, athlete_id: int, federal_only: bool = False, seasons: list[int] | None = None):
    """`(id, prenom, nom, épreuves en commun)` des membres du club passés sur mes épreuves (#1701).

    Mêmes exclusions de ligne que `club_split_rows`, appliquées aux deux côtés de l'appariement.
    """
    mine = aliased(Participation)
    q = (
        db.query(Athlete.id, Athlete.prenom, Athlete.nom, func.count(func.distinct(Participation.course_id)))
        .select_from(Participation)
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .join(mine, and_(mine.course_id == Participation.course_id, mine.athlete_id == athlete_id))
        .join(Course, Participation.course_id == Course.id)
        .filter(Participation.athlete_id != athlete_id)
    )
    for row in (Participation, mine):
        q = q.filter(
            validated_clause(row.is_pending_validation),
            row.counts_for_tcn.is_(True),
            row.is_relay.is_(False),
            row.status == STATUS_FINISHER,
        )
    q = q.filter(func.coalesce(Course.is_relay, False).is_(False))
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    if seasons:
        q = q.filter(season_clause(seasons))
    return q.group_by(Athlete.id, Athlete.prenom, Athlete.nom).all()


def course_split_gap_rows(db: Session, course_ids: list[int]):
    """Colonnes (course, total, splits) de toutes les lignes validées avec splits de ces épreuves.

    Sert de population à la médiane d'écart d'une épreuve (#1699), club ou non.
    """
    if not course_ids:
        return []
    return (
        db.query(Participation.course_id, Participation.total_time, Participation.splits)
        .filter(Participation.course_id.in_(course_ids))
        .filter(validated_clause(Participation.is_pending_validation))
        .filter(Participation.is_relay.is_(False))
        .filter(Participation.splits.isnot(None))
        .all()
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


def distinct_seasons(
    db: Session, *, club_only: bool = False, federal_only: bool = False
) -> list[dict]:
    """Saisons présentes (≥ 1 participation sur une épreuve datée), repliées en Python.

    Repli Python plutôt que SQL pour rester portable SQLite/Postgres sans
    fonctions de date spécifiques. Volume de données modeste.

    `validated_clause` exclut systématiquement les résultats en attente de
    validation (#270, #562) : sans elle, une saison entière pouvait n'exister
    dans le sélecteur que par une saisie jamais vérifiée.
    """
    q = (
        db.query(
            Course.event_date.label("event_date"),
            func.count(Participation.id).label("part_count"),
        )
        .join(Participation, Participation.course_id == Course.id)
        .filter(Course.event_date.isnot(None))
        .filter(validated_clause(Participation.is_pending_validation))
    )
    if club_only:
        q = q.filter(Participation.counts_for_tcn.is_(True))
    if federal_only:
        q = q.filter(federal_clause(Course.event_type))
    rows = q.group_by(Course.id, Course.event_date).all()

    agg: dict[int, dict] = {}
    for event_date, part_count in rows:
        year = season_of(event_date)
        entry = agg.setdefault(
            year, {"start_year": year, "event_count": 0, "participation_count": 0}
        )
        entry["event_count"] += 1
        entry["participation_count"] += int(part_count or 0)
    return list(agg.values())


def club_label_counts(db: Session, *, like: str | None = None) -> list[tuple[str, int]]:
    """Libellés de club distincts et leur nombre de participations, décroissant.

    Alimente `python -m app.cli club-labels`. Les libellés vides sont écartés :
    ils ne disent rien de l'appartenance à un club.
    """
    q = db.query(Participation.club, func.count(Participation.id)).filter(
        Participation.club.isnot(None), Participation.club != ""
    )
    if like:
        q = q.filter(Participation.club.ilike(f"%{like}%"))
    rows = q.group_by(Participation.club).all()
    return sorted(((club, int(count)) for club, count in rows), key=lambda r: (-r[1], r[0]))


def has_untimed(
    db: Session, course_id: int, *, placeholder_times: Iterable[str], finishers_only: bool
) -> bool:
    """Vrai si une participation de l'épreuve n'a pas de temps final (#913).

    Un temps de `placeholder_times` vaut temps absent. `finishers_only` borne la
    recherche aux finishers : un non-finisher n'a jamais de temps final.
    """
    query = db.query(Participation.id).filter(
        Participation.course_id == course_id,
        or_(
            Participation.total_time.is_(None),
            Participation.total_time.in_(sorted(placeholder_times)),
        ),
    )
    if finishers_only:
        query = query.filter(Participation.status == STATUS_FINISHER)
    return query.first() is not None


# ── Fusion de deux fiches (#908) ─────────────────────────────────────────────


def course_ids_carried_by(db: Session, athlete_id: int) -> set[int]:
    """Les épreuves où ce coureur a un résultat, en direct ou comme équipier."""
    return set(db.scalars(select(Participation.course_id).where(carried_by(athlete_id)).distinct()))


def count_carried(db: Session, athlete_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Participation).where(Participation.athlete_id == athlete_id))


def count_teammate_links(db: Session, athlete_id: int) -> int:
    return db.scalar(
        select(func.count()).select_from(ParticipationTeammate).where(ParticipationTeammate.athlete_id == athlete_id)
    )


def share_an_individual_course(db: Session, first_id: int, second_id: int) -> bool:
    """Les deux coureurs ont-ils chacun un résultat sur une même épreuve individuelle ?
    Deux dossards d'une course individuelle sont deux personnes (#967)."""
    shared = (
        select(Participation.course_id)
        .join(Course, Course.id == Participation.course_id)
        .where(
            Participation.athlete_id.in_([first_id, second_id]),
            Course.is_relay.is_(False),
            Participation.is_relay.is_(False),
        )
        .group_by(Participation.course_id)
        .having(func.count(func.distinct(Participation.athlete_id)) == 2)
    )
    return db.scalar(select(exists(shared))) is True


def share_a_participation(db: Session, first_id: int, second_id: int) -> bool:
    """Les deux coureurs figurent-ils sur un même résultat (porteur ou équipier) ?"""
    members = (
        select(Participation.id.label("participation_id"), Participation.athlete_id.label("athlete_id"))
        .union_all(select(ParticipationTeammate.participation_id, ParticipationTeammate.athlete_id))
        .subquery()
    )
    shared = (
        select(members.c.participation_id)
        .where(members.c.athlete_id.in_([first_id, second_id]))
        .group_by(members.c.participation_id)
        .having(func.count(func.distinct(members.c.athlete_id)) == 2)
    )
    return db.scalar(select(exists(shared))) is True


def repoint_athlete(db: Session, *, from_athlete_id: int, to_athlete_id: int) -> tuple[int, int]:
    """Repointe les résultats portés et les liens d'équipier ; rend les deux comptes."""
    carried = db.execute(
        sql_update(Participation).where(Participation.athlete_id == from_athlete_id).values(athlete_id=to_athlete_id)
    ).rowcount
    teammates = db.execute(
        sql_update(ParticipationTeammate)
        .where(ParticipationTeammate.athlete_id == from_athlete_id)
        .values(athlete_id=to_athlete_id)
    ).rowcount
    return carried, teammates


def retarget_source_key(db: Session, *, athlete_id: int, old_key: str | None, new_key: str) -> int:
    """La clé source des résultats d'une fiche renormalisée suit son nouveau découpage
    (#906) : le rescrape sans dossard, qui découpe désormais « NOM, Prénom »
    correctement, ne les retrouverait plus sous l'ancienne clé."""
    clause = Participation.source_identity_key.is_(None) if old_key is None else (
        Participation.source_identity_key == old_key
    )
    return db.execute(
        sql_update(Participation)
        .where(Participation.athlete_id == athlete_id, clause)
        .values(source_identity_key=new_key)
    ).rowcount


def list_carried_by(db: Session, athlete_id: int) -> list[Participation]:
    """Les résultats dont l'athlète est le porteur (`athlete_id`), hors liaisons d'équipier."""
    return db.query(Participation).filter(Participation.athlete_id == athlete_id).all()


def teammate_links_of(db: Session, athlete_id: int) -> list[ParticipationTeammate]:
    return db.query(ParticipationTeammate).filter(ParticipationTeammate.athlete_id == athlete_id).all()


def replace_teammate(db: Session, *, participation_id: int, old_athlete_id: int, new_athlete_id: int) -> None:
    """Remplace un équipier à sa position. `athlete_id` est dans la clé primaire : mise à jour SQL."""
    db.query(ParticipationTeammate).filter(
        ParticipationTeammate.participation_id == participation_id,
        ParticipationTeammate.athlete_id == old_athlete_id,
    ).update({ParticipationTeammate.athlete_id: new_athlete_id}, synchronize_session=False)
    db.flush()


def athlete_season_times(db: Session, athlete_id: int, season: int, event_type: str) -> list[str]:
    """Temps totaux candidats au meilleur temps d'une fiche, une saison et un
    format (#1373). Mêmes exclusions que `club_best_time_rows` : en attente,
    relais, épreuve non fiable, non classé. Le plus rapide se choisit côté service."""
    return list(db.scalars(
        select(Participation.total_time)
        .join(Course, Participation.course_id == Course.id)
        .where(
            Participation.athlete_id == athlete_id,
            validated_clause(Participation.is_pending_validation),
            Participation.is_relay.is_(False),
            func.coalesce(Course.is_relay, False).is_(False),
            func.coalesce(Course.is_reliable, True).is_(True),
            func.upper(func.coalesce(Participation.status, "")).notin_((STATUS_DNF, STATUS_DNS, STATUS_DSQ)),
            Course.event_type == event_type,
            Course.event_date.between(*season_bounds(season)),
            Participation.total_time.is_not(None),
        )
    ))


def athlete_race_results(
    db: Session, athlete_id: int, *, course_id: int | None, event_date: date | None, event_type: str | None
) -> list:
    """Arrivées validées d'une fiche sur une épreuve cible (#1694), portées ou en
    équipier (#1893) : `total_time` (parfois vide), `is_relay` et `is_reliable`, qui
    disent si le temps se compare. L'épreuve se désigne par `course_id`, sinon par sa
    date (et son format s'il est fixé)."""
    query = (
        select(
            Participation.total_time,
            or_(
                Participation.is_relay,
                func.coalesce(Course.is_relay, False),
                Participation.athlete_id != athlete_id,
            ).label("is_relay"),
            func.coalesce(Course.is_reliable, True).label("is_reliable"),
        )
        .join(Course, Participation.course_id == Course.id)
        .where(
            carried_by(athlete_id),
            validated_clause(Participation.is_pending_validation),
            func.upper(func.coalesce(Participation.status, "")).notin_((STATUS_DNF, STATUS_DNS, STATUS_DSQ)),
        )
    )
    if course_id is not None:
        query = query.where(Participation.course_id == course_id)
    else:
        query = query.where(Course.event_date == event_date)
        if event_type is not None:
            query = query.where(Course.event_type == event_type)
    return list(db.execute(query))


def athlete_season_count(db: Session, athlete_id: int, season: int, event_type: str | None) -> int:
    """Épreuves courues par une fiche sur une saison, relais compris (`carried_by`,
    #1373) : résultats validés, hors non-partants (un abandon ou une
    disqualification a bien été couru)."""
    query = (
        select(func.count(Participation.id))
        .join(Course, Participation.course_id == Course.id)
        .where(
            carried_by(athlete_id),
            validated_clause(Participation.is_pending_validation),
            func.upper(func.coalesce(Participation.status, "")) != STATUS_DNS,
            Course.event_date.between(*season_bounds(season)),
        )
    )
    if event_type is not None:
        query = query.where(Course.event_type == event_type)
    return db.scalar(query) or 0

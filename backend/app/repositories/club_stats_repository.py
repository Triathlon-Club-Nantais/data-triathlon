"""Lectures du club : statistiques agrégées, podiums, temps et coéquipiers."""
from datetime import date

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import (
    Session,
    aliased,
    selectinload,
)

from app.core.discipline import federal_clause
from app.core.gender import GENDERS
from app.core.season import season_bounds
from app.core.validation import validated_clause
from app.models.athlete import Athlete
from app.models.course import Course
from app.models.participation import Participation, ParticipationTeammate
from app.repositories.participation_repository import _gender_clause, season_clause
from app.scrapers.base import STATUS_DNF, STATUS_DNS, STATUS_DSQ, STATUS_FINISHER
from app.scrapers.classify import CANONICAL_TYPES

# ── Stats agrégées (issue #580) ──────────────────────────────────────────────
#
# `for_stats` chargeait les participations entières (avec `course`/`athlete`
# joints) pour que `stats_service.get_stats` fasse en Python ce que cinq
# `GROUP BY` triviaux, un `ORDER BY … LIMIT 20` et un balayage de tuples
# réduits font en SQL — mesuré à 724 ms contre 8 ms pour les mêmes compteurs en
# SQL agrégé, sur 31 280 participations (#580). Les cinq fonctions ci-dessous
# la remplacent, chacune sur le patron d'une des quatre pistes de l'issue.
# `for_stats` n'a plus d'appelant et a été supprimée.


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
            Participation.athlete_id,
            Participation.is_relay,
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


def age_signals(db: Session, participation_ids: list[int]) -> dict[int, tuple]:
    """`{id: (catégorie, date de naissance du titulaire)}` de ces résultats (#1954)."""
    if not participation_ids:
        return {}
    rows = (
        db.query(Participation.id, Participation.category, Athlete.birth_date)
        .join(Athlete, Participation.athlete_id == Athlete.id)
        .filter(Participation.id.in_(participation_ids))
    )
    return {participation_id: (category, born) for participation_id, category, born in rows}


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


def club_best_time_rows(
    db: Session, *, season: int | None = None, federal_only: bool = False, with_splits: bool = False
):
    """Candidats au meilleur temps du club (#1588), colonnes seules.

    Mêmes exclusions que `performanceExclusion` (front, #1361) : en attente,
    relais, épreuve non fiable (inconnue compte), non classé ; et, comme
    `bestTimes`, épreuve classée au nombre de tours. Le choix du plus rapide se
    fait côté service : `total_time` est une chaîne.

    `with_splits` ajoute la colonne `splits` et ne garde que les triathlons qui en
    portent : le seul sport dont chaque taille fixe ses trois distances (#1960).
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
        .filter(Course.ranked_by_laps.is_(False))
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
    if with_splits:
        q = q.add_columns(Participation.splits).filter(
            Participation.splits.isnot(None), Course.event_type.in_([f"triathlon-{size}" for size in SIZES])
        )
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


def courses_with_sources(db: Session, course_ids: list[int]) -> list[Course]:
    """Épreuves et leurs sources, pour juger de la fiabilité du fournisseur."""
    return db.query(Course).options(selectinload(Course.sources)).filter(Course.id.in_(course_ids)).all()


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

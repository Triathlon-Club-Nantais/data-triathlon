"""Accès données des licenciés du club par saison (#1202)."""
from sqlalchemy import and_, case, delete, func, literal, or_, select, union_all, update
from sqlalchemy.orm import Session, aliased

from app.core.discipline import federal_clause
from app.core.season import season_bounds
from app.core.validation import validated_clause
from app.models.athlete import Athlete
from app.models.club_member import LINK_AMBIGUOUS, LINK_UNLINKED, LINKED, ClubMember
from app.models.course import Course
from app.models.participation import Participation, ParticipationTeammate


def list_season(db: Session, season: int) -> list[ClubMember]:
    return list(db.scalars(
        select(ClubMember).where(ClubMember.season == season).order_by(ClubMember.nom, ClubMember.prenom)
    ))


def seasons(db: Session) -> list[int]:
    return list(db.scalars(select(ClubMember.season).distinct().order_by(ClubMember.season.desc())))


def count_to_settle(db: Session, season: int) -> int:
    """Licenciés de la saison qu'un geste peut rattacher (#1232, #2155) : plusieurs
    fiches possibles, ou sans rattachement mais avec une fiche à ce nom, inversé compris."""
    # Un `EXISTS` par sens : un `OR` entre les deux ferait parcourir toutes les fiches.
    same_name = select(literal(1)).where(
        Athlete.last_name_key == ClubMember.last_name_key, Athlete.first_name_key == ClubMember.first_name_key
    )
    swapped_name = select(literal(1)).where(
        Athlete.last_name_key == ClubMember.first_name_key, Athlete.first_name_key == ClubMember.last_name_key
    )
    return db.scalar(
        select(func.count()).select_from(ClubMember).where(
            ClubMember.season == season,
            or_(
                ClubMember.link_status == LINK_AMBIGUOUS,
                and_(ClubMember.link_status == LINK_UNLINKED, or_(same_name.exists(), swapped_name.exists())),
            ),
        )
    )


def licensee_activity(
    db: Session, season: int, gender: str | None = None, *, federal_only: bool = False
) -> tuple[int, int] | None:
    """`(total, raced)` des licenciés de la saison (#1441), `None` sans licencié.

    `raced` : lignes rattachées dont la fiche a, en titulaire ou en équipier de
    relais, un résultat validé qui compte pour le club sur une épreuve de la saison.
    """
    date_from, date_to = season_bounds(season)
    # Forme de `carried_by` (#1391) : un `OR` entre porteur et équipier faisait
    # parcourir tous les résultats du club à chaque licencié (#1473). Les membres
    # d'une union ne se corrèlent pas d'eux-mêmes.
    direct = aliased(Participation)
    carried = union_all(
        select(direct.id).where(direct.athlete_id == ClubMember.athlete_id).correlate(ClubMember),
        select(ParticipationTeammate.participation_id)
        .where(ParticipationTeammate.athlete_id == ClubMember.athlete_id)
        .correlate(ClubMember),
    )
    season_result = (
        select(literal(1))
        .select_from(Participation)
        .join(Course, Course.id == Participation.course_id)
        .where(
            Participation.id.in_(carried),
            Participation.counts_for_tcn.is_(True),
            validated_clause(Participation.is_pending_validation),
            Course.event_date.between(date_from, date_to),
            *([federal_clause(Course.event_type)] if federal_only else []),
        )
        .correlate(ClubMember)
        .exists()
    )
    raced = and_(ClubMember.link_status.in_(LINKED), season_result)
    query = select(func.count(), func.coalesce(func.sum(case((raced, 1), else_=0)), 0)).where(
        ClubMember.season == season
    )
    if gender:
        query = query.where(ClubMember.gender == gender)
    total, raced_count = db.execute(query).one()
    return (total, raced_count) if total else None


def get(db: Session, member_id: int) -> ClubMember | None:
    return db.get(ClubMember, member_id)


def counting_season(db: Session, season: int) -> int:
    """La saison en cours dès qu'elle a un licencié, sinon la précédente : même règle
    que la liste d'adhérents, pour que le 1er septembre ne coupe personne (#1633)."""
    has_rows = db.scalar(select(ClubMember.id).where(ClubMember.season == season).limit(1)) is not None
    return season if has_rows else season - 1


def is_linked_licensee(db: Session, athlete_id: int, season: int) -> bool:
    """La fiche est-elle un licencié du club rattaché pour cette saison (#1633) ?"""
    return db.scalar(
        select(ClubMember.id)
        .where(ClubMember.season == season, ClubMember.athlete_id == athlete_id, ClubMember.link_status.in_(LINKED))
        .limit(1)
    ) is not None


def linked_by_athlete(db: Session, season: int, athlete_ids: list[int]) -> dict[int, ClubMember]:
    """Le licencié de la saison rattaché à chacune de ces fiches (#1325)."""
    members = db.scalars(
        select(ClubMember)
        .where(ClubMember.season == season, ClubMember.athlete_id.in_(athlete_ids), ClubMember.link_status.in_(LINKED))
        .order_by(ClubMember.id)
    )
    return {member.athlete_id: member for member in members}


def has_licence_less_link(db: Session, *, season: int, athlete_id: int, except_id: int) -> bool:
    return db.scalar(
        select(ClubMember.id).where(
            ClubMember.season == season,
            ClubMember.athlete_id == athlete_id,
            ClubMember.licence_id.is_(None),
            ClubMember.id != except_id,
        ).limit(1)
    ) is not None


def replace_season(db: Session, season: int, members: list[ClubMember]) -> None:
    """Remplace toute la liste d'une saison, en une transaction."""
    db.execute(delete(ClubMember).where(ClubMember.season == season))
    db.flush()
    db.add_all(members)
    db.flush()


def list_identities(db: Session) -> list[tuple[int, str, str, int | None]]:
    """`(id, nom, prénom, athlete_id)` de toutes les lignes, pour l'opposition (#334)."""
    return [
        tuple(row)
        for row in db.execute(select(ClubMember.id, ClubMember.nom, ClubMember.prenom, ClubMember.athlete_id))
    ]


def delete_ids(db: Session, member_ids: list[int]) -> None:
    if member_ids:
        db.execute(delete(ClubMember).where(ClubMember.id.in_(member_ids)))
        db.flush()


def purge_before(db: Session, season: int, *, dry_run: bool) -> int:
    """Tient la durée de conservation (#1202) : rend le nombre de lignes touchées.

    Une ligne non rattachée, ou rattachée à une fiche disparue, disparaît. Une
    ligne rattachée ne garde que le fait « cette fiche était licenciée cette
    saison », qui fait compter ses résultats d'alors : numéro de licence et
    sexe effacés, nom, prénom et clés d'identité remplacés par ceux de la
    fiche, une seule ligne par fiche et saison.
    """
    old_rows = db.execute(
        select(
            ClubMember.id, ClubMember.athlete_id, ClubMember.season, ClubMember.licence_id,
            ClubMember.link_status, ClubMember.gender, ClubMember.nom, ClubMember.prenom,
            ClubMember.last_name_key, ClubMember.first_name_key,
            Athlete.nom.label("athlete_nom"), Athlete.prenom.label("athlete_prenom"),
            Athlete.last_name_key.label("athlete_last_key"), Athlete.first_name_key.label("athlete_first_key"),
        )
        .outerjoin(Athlete, Athlete.id == ClubMember.athlete_id)
        .where(ClubMember.season < season)
        .order_by(ClubMember.id)
    ).all()
    to_delete: list[int] = []
    to_strip: list[int] = []
    kept: set[tuple[int, int]] = set()
    for row in old_rows:
        if row.link_status not in LINKED or row.athlete_id is None or (row.season, row.athlete_id) in kept:
            to_delete.append(row.id)
            continue
        kept.add((row.season, row.athlete_id))
        if (
            row.licence_id is not None
            or row.gender != ""
            or (row.nom, row.prenom) != (row.athlete_nom, row.athlete_prenom)
            or (row.last_name_key, row.first_name_key) != (row.athlete_last_key, row.athlete_first_key)
        ):
            to_strip.append(row.id)
    touched = len(to_delete) + len(to_strip)
    if dry_run or not touched:
        return touched
    db.execute(delete(ClubMember).where(ClubMember.id.in_(to_delete)))
    db.execute(
        update(ClubMember)
        .where(ClubMember.id.in_(to_strip))
        .values(
            licence_id=None,
            nom=select(Athlete.nom).where(Athlete.id == ClubMember.athlete_id).scalar_subquery(),
            prenom=select(Athlete.prenom).where(Athlete.id == ClubMember.athlete_id).scalar_subquery(),
            gender="",
            last_name_key=select(Athlete.last_name_key).where(Athlete.id == ClubMember.athlete_id).scalar_subquery(),
            first_name_key=select(Athlete.first_name_key).where(Athlete.id == ClubMember.athlete_id).scalar_subquery(),
        )
        .execution_options(synchronize_session=False)
    )
    db.flush()
    return touched


def repoint(db: Session, *, from_athlete_id: int, to_athlete_id: int) -> None:
    """Rattache à la fiche conservée les licenciés de la fiche absorbée.

    Sans cela, la suppression de la fiche absorbée passerait leur `athlete_id`
    à NULL et ferait perdre le fait « licencié cette saison ». Aucune
    contrainte d'unicité ne porte sur `athlete_id` : tout se déplace.
    """
    db.execute(
        update(ClubMember)
        .where(ClubMember.athlete_id == from_athlete_id)
        .values(athlete_id=to_athlete_id)
        .execution_options(synchronize_session=False)
    )
    db.flush()

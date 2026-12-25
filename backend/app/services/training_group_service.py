"""Groupes d'entraînement : constitution et appartenances (#1291, US1).

Générique (FR-015) ; la restriction aux jeunes vit dans la garde des routes."""
import csv
import io
import logging
from datetime import date

from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFoundError
from app.core.time import utcnow
from app.models.training_group import TrainingGroup
from app.models.user import User
from app.repositories import (
    profile_repository,
    training_group_repository,
    training_session_repository,
)
from app.services import athlete_csv, audit, profile_service, training_session_service
from app.services.fftri_category import (
    fftri_category,
    fftri_season_bounds,
    fftri_season_to_date,
)

logger = logging.getLogger(__name__)


class InvalidGroupNameError(DomainError):
    status_code = 422
    message = "Le nom du groupe est obligatoire."


MAX_NAME_LENGTH = 80


class GroupNameTooLongError(DomainError):
    status_code = 422
    message = f"Le nom du groupe compte au plus {MAX_NAME_LENGTH} caractères."


class GroupNameTakenError(DomainError):
    status_code = 422
    message = "Un groupe porte déjà ce nom."


def get_group_or_404(db: Session, training_group_id: int) -> TrainingGroup:
    group = training_group_repository.get(db, training_group_id)
    if group is None:
        raise NotFoundError("Ce groupe n'existe pas.")
    return group


def list_group_views(db: Session) -> list[dict]:
    date_from, date_to = fftri_season_to_date(utcnow().date())
    attendance = training_session_repository.attendance_by_group(db, date_from=date_from, date_to=date_to)
    views = []
    for group, member_count in training_group_repository.list_with_member_counts(db):
        attended, pointed = attendance.get(group.id, (0, 0))
        views.append(
            {
                "id": group.id,
                "name": group.name,
                "member_count": member_count,
                "attended": attended,
                "pointed": pointed,
            }
        )
    return views


ATTENDANCE_HEADER = [
    "Nom", "Prénom", "Catégorie", "Séances pointées", "Présences", "Taux de présence (%)",
]


def export_attendance(db: Session, actor: User, group: TrainingGroup, *, season: int) -> str:
    """CSV de l'assiduité du groupe sur une saison FFTri (`season` : son année de fin), tracé au journal.

    Données de mineurs : ni contact d'urgence, ni note. Seuls les membres actuels y
    figurent, sur les séances visant le groupe : le taux de la liste des groupes, lui,
    compte aussi les invités et les anciens. La saison en cours liste aussi les membres
    jamais pointés ; la composition passée d'un groupe n'est pas conservée.
    """
    date_from, date_to = fftri_season_bounds(date(season, 1, 1))
    today = utcnow().date()
    members = {
        profile.id: profile
        for profile in training_group_repository.list_members(db, group.id)
        if profile.membership_ended_on is None or profile.membership_ended_on >= today
    }
    rows = {
        profile.id: (profile, attended, pointed)
        for profile, attended, pointed in training_session_repository.group_attendance_by_profile(
            db, group.id, date_from=date_from, date_to=min(date_to, today)
        )
        if profile.id in members
    }
    if date_from <= today <= date_to:
        for profile_id, profile in members.items():
            rows.setdefault(profile_id, (profile, 0, 0))

    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(ATTENDANCE_HEADER)
    for profile, attended, pointed in sorted(
        rows.values(), key=lambda row: (row[0].last_name.casefold(), row[0].first_name.casefold(), row[0].id)
    ):
        writer.writerow([
            athlete_csv.safe_text(profile.last_name),
            athlete_csv.safe_text(profile.first_name),
            fftri_category(profile.birth_date, date_from) or "",
            pointed,
            attended,
            # La demie monte, comme `Math.round` à l'écran ; `round()` arrondit au pair.
            (200 * attended + pointed) // (2 * pointed) if pointed else "",
        ])
    audit.record(
        db, actor.id, action="training_group.attendance_export", entity_type="training_group",
        entity_id=group.id, payload={"season": season},
    )
    return out.getvalue()


def _export_seasons(db: Session, group: TrainingGroup) -> list[int]:
    """Les saisons FFTri proposées à l'export (année de fin), la plus récente en tête : celle en
    cours, et celles où le groupe a eu une séance. Aucune purge ne supprime de séance, ni la
    présence d'un membre actuel."""
    today = utcnow().date()
    days = [today, *training_session_repository.list_dates_of_group(db, group.id, until=today)]
    return sorted({fftri_season_bounds(day)[1].year for day in days}, reverse=True)


def group_detail_view(db: Session, group: TrainingGroup) -> dict:
    return {
        "export_seasons": _export_seasons(db, group),
        "id": group.id,
        "name": group.name,
        "members": [
            profile_service.profile_view(profile)
            for profile in training_group_repository.list_members(db, group.id)
        ],
    }


def _valid_name(db: Session, organisation_id: int, name: str, group: TrainingGroup | None = None) -> str:
    name = name.strip()
    if not name:
        raise InvalidGroupNameError()
    if len(name) > MAX_NAME_LENGTH:
        raise GroupNameTooLongError()
    existing = training_group_repository.find_by_name(db, organisation_id=organisation_id, name=name)
    if existing is not None and existing is not group:
        raise GroupNameTakenError()
    return name


def create_group(db: Session, actor: User, *, name: str) -> TrainingGroup:
    organisation_id = profile_service.default_organisation_id(db)
    group = training_group_repository.create(
        db, organisation_id=organisation_id, name=_valid_name(db, organisation_id, name)
    )
    logger.info("Training group created: actor=%s group=%s", actor.id, group.id)
    return group


def rename_group(db: Session, actor: User, group: TrainingGroup, *, name: str) -> TrainingGroup:
    training_group_repository.rename(db, group, _valid_name(db, group.organisation_id, name, group))
    logger.info("Training group renamed: actor=%s group=%s", actor.id, group.id)
    return group


def delete_group(db: Session, actor: User, group: TrainingGroup) -> None:
    group_id = group.id
    # Ses membres restent inscrits aux séances existantes (spec, Edge Cases).
    training_session_repository.make_group_enrolments_manual(db, group_id)
    training_group_repository.delete_group(db, group)
    logger.info("Training group deleted: actor=%s group=%s", actor.id, group_id)


def add_member(db: Session, actor: User, group: TrainingGroup, *, profile_id: int) -> None:
    if profile_repository.get(db, profile_id) is None:
        raise NotFoundError("Ce profil n'existe pas.")
    _, created = training_group_repository.add_member(db, training_group_id=group.id, profile_id=profile_id)
    training_session_service.sync_member_of_group(db, group, profile_id)
    logger.info("Group member added: actor=%s group=%s profile=%s new=%s", actor.id, group.id, profile_id, created)


def remove_member(db: Session, actor: User, group: TrainingGroup, *, profile_id: int) -> None:
    training_group_repository.remove_member(db, training_group_id=group.id, profile_id=profile_id)
    training_session_service.sync_member_of_group(db, group, profile_id)
    logger.info("Group member removed: actor=%s group=%s profile=%s", actor.id, group.id, profile_id)

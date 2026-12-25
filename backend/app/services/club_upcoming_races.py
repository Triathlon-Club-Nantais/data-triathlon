"""« Ils préparent » : les épreuves à venir que des adhérents acceptent de montrer au club (#1955)."""
import re
from datetime import date

from sqlalchemy.orm import Session

from app.core.athlete_identity import is_team_label
from app.core.identity import identity_hashes
from app.core.text import deaccent
from app.core.youth import is_family_duo, is_youth
from app.models.athlete import Athlete
from app.repositories import (
    member_request_repository,
    participation_repository,
    profile_repository,
    season_goal_repository,
)
from app.schemas.athlete import AthleteName
from app.schemas.club import ClubUpcomingRace
from app.services import opposition_service
from app.services.youth_anonymity import is_adult_category, is_minor_category

_ADULT_AGE = 18


def list_upcoming_races(db: Session) -> list[ClubUpcomingRace]:
    today = opposition_service.club_today()
    shared = season_goal_repository.list_shared_from(db, today)
    if not shared:
        return []
    # Le 29 février n'existe pas dix-huit ans plus tôt une année sur deux : le 28 est plus strict.
    born_by = date(today.year - _ADULT_AGE, today.month, min(today.day, 28) if today.month == 2 else today.day)
    results = participation_repository.solo_categories(db, {athlete.id for _, athlete in shared})
    minor_users = member_request_repository.user_ids_born_after(db, born_by)
    minor_names = {
        digest for name in profile_repository.names_born_after(db, born_by) for digest in identity_hashes(*name)
    }

    races: dict[tuple[date, str], ClubUpcomingRace] = {}
    for goal, athlete in shared:
        if (
            goal.user_id in minor_users
            or not minor_names.isdisjoint(identity_hashes(athlete.nom, athlete.prenom))
            or not _is_adult(athlete, results.get(athlete.id, set()), born_by)
            or is_team_label(athlete.nom, athlete.prenom)
            or _is_opposed(db, athlete)
        ):
            continue
        race = races.setdefault(
            (goal.race_date, _name_key(goal.race_name)),
            ClubUpcomingRace(race_name=goal.race_name, race_date=goal.race_date, athletes=[]),
        )
        if all(known.id != athlete.id for known in race.athletes):
            race.athletes.append(AthleteName.model_validate(athlete))
    for race in races.values():
        race.athletes.sort(key=lambda known: (_name_key(known.nom), _name_key(known.prenom)))
    return list(races.values())


def _is_adult(athlete: Athlete, results: set[tuple[str, str, str | None]], born_by: date) -> bool:
    """Sans date de naissance, il faut un résultat en catégorie adulte et aucun en catégorie de
    mineur : une fiche peut mêler un parent et un enfant homonymes."""
    if athlete.birth_date is not None:
        return athlete.birth_date <= born_by
    if any(is_minor_category(category) for category, *_ in results):
        return False
    return any(
        is_adult_category(category)
        # Une épreuve jeune ou un duo parent et enfant donne à tous la même catégorie.
        and not any(is_youth(name, category) or is_family_duo(name) for name in names)
        for category, *names in results
    )


def _is_opposed(db: Session, athlete: Athlete) -> bool:
    return opposition_service.is_anonymous(athlete.prenom, athlete.nom) or opposition_service.is_opposed(
        db, athlete.nom, athlete.prenom
    )


def _name_key(name: str | None) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (deaccent(name) or "").lower()))

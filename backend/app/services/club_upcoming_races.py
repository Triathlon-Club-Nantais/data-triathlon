"""« Ils préparent » : les épreuves à venir que des adhérents acceptent de montrer au club (#1955)."""
import re
from datetime import date

from sqlalchemy.orm import Session

from app.core.text import deaccent
from app.models.athlete import Athlete
from app.repositories import participation_repository, season_goal_repository
from app.schemas.athlete import AthleteName
from app.schemas.club import ClubUpcomingRace
from app.services import opposition_service
from app.services.youth_anonymity import is_adult_category

_ADULT_AGE = 18


def list_upcoming_races(db: Session) -> list[ClubUpcomingRace]:
    today = opposition_service.club_today()
    shared = season_goal_repository.list_shared_from(db, today)
    categories = participation_repository.solo_categories(db, {athlete.id for _, athlete in shared})

    races: dict[tuple[date, str], ClubUpcomingRace] = {}
    for goal, athlete in shared:
        if not _is_adult(athlete, categories.get(athlete.id, set()), today) or _is_opposed(db, athlete):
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


def _is_adult(athlete: Athlete, categories: set[str], today: date) -> bool:
    """Sans date de naissance ni catégorie adulte, l'âge n'est pas prouvé : la fiche est écartée."""
    born = athlete.birth_date
    if born is not None:
        return today.year - born.year - ((today.month, today.day) < (born.month, born.day)) >= _ADULT_AGE
    return any(is_adult_category(category) for category in categories)


def _is_opposed(db: Session, athlete: Athlete) -> bool:
    return opposition_service.is_anonymous(athlete.prenom, athlete.nom) or opposition_service.is_opposed(
        db, athlete.nom, athlete.prenom
    )


def _name_key(name: str | None) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (deaccent(name) or "").lower()))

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
    athlete_alias_repository,
    member_request_repository,
    participation_repository,
    profile_repository,
    season_goal_repository,
)
from app.repositories.participation_repository import AgeEvidence
from app.schemas.athlete import AthleteName
from app.schemas.club import ClubUpcomingRace
from app.services import membership, opposition_service
from app.services.youth_anonymity import is_adult_category

_ADULT_AGE = 18

# Codes adultes que `is_adult_category` ignore : sexe en tête, « MA2 » (master), « SH » (senior).
_ADULT_CODE_RE = re.compile(r"[HFM](?:SE|SENIOR|VETERAN|MASTER|ESPOIR)S?\d?|MA(?:10|\d)|S[HF]")
_AGE_RANGE_RE = re.compile(r"[HFM]?(\d{2})-\d{2}[HFM]?")
# `is_youth` s'arrête à Minime, pour l'import : ici cadets et juniors comptent aussi.
_MINOR_NAME_RE = re.compile(r"cadet|junior|\bu ?(?:1\d|20)\b|\bmoins de (?:1\d|20) ans\b")
_NAME_AGE_RANGE_RE = re.compile(r"\b(\d{1,2}) ?(?:[-/–]|a|et) ?\d{1,2} ?ans\b")
_NAME_BIRTH_YEAR_RE = re.compile(r"\bnee?s? (?:en |entre )?(\d{4})\b")
_ADULT_NAME_RE = re.compile(r"senior|master|veteran|adulte")
# Une équipe, sans rien dire de l'âge.
_TEAM_RE = re.compile(r"(?:RE|EQ)[HFMX]|MIX(?:TE)?|(?:RELAIS?|RELAY|EQUIPE|BINOME|DUO)(?:MIXTE|HOMMES?|FEMMES?)?")


def list_upcoming_races(db: Session) -> list[ClubUpcomingRace]:
    today = opposition_service.club_today()
    shared = [
        (goal, athlete) for goal, user, athlete in season_goal_repository.list_shared_from(db, today)
        # Un ancien adhérent peut avoir perdu l'accès au site, donc à la case qu'il a cochée.
        if membership.is_member(db, user, today)
    ]
    if not shared:
        return []
    # Le 29 février n'existe pas dix-huit ans plus tôt une année sur deux : le 28 est plus strict.
    born_by = date(today.year - _ADULT_AGE, today.month, min(today.day, 28) if today.month == 2 else today.day)
    athlete_ids = {athlete.id for _, athlete in shared}
    results = participation_repository.age_evidence(db, athlete_ids)
    minor_users = member_request_repository.user_ids_born_after(db, born_by)
    minor_names = {
        digest for name in profile_repository.names_not_born_by(db, born_by) for digest in identity_hashes(*name)
    }
    known_as = {athlete.id: identity_hashes(athlete.nom, athlete.prenom) for _, athlete in shared}
    for athlete_id, last_name, first_name in athlete_alias_repository.list_identities(db):
        if athlete_id in known_as:
            known_as[athlete_id] |= identity_hashes(last_name, first_name)

    races: dict[tuple[date, str], ClubUpcomingRace] = {}
    for goal, athlete in shared:
        if (
            goal.user_id in minor_users
            or not minor_names.isdisjoint(known_as[athlete.id])
            or not _is_adult(athlete, results.get(athlete.id, []), born_by)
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


def _is_adult(athlete: Athlete, results: list[AgeEvidence], born_by: date) -> bool:
    """Sans date de naissance, un résultat personnel en catégorie adulte, et rien qui laisse un doute :
    une fiche peut mêler un parent et un enfant homonymes. Un libellé inconnu est un doute, la liste
    des libellés de mineurs n'étant jamais complète."""
    if athlete.birth_date is not None:
        return athlete.birth_date <= born_by
    if any(map(_is_doubtful, results)):
        return False
    return any(
        result.own and _is_adult_label(result.category) and not any(map(is_family_duo, result.names))
        for result in results
    )


def _is_doubtful(result: AgeEvidence) -> bool:
    adult = _is_adult_label(result.category)
    if not adult and not _is_ageless(result.category):
        return True
    for name in result.names:
        if is_youth(name, None, event_year=result.event_year) or (not adult and is_family_duo(name)):
            return True
        # « Cadets, Juniors, Seniors » : la catégorie adulte y départage.
        if _names_minors(name, result.event_year) and not (adult and _ADULT_NAME_RE.search(_plain(name))):
            return True
    return False


def _names_minors(name: str, event_year: int | None) -> bool:
    text = _plain(name)
    year = event_year or date.today().year
    return (
        _MINOR_NAME_RE.search(text) is not None
        or any(int(start) < _ADULT_AGE for start in _NAME_AGE_RANGE_RE.findall(text))
        or any(int(born) > year - _ADULT_AGE for born in _NAME_BIRTH_YEAR_RE.findall(text))
    )


def _plain(name: str) -> str:
    return " ".join((deaccent(name) or "").lower().split())


def _code(category: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (deaccent(category) or "").upper())


def _is_adult_label(category: str | None) -> bool:
    ages = _AGE_RANGE_RE.fullmatch("".join((category or "").split()).upper())
    if ages:
        return int(ages[1]) >= _ADULT_AGE
    code = _code(category)
    return is_adult_category(code) or _ADULT_CODE_RE.fullmatch(code) is not None


def _is_ageless(category: str | None) -> bool:
    code = _code(category)
    return not code or _TEAM_RE.fullmatch(code) is not None


def _is_opposed(db: Session, athlete: Athlete) -> bool:
    return opposition_service.is_anonymous(athlete.prenom, athlete.nom) or opposition_service.is_opposed(
        db, athlete.nom, athlete.prenom
    )


def _name_key(name: str | None) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (deaccent(name) or "").lower()))

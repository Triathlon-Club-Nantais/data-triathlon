"""Bilan de saison du club pour l'assemblée générale (#1954).

Les chiffres viennent des lectures de /club et de /stats ; seule la règle de
nommage des podiums est propre à ce document, qui part hors de l'outil : on n'y
nomme qu'une personne dont la majorité est établie.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.core import counter_scope
from app.core.youth import is_family_duo
from app.repositories import (
    athlete_repository,
    club_member_repository,
    club_stats_repository,
    participation_repository,
)
from app.schemas.club import ClubPodiumEntry, ClubSeasonFigures, ClubSeasonPodium, ClubSeasonReport
from app.services import club_service, stats_service
from app.services.opposition_service import TEAMMATE_SEPARATOR, is_anonymous
from app.services.youth_anonymity import is_adult_category, needs_anonymity

_ADULT_AGE = 18


def _is_adult(born: date | None, category: str | None, on: date) -> bool:
    """La date de naissance tranche ; à défaut, une catégorie d'adulte. Ni l'une ni l'autre : mineur."""
    if born:
        return on.year - born.year - ((on.month, on.day) < (born.month, born.day)) >= _ADULT_AGE
    return is_adult_category(category)


def _names(entry: ClubPodiumEntry, signals: tuple, team: list[tuple], members: set[int]) -> list[str]:
    # Parents et enfants : une ligne d'adulte peut être celle de l'enfant (#2168).
    if is_family_duo(entry.event_name):
        return []
    category, birth_date = signals
    on = date.fromisoformat(entry.event_date)
    if team:
        # La catégorie d'une équipe ne dit l'âge d'aucun équipier.
        people = [(f"{first} {last}".strip(), born, athlete_id, None) for first, last, born, athlete_id in team]
    else:
        people = [(entry.athlete_name, birth_date, None, None if entry.is_relay else category)]
    return [
        name
        for name, born, athlete_id, own_category in people
        if not is_anonymous(None, name)
        # Une fiche peut être un libellé d'équipe.
        and "," not in name
        and not TEAMMATE_SEPARATOR.search(name)
        # Équipier d'un autre club : pas dans le bilan.
        and (athlete_id is None or athlete_id in members)
        and not needs_anonymity(entry.event_name, category, on.year)
        and _is_adult(born, own_category, on)
    ]


def _figures(db: Session, season: int, federal_only: bool, podiums: int) -> ClubSeasonFigures:
    stats = stats_service.get_stats(db, club_only=True, seasons=[season], federal_only=federal_only)
    activity = club_member_repository.licensee_activity(db, season, federal_only=federal_only)
    return ClubSeasonFigures(
        season=season,
        participations=stats["total"],
        events=stats["events"],
        athletes=stats["athletes"],
        # Sans le total : la purge de conservation (#1202) le réduit sur les saisons anciennes.
        licensees_raced=activity[1] if activity else None,
        podiums=podiums,
        by_type=stats["by_type"],
    )


def get_season_report(db: Session, *, season: int, federal_only: bool = False) -> ClubSeasonReport:
    current, previous = (
        club_service.get_club_podiums(db, seasons=[year], federal_only=federal_only).all
        for year in (season, season - 1)
    )
    ids = [entry.participation_id for entry in current]
    signals = club_stats_repository.age_signals(db, ids)
    teams = participation_repository.teammate_identities(db, ids)
    members = athlete_repository.member_record_ids(
        db, {athlete_id for team in teams.values() for *_, athlete_id in team}, individual_only=True
    )
    named = [
        ClubSeasonPodium(
            event_name=entry.event_name,
            event_date=entry.event_date,
            rank=entry.rank,
            scope=entry.scope,
            names=names,
        )
        for entry in current
        if (names := _names(entry, signals[entry.participation_id], teams.get(entry.participation_id, []), members))
    ]
    return ClubSeasonReport(
        current=_figures(db, season, federal_only, len(current)),
        previous=_figures(db, season - 1, federal_only, len(previous)),
        podiums=sorted(named, key=lambda podium: (podium.event_date, podium.event_name, podium.rank)),
        excluded_disciplines=sorted(counter_scope.non_federal_disciplines()),
    )

"""Arriéré de la file bénévole et délai moyen de résolution (US13, #466)."""
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.models.participation import Participation
from app.repositories import participation_repository
from app.repositories.participation_repository import ValidationQueueTimestamps
from app.schemas.validation_queue import (
    PublishedMatch,
    ValidationQueueBacklogPoint,
    ValidationQueueHistory,
)
from app.scrapers.utils import fmt_seconds, to_seconds

#: Une épreuve sur un week-end est publiée à l'un ou l'autre de ses jours.
_CLOSE_DATE = timedelta(days=3)


def find_published_matches(db: Session) -> list[PublishedMatch]:
    """Pour chaque saisie en attente, le résultat publié de même rang et de même temps (#2153).

    Le nom d'épreuve ne compte pas : le chronométreur en publie souvent un autre. Rang et
    temps peuvent coïncider entre deux épreuves, d'où une date proche ou la même personne.
    """
    entries = []
    for entry in participation_repository.list_pending(db):
        seconds = to_seconds(entry.total_time, strict=True)
        if entry.rank_overall and seconds:
            entries.append((entry, seconds))
    if not entries:
        return []

    published = {}
    # Une saisie admet « 1:02:03 », les imports écrivent « 01:02:03 ».
    times = {form for _, seconds in entries for form in (fmt_seconds(seconds), fmt_seconds(seconds).removeprefix("0"))}
    for row in participation_repository.list_published_at(
        db, ranks={entry.rank_overall for entry, _ in entries}, times=times
    ):
        published.setdefault((row.rank_overall, to_seconds(row.total_time)), []).append(row)

    matches = []
    for entry, seconds in entries:
        candidates = [
            (not _includes_athlete(row, entry.athlete_id), gap, row.id, row)
            for row in published.get((entry.rank_overall, seconds), [])
            for gap in [_date_gap(entry, row)]
            if gap <= _CLOSE_DATE or _includes_athlete(row, entry.athlete_id)
        ]
        if candidates:
            someone_else, _, _, row = min(candidates)
            matches.append(PublishedMatch(
                participation_id=entry.id,
                course_id=row.course_id,
                event_name=row.course.name,
                event_date=row.course.event_date,
                is_relay=row.course.is_relay,
                includes_athlete=not someone_else,
            ))
    return matches


def _includes_athlete(row: Participation, athlete_id: int) -> bool:
    return athlete_id == row.athlete_id or any(link.athlete_id == athlete_id for link in row.teammate_links)


def _date_gap(entry: Participation, row: Participation) -> timedelta:
    if entry.course.event_date is None or row.course.event_date is None:
        return timedelta.max
    return abs(entry.course.event_date - row.course.event_date)


def build_history(timestamps: ValidationQueueTimestamps, *, today: date) -> ValidationQueueHistory:
    """`today` est injecté par l'appelant (jamais `date.today()` ici) : la
    fonction reste pure et déterministe, testable sans horloge système."""
    return ValidationQueueHistory(
        backlog_by_day=[
            ValidationQueueBacklogPoint(date=day, pending_count=count)
            for day, count in _backlog_by_day(timestamps, today)
        ],
        average_resolution_seconds=_average_resolution_seconds(timestamps),
    )


def _backlog_by_day(timestamps: ValidationQueueTimestamps, today: date) -> list[tuple[date, int]]:
    """Balayage par delta (+1 à l'entrée, -1 à la sortie) plutôt qu'un comptage
    jour par jour par entrée : coût en `O(entrées + jours)`, pas
    `O(entrées × jours)` — une entrée actionnable de longue date ne doit pas
    faire exploser le calcul."""
    deltas: dict[date, int] = {}
    first_day: date | None = None

    def _add(start: date, end_exclusive: date) -> None:
        nonlocal first_day
        if end_exclusive <= start:
            return
        first_day = start if first_day is None else min(first_day, start)
        deltas[start] = deltas.get(start, 0) + 1
        deltas[end_exclusive] = deltas.get(end_exclusive, 0) - 1

    for created_at in timestamps.actionable_since:
        _add(created_at.date(), today + timedelta(days=1))
    for created_at, validated_at in timestamps.validated:
        _add(created_at.date(), validated_at.date())
    for created_at, rejected_at in timestamps.rejected:
        _add(created_at.date(), rejected_at.date())

    if first_day is None:
        return []

    result: list[tuple[date, int]] = []
    total = 0
    day = first_day
    while day <= today:
        total += deltas.get(day, 0)
        result.append((day, total))
        day += timedelta(days=1)
    return result


def _average_resolution_seconds(timestamps: ValidationQueueTimestamps) -> int | None:
    durations = [
        (resolved - created).total_seconds() for created, resolved in (*timestamps.validated, *timestamps.rejected)
    ]
    if not durations:
        return None
    return round(sum(durations) / len(durations))

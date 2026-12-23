"""Youth of other clubs are kept anonymous (#1906).

A youth heat is imported whole for one club youth (#1221): every other youth keeps
rank and time only. A youth is a club youth when the row carries a clear club label,
or when they are on the licensee list of the race season and the row carries no
other club. Same rule at import (`mask`) and on stored rows (`anonymise_course`).
"""
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy.orm import Session

from app.core.club import ClubLabels, is_significant_club
from app.core.identity import identity_hashes
from app.core.season import season_of
from app.core.youth import is_youth
from app.models.athlete import Athlete
from app.models.club_member import LINKED
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import (
    athlete_repository,
    challenge_repository,
    club_member_repository,
    course_repository,
    participation_repository,
    tcn_count_repository,
)
from app.scrapers.base import ScrapedResult
from app.scrapers.utils import split_relay_teammates
from app.services.opposition_service import anonymous_name

#: Masked name set by `mask`; `_Persister.add` turns it into « Anonyme <race>-<bib> ».
MASKED = "Anonyme"


class _ClubYouth:
    def __init__(self, db: Session):
        self.db = db
        self.labels = ClubLabels.from_registry()
        self._seasons: dict[int, tuple[set[str], set[int]]] = {}

    def _licensees(self, event_date: date | None) -> tuple[set[str], set[int]]:
        """Name fingerprints and linked records of the licensees of the race season."""
        if event_date is None:
            return set(), set()
        season = season_of(event_date)
        if season not in self._seasons:
            members = club_member_repository.list_season(self.db, season)
            self._seasons[season] = (
                {digest for m in members for digest in identity_hashes(m.nom, m.prenom)},
                {m.athlete_id for m in members if m.athlete_id and m.link_status in LINKED},
            )
        return self._seasons[season]

    def keeps(
        self, club: str | None, event_date: date | None, pairs, athlete_ids=None
    ) -> list[bool]:
        """One verdict per named person of a youth row: keep the name or not."""
        if self.labels.counts_by_label(club):
            return [True] * len(pairs)
        if is_significant_club(club):
            return [False] * len(pairs)
        hashes, linked = self._licensees(event_date)
        return [
            athlete_id in linked or bool(identity_hashes(*pair) & hashes)
            for pair, athlete_id in zip(pairs, athlete_ids or [None] * len(pairs), strict=True)
        ]


def _scraped_pairs(scraped: ScrapedResult) -> list[tuple[str, str]]:
    whole = (scraped.athlete_name, scraped.athlete_firstname)
    if not scraped.is_relay:
        return [whole]
    return list(scraped.teammates or split_relay_teammates(" ".join(filter(None, whole))) or [whole])


def mask(db: Session, results: list[ScrapedResult]) -> list[ScrapedResult]:
    """The batch with every other club youth stripped of anything identifying them."""
    club_youth = _ClubYouth(db)
    masked: list[ScrapedResult] = []
    dropped_ranks: dict[tuple, set[int]] = {}
    for row in results:
        year = row.event_date.year if row.event_date else None
        if not is_youth(row.event_name, row.category, event_year=year):
            masked.append(row)
            continue
        pairs = _scraped_pairs(row)
        keeps = club_youth.keeps(row.club, row.event_date, pairs)
        if all(keeps):
            masked.append(row)
            continue
        teammates = None
        if row.is_relay and len(pairs) > 1 and any(keeps):
            teammates = tuple(pair if keep else (MASKED, "") for pair, keep in zip(pairs, keeps, strict=True))
        if not row.bib_number and row.rank_overall:
            # Without a bib the row is not stored: its rank must not read as a gap (#1222).
            dropped_ranks.setdefault((row.source_url, row.event_name, row.event_date), set()).add(row.rank_overall)
        masked.append(replace(
            row, athlete_name=MASKED, athlete_firstname="", teammates=teammates,
            club="", category="", team_name="", raw_data={}, youth_masked=True,
        ))
    if dropped_ranks:
        masked = [
            replace(row, excluded_ranks=row.excluded_ranks | dropped_ranks.get(
                (row.source_url, row.event_name, row.event_date), set()
            ))
            for row in masked
        ]
    return masked


def _is_anonymous(athlete: Athlete) -> bool:
    return athlete.nom.startswith(f"{MASKED} ") and not athlete.prenom


def anonymise_row(
    db: Session, participation: Participation, keep: Callable[[Athlete], bool]
) -> list[int] | None:
    """Anonymises the persons of a stored youth row that `keep` rejects, and blanks what
    names them. Returns the replaced record ids, `None` if nothing had to change."""
    athletes = [link.athlete for link in participation.teammate_links] or [participation.athlete]
    rejected = [a for a in athletes if not _is_anonymous(a) and not keep(a)]
    leftover = (
        participation.club or participation.category or participation.raw_data or participation.evidence_url
        or (participation.team_name and not participation.team_name.startswith(f"{MASKED} "))
    )
    if not rejected and (not leftover or not any(_is_anonymous(a) for a in athletes)):
        return None
    base = anonymous_name(participation.course_id, participation.bib_number, participation.id)
    composed = bool(participation.teammate_links)
    names = []
    for position, athlete in enumerate(athletes, start=1):
        if athlete in rejected:
            athlete = athlete_repository.get_or_create(
                db, nom=f"{base}-{position}" if composed else base, prenom="", gender=athlete.gender or ""
            )
        names.append(athlete)
    # Challenge lines carry the same person and their raw row.
    for old, new in zip(athletes, names, strict=True):
        if old is new:
            continue
        linked_challenges = {c.id for c in challenge_repository.list_for_course(db, participation.course_id)}
        for line in challenge_repository.list_for_athlete_ids(db, old.id):
            if line.challenge_id in linked_challenges:
                line.athlete_id, line.raw_data = new.id, {}
    if composed:
        participation_repository.replace_teammates(db, participation, [a.id for a in names])
    participation.athlete = names[0]
    participation_repository.update(
        db, participation, club=None, category=None, raw_data={}, team_name=None,
        source_identity_key=None, evidence_url=None,
    )
    return [a.id for a in rejected]


def _purge(db: Session, course_id: int, replaced: list[int]) -> int:
    db.flush()
    tcn_count_repository.recompute_counts_for_tcn(db, course_ids=[course_id], athlete_ids=replaced)
    return len(athlete_repository.delete_orphans_among(db, replaced))


def anonymise_course(db: Session, course: Course, rows: list[Participation]) -> tuple[int, int]:
    """Anonymises the stored youth rows of a race. Returns (results changed, records deleted)."""
    club_youth = _ClubYouth(db)
    year = course.event_date.year if course.event_date else None
    changed, replaced = 0, []
    for row in rows:
        if not is_youth(course.name, row.category, event_year=year) or club_youth.labels.counts_by_label(row.club):
            continue
        athletes = [link.athlete for link in row.teammate_links] or [row.athlete]
        verdicts = dict(zip(
            (a.id for a in athletes),
            club_youth.keeps(
                row.club, course.event_date, [(a.nom, a.prenom) for a in athletes], [a.id for a in athletes]
            ),
            strict=True,
        ))
        ids = anonymise_row(db, row, lambda athlete, kept=verdicts: kept[athlete.id])
        if ids is not None:
            changed += 1
            replaced += ids
    if not changed:
        return 0, 0
    return changed, _purge(db, course.id, replaced)


def anonymise_published(db: Session, participation: Participation, scraped: ScrapedResult) -> None:
    """A rescrape says this stored row is another club youth: keep only the names it kept."""
    kept = {
        digest for pair in scraped.teammates or () if pair[0] and not pair[0].startswith(MASKED)
        for digest in identity_hashes(*pair)
    }
    replaced = anonymise_row(db, participation, lambda a: bool(identity_hashes(a.nom, a.prenom) & kept))
    if replaced:
        _purge(db, participation.course_id, replaced)


@dataclass(frozen=True)
class YouthOutcome:
    dry_run: bool
    courses: int
    results: int
    athletes_deleted: int


def anonymise_stored(db: Session, *, dry_run: bool = False) -> YouthOutcome:
    """Sweeps every stored race (CLI `anonymize-youth`). Commits, or rolls back on `dry_run`."""
    candidates = {
        course_id
        for course_id, category, name, event_date in participation_repository.course_category_rows(db)
        if is_youth(name, category, event_year=event_date.year if event_date else None)
    }
    courses = results = deleted = 0
    for course_id in sorted(candidates):
        course = course_repository.get(db, course_id)
        changed, orphans = anonymise_course(db, course, participation_repository.list_for_course(db, course_id))
        courses += bool(changed)
        results += changed
        deleted += orphans
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return YouthOutcome(dry_run=dry_run, courses=courses, results=results, athletes_deleted=deleted)

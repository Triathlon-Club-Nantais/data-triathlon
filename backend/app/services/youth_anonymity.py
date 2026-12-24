"""Youth of other clubs are kept anonymous (#1906).

A youth heat is imported whole for one club youth (#1221): every other youth keeps
rank and time only. `ClubYouth` is the single decision shared by the import, the
rescrape and the stored sweep. A youth keeps their name when one of these holds:
the row was attributed by an admin, their club label is clear, their record is a
linked licensee of the race season, their label is ambiguous and their record is
attached to the club (what the club counter counts), or, without another club,
they are on the licensee list of the season. A season without any list is judged
on the lists of all seasons.
"""
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy.orm import Session

from app.core.athlete_identity import athlete_identity_keys
from app.core.club import ClubLabels, is_significant_club, normalize_club
from app.core.identity import identity_hashes
from app.core.season import season_of
from app.core.text import deaccent
from app.core.youth import is_youth
from app.models.athlete import Athlete
from app.models.club_member import LINKED
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import (
    athlete_alias_repository,
    athlete_repository,
    challenge_repository,
    club_member_repository,
    course_repository,
    participation_repository,
    tcn_count_repository,
)
from app.scrapers.base import ScrapedResult
from app.scrapers.utils import split_relay_teammates
from app.services.opposition_service import anonymous_name, is_anonymous

#: Masked name set by `ClubYouth.apply`; `_Persister.add` turns it into the anonymous name.
MASKED = "Anonyme"

# Espoir, senior and master codes. Cadets and juniors are minors: the race name still applies.
_ADULT_CATEGORY_RE = re.compile(
    r"(?:(?:ES|SE|S\d|V\d|M(?:10|\d))[HFMX]?|(?:SENIOR|VETERAN|MASTER|ESPOIR)S?\d?[HFMX]?)"
)


def needs_anonymity(event_name: str | None, category: str | None, event_year: int | None) -> bool:
    """`is_youth`, narrowed for masking: a known adult category beats the race name, and
    « MIX » is a mixed team, not « MI ». The import filter keeps `is_youth`."""
    code = "".join((deaccent(category) or "").split()).upper()
    if _ADULT_CATEGORY_RE.fullmatch(code):
        return False
    return is_youth(event_name, "" if code == "MIX" else category, event_year=event_year)


def _persons(participation: Participation) -> list[Athlete]:
    return [link.athlete for link in participation.teammate_links] or [participation.athlete]


def _anonymous(athlete: Athlete) -> bool:
    return is_anonymous(athlete.prenom, athlete.nom)


def scraped_pairs(scraped: ScrapedResult) -> list[tuple[str, str]]:
    whole = (scraped.athlete_name, scraped.athlete_firstname)
    if not scraped.is_relay:
        return [whole]
    return list(scraped.teammates or split_relay_teammates(" ".join(filter(None, whole))) or [whole])


@dataclass(frozen=True)
class Decision:
    """A scraped row after the decision, and what it lets the stored row keep."""

    row: ScrapedResult
    #: Stored records that keep their name because the stored row recognises them.
    kept_ids: frozenset[int] = frozenset()
    #: Per published position, the pair the scrape itself proves to be a club youth.
    proven: tuple[tuple[str, str] | None, ...] = ()


class ClubYouth:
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
            members = club_member_repository.list_season(self.db, season) or [
                member for other in club_member_repository.seasons(self.db)
                for member in club_member_repository.list_season(self.db, other)
            ]
            self._seasons[season] = (
                {digest for m in members for digest in identity_hashes(m.nom, m.prenom)},
                {m.athlete_id for m in members if m.athlete_id and m.link_status in LINKED},
            )
        return self._seasons[season]

    def _records(self, pairs) -> list[set[int]]:
        """The records a later resolution would reach for each published pair."""
        keys = [[athlete_identity_keys(*pair), athlete_identity_keys(*pair[::-1])] for pair in pairs]
        wanted = [key for both in keys for key in both]
        found = athlete_repository.get_by_identity_keys_batch(self.db, wanted)
        aliased = athlete_alias_repository.get_by_keys_batch(self.db, wanted)
        return [
            {records[key].id for key in both for records in (found, aliased) if key in records}
            for both in keys
        ]

    def _verdicts(self, event_date: date | None, pairs, records, clubs) -> list[bool]:
        hashes, linked = self._licensees(event_date)
        verdicts = []
        for pair, ids, club in zip(pairs, records, clubs, strict=True):
            if self.labels.counts_by_label(club) or ids & linked:
                verdicts.append(True)
            elif normalize_club(club) in self.labels.ambiguous and tcn_count_repository.attached_athlete_ids(
                self.db, ids, self.labels
            ):
                verdicts.append(True)
            elif is_significant_club(club):
                verdicts.append(False)
            else:
                verdicts.append(bool(identity_hashes(*pair) & hashes))
        return verdicts

    def stored(self, course: Course, row: Participation, *, club: str | None) -> dict[int, bool]:
        """One verdict per record of a stored row."""
        athletes = _persons(row)
        if participation_repository.is_human_attributed(self.db, row.id):
            return {a.id: True for a in athletes}
        verdicts = self._verdicts(
            course.event_date, [(a.nom, a.prenom) for a in athletes], [{a.id} for a in athletes],
            [club] * len(athletes),
        )
        return dict(zip((a.id for a in athletes), verdicts, strict=True))

    def apply(
        self, course: Course, scraped: ScrapedResult, existing: Participation | None, *, same_line: bool
    ) -> Decision:
        """The scraped row, stripped of every youth who is not a club youth.

        `existing` is the stored row under the same bib, `same_line` whether it was
        written from this published line. Race name and date are the stored ones.
        """
        year = course.event_date.year if course.event_date else None
        athletes = _persons(existing) if existing else []
        # An anonymised row stays judged even once the source stops saying it is youth.
        anonymised = any(map(_anonymous, athletes)) and not (
            existing.club or existing.category or existing.raw_data
        )
        if not anonymised and not needs_anonymity(course.name, scraped.category, year):
            return Decision(scraped)
        pairs = scraped_pairs(scraped)
        per_member = scraped.teammate_clubs if scraped.teammates else None
        clubs = list(per_member) if per_member else [scraped.club] * len(pairs)
        keeps = self._verdicts(course.event_date, pairs, self._records(pairs), clubs)
        proven = tuple(pair if keep else None for pair, keep in zip(pairs, keeps, strict=True))
        kept_ids: frozenset[int] = frozenset()
        if existing and (same_line or participation_repository.is_human_attributed(self.db, existing.id)):
            verdicts = self.stored(course, existing, club=None if per_member else existing.club)
            kept_ids = frozenset(a.id for a in athletes if verdicts[a.id] and not _anonymous(a))
            if len(kept_ids) == len(athletes):
                return Decision(scraped, kept_ids, proven)
            if len(athletes) == len(pairs):
                keeps = [keep or a.id in kept_ids for keep, a in zip(keeps, athletes, strict=True)]
        if all(keeps):
            return Decision(scraped, kept_ids, proven)
        some = scraped.is_relay and len(pairs) > 1 and any(keeps)
        club = scraped.club if some and self.labels.counts_by_label(scraped.club) else ""
        blank = {"club": "", "team_name": "", "raw_data": {}, "teammate_clubs": None}
        if some and not scraped.bib_number:
            # No bib, so an anonymous teammate has no identity: only the club youth stay.
            kept = tuple(pair for pair, keep in zip(pairs, keeps, strict=True) if keep)
            name, firstname = kept[0] if len(kept) == 1 else (" / ".join(" ".join(p) for p in kept), "")
            return Decision(replace(
                scraped, athlete_name=name, athlete_firstname=firstname,
                teammates=kept if len(kept) > 1 else None, **blank,
            ))
        teammates = tuple(
            pair if keep else (MASKED, "") for pair, keep in zip(pairs, keeps, strict=True)
        ) if some else None
        return Decision(replace(
            scraped, athlete_name=MASKED, athlete_firstname="", teammates=teammates,
            category="", youth_masked=True, **{**blank, "club": club},
        ), kept_ids, proven)


def anonymise_row(
    db: Session, participation: Participation, keep: Callable[[Athlete], bool]
) -> list[int] | None:
    """Anonymises the persons of a stored youth row that `keep` rejects, and blanks what
    names them. Returns the replaced record ids, `None` if nothing had to change."""
    athletes = _persons(participation)
    rejected = [a for a in athletes if not _anonymous(a) and not keep(a)]
    # A clear label is the row's own club: it goes on counting for it.
    club = participation.club if ClubLabels.from_registry().counts_by_label(participation.club) else None
    leftover = (
        participation.club != club or participation.category or participation.raw_data
        or participation.evidence_url
        or (participation.team_name and not participation.team_name.startswith(f"{MASKED} "))
    )
    if not rejected and (not leftover or not any(map(_anonymous, athletes))):
        return None
    base = anonymous_name(participation.course_id, participation.bib_number, participation.id)
    composed = bool(participation.teammate_links)
    names = []
    for position, athlete in enumerate(athletes, start=1):
        if athlete in rejected:
            athlete = athlete_repository.get_or_create(
                db, nom=f"{base}-e{position}" if composed else base, prenom="", gender=athlete.gender or ""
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
        db, participation, club=club, category=None, raw_data={}, team_name=None,
        source_identity_key=None, evidence_url=None,
    )
    return [a.id for a in rejected]


def _purge(db: Session, course_id: int, replaced: list[int]) -> tuple[int, int]:
    """Returns (records deleted, emptied records kept)."""
    db.flush()
    tcn_count_repository.recompute_counts_for_tcn(db, course_ids=[course_id], athlete_ids=replaced)
    emptied = athlete_repository.release_emptied(db, replaced)
    deleted = athlete_repository.delete_orphans_among(db, replaced)
    return len(deleted), len(emptied) - len(deleted)


def anonymise_course(db: Session, course: Course, rows: list[Participation]) -> tuple[int, int, int]:
    """Anonymises the stored youth rows of a race.

    Returns (results changed, records deleted, emptied records kept).
    """
    judge = ClubYouth(db)
    year = course.event_date.year if course.event_date else None
    changed, replaced = 0, []
    for row in rows:
        if not needs_anonymity(course.name, row.category, year) or judge.labels.counts_by_label(row.club):
            continue
        verdicts = judge.stored(course, row, club=row.club)
        ids = anonymise_row(db, row, lambda athlete, kept=verdicts: kept[athlete.id])
        if ids is not None:
            changed += 1
            replaced += ids
    if not changed:
        return 0, 0, 0
    return (changed, *_purge(db, course.id, replaced))


def anonymise_published(db: Session, participation: Participation, decision: Decision) -> None:
    """A rescrape says this stored row holds another club youth: keep only the names it kept."""
    kept = {
        digest for pair in decision.row.teammates or () if pair[0] != MASKED
        for digest in identity_hashes(*pair)
    }
    replaced = anonymise_row(
        db, participation,
        lambda a: a.id in decision.kept_ids or bool(identity_hashes(a.nom, a.prenom) & kept),
    )
    if replaced:
        _purge(db, participation.course_id, replaced)


def restore(db: Session, participation: Participation, decision: Decision) -> None:
    """A composed relay teammate anonymised earlier is named again once the scrape proves them."""
    athletes = _persons(participation)
    if len(athletes) != len(decision.proven) or participation_repository.is_human_attributed(
        db, participation.id
    ):
        return
    names, replaced = list(athletes), []
    for position, (athlete, pair) in enumerate(zip(athletes, decision.proven, strict=True)):
        if _anonymous(athlete) and pair:
            names[position] = athlete_repository.get_or_create(db, nom=pair[0], prenom=pair[1], gender="")
            replaced.append(athlete.id)
    if not replaced:
        return
    participation_repository.replace_teammates(db, participation, [a.id for a in names])
    participation.athlete = names[0]
    _purge(db, participation.course_id, replaced + [a.id for a in names])


@dataclass(frozen=True)
class YouthOutcome:
    dry_run: bool
    courses: int
    results: int
    athletes_deleted: int
    athletes_kept: int


def anonymise_stored(db: Session, *, dry_run: bool = False) -> YouthOutcome:
    """Sweeps every stored race (CLI `anonymize-youth`). Commits, or rolls back on `dry_run`."""
    candidates = {
        course_id
        for course_id, category, name, event_date in participation_repository.course_category_rows(db)
        if needs_anonymity(name, category, event_date.year if event_date else None)
    }
    courses = results = deleted = retained = 0
    for course_id in sorted(candidates):
        course = course_repository.get(db, course_id)
        changed, orphans, kept = anonymise_course(
            db, course, participation_repository.list_for_course(db, course_id)
        )
        courses += bool(changed)
        results += changed
        deleted += orphans
        retained += kept
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return YouthOutcome(
        dry_run=dry_run, courses=courses, results=results, athletes_deleted=deleted,
        athletes_kept=retained,
    )

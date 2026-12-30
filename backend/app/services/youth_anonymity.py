"""Youth of other clubs are kept anonymous (#1906).

A youth heat is imported whole for one club youth (#1221): every other youth keeps
rank and time only. `ClubYouth` is the single decision shared by the import, the
rescrape and the stored sweep. A youth keeps their name when one of these holds:
the row was attributed by an admin or typed by hand under a TCN label and not
rejected, their club label is clear, their record is a linked licensee of the
race season (published under another club, only one the record already holds),
their label is ambiguous and their record is attached to the club (what the club
counter counts), or, without another club, they are on the licensee list of the
season. A season without any list, or a race without date, is judged on the lists
of all seasons.
"""
import re
from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy.orm import Session

from app.core.athlete_identity import athlete_identity_keys
from app.core.club import (
    ClubLabels,
    canonical_club_key,
    is_placeholder_club,
    is_significant_club,
    is_tcn,
    is_unlicensed,
    normalize_club,
)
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
    athlete_known_club_repository,
    athlete_repository,
    challenge_repository,
    club_alias_repository,
    club_member_repository,
    course_repository,
    participation_repository,
    published_identity_repository,
    tcn_count_repository,
)
from app.scrapers.base import ScrapedResult
from app.scrapers.utils import split_relay_teammates
from app.services import mapping
from app.services.opposition_service import anonymous_name, is_anonymous

#: Masked name set by `ClubYouth.apply`; `_Persister.add` turns it into the anonymous name.
MASKED = "Anonyme"

#: Under this many licensees, a season list is reported as probably incomplete.
MIN_LICENSEES = 50

# Espoir, senior and master codes. Cadets and juniors are minors: the race name still applies.
_ADULT_CATEGORY_RE = re.compile(
    r"(?:(?:ES|SE|S\d|V\d|M(?:10|\d))[HFMX]?|(?:SENIOR|VETERAN|MASTER|ESPOIR)S?\d?[HFMX]?)"
)


def is_adult_category(category: str | None) -> bool:
    return _ADULT_CATEGORY_RE.fullmatch(_category_code(category)) is not None


def _category_code(category: str | None) -> str:
    return "".join((deaccent(category) or "").split()).upper()


def needs_anonymity(event_name: str | None, category: str | None, event_year: int | None) -> bool:
    """`is_youth`, narrowed for masking: a known adult category beats the race name, and
    « MIX » is a mixed team, not « MI ». The import filter keeps `is_youth`."""
    if is_adult_category(category):
        return False
    return is_youth(event_name, "" if _category_code(category) == "MIX" else category, event_year=event_year)


def _youth_race(names: Collection[str | None], category: str | None, event_date: date | None) -> bool:
    year = event_date.year if event_date else None
    return any(needs_anonymity(name, category, year) for name in names)


def _line_clubs(scraped: ScrapedResult, people: int) -> list[str]:
    """The published club of each person of a line."""
    per_member = scraped.teammate_clubs if scraped.teammates else None
    return list(per_member) if per_member else [scraped.club] * people


def _persons(participation: Participation) -> list[Athlete]:
    return [link.athlete for link in participation.teammate_links] or [participation.athlete]


def _anonymous(athlete: Athlete) -> bool:
    return is_anonymous(athlete.prenom, athlete.nom)


def is_anonymised(participation: Participation) -> bool:
    return any(map(_anonymous, _persons(participation)))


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
    #: A hand-typed entry the source does not confirm: the scrape writes nothing on it.
    untouched: bool = False


class ClubYouth:
    def __init__(self, db: Session):
        self.db = db
        self.labels = ClubLabels.from_registry()
        self._seasons: dict[int | None, tuple[set[str], set[int]]] = {}
        self._club_aliases = club_alias_repository.canonical_map(db)
        self._names: dict[int, list[str]] = {}
        # Who the scrape's lines name, per race: kept or left undecided, under another club, without one.
        self._named: defaultdict[int, set[str]] = defaultdict(set)
        self._named_records: defaultdict[int, set[int]] = defaultdict(set)
        self._moved: defaultdict[int, set[str]] = defaultdict(set)
        self._unclubbed: defaultdict[int, set[str]] = defaultdict(set)
        # Races where the scrape publishes an actual club.
        self._clubbed: set[int] = set()

    def moved(self, course_id: int) -> tuple[set[str], set[int], set[str]]:
        """Fingerprints of the youth a line puts under another club and no line of the scrape
        keeps or leaves undecided (no bib points to their bibless stored line, which is not
        rewritten), the records kept under whatever name, and the fingerprints of those published
        with no club or unlicensed. A race publishing no actual club says nothing: the source lost
        the column."""
        unclubbed = self._unclubbed[course_id] if course_id in self._clubbed else set()
        named = self._named[course_id]
        return self._moved[course_id] - named, self._named_records[course_id], unclubbed - named

    def keep(self, course_id: int, scraped: ScrapedResult) -> None:
        """A line that says nothing against its names protects them."""
        for pair in scraped_pairs(scraped):
            self._named[course_id] |= identity_hashes(*pair)

    def race_names(self, course: Course) -> list[str]:
        """The stored name, and those the sources publish for a race an admin renamed."""
        if course.id not in self._names:
            self._names[course.id] = [course.name] + [
                row.name for row in published_identity_repository.list_for_course(self.db, course.id)
            ]
        return self._names[course.id]

    def is_youth_row(self, course: Course, category: str | None, published: Collection[str] = ()) -> bool:
        return _youth_race([*self.race_names(course), *published], category, course.event_date)

    def _licensees(self, event_date: date | None) -> tuple[set[str], set[int]]:
        """Name fingerprints and linked records of the licensees of the race season."""
        season = season_of(event_date) if event_date else None
        if season not in self._seasons:
            members = (season and club_member_repository.list_season(self.db, season)) or [
                member for other in club_member_repository.seasons(self.db)
                for member in club_member_repository.list_season(self.db, other)
            ]
            self._seasons[season] = (
                {digest for m in members for digest in identity_hashes(m.nom, m.prenom)},
                {m.athlete_id for m in members if m.athlete_id and m.link_status in LINKED},
            )
        return self._seasons[season]

    def _known_club(self, athlete_ids: set[int], club: str | None, row_id: int | None) -> bool:
        """The criterion of `_athlete_for_club`, the judged row itself left aside."""
        # Adult results under « Fém » and the like stay on the member's record: only an admin's
        # confirmation makes such a label a known club.
        if is_placeholder_club(club):
            keys = athlete_known_club_repository.keys_by_athlete(self.db, athlete_ids)
        else:
            keys = mapping.club_keys(self.db, athlete_ids, self._club_aliases, exclude_participation_id=row_id)
        wanted = canonical_club_key(club, self._club_aliases)
        return any(wanted in known for known in keys.values())

    def _tcn_label(self, club: str | None) -> bool:
        return self.labels.counts_by_label(club) or normalize_club(club) in self.labels.ambiguous

    def club_entry(self, row: Participation) -> bool:
        """Typed by hand under a TCN label, and not rejected."""
        return self._tcn_label(row.club) and participation_repository.is_manual_entry(self.db, row.id)

    def tcn_label_of(self, scraped: ScrapedResult) -> str | None:
        """The label a line puts all its people under, a clear one first; None unless all are TCN."""
        clubs = scraped.teammate_clubs or (scraped.club,)
        if not all(map(self._tcn_label, clubs)):
            return None
        return next((club for club in clubs if self.labels.counts_by_label(club)), clubs[0])

    def held_rows(self, course_id: int) -> list[Participation]:
        """The rows of a race `_protected` answers for, read at once."""
        work = participation_repository.list_manual_work(self.db, course_id)
        return work["locked_results"] + work["composed_relays"] + [
            row for row in work["manual_entries"] if self._tcn_label(row.club)
        ]

    def _protected(self, row: Participation) -> bool:
        return participation_repository.is_human_attributed(self.db, row.id) or self.club_entry(row)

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

    def _verdicts(self, event_date: date | None, pairs, records, clubs, row_id: int | None) -> list[bool]:
        hashes, linked = self._licensees(event_date)
        verdicts = []
        for pair, ids, club in zip(pairs, records, clubs, strict=True):
            licensed = ids & linked
            if self.labels.counts_by_label(club) or (
                licensed and (not is_significant_club(club) or self._known_club(licensed, club, row_id))
            ):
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

    def keeps_names(self, course: Course, scraped: ScrapedResult, row_id: int) -> bool:
        """Whether a published line alone keeps every name it carries, on this stored row."""
        pairs = scraped_pairs(scraped)
        clubs = _line_clubs(scraped, len(pairs))
        return all(self._verdicts(course.event_date, pairs, self._records(pairs), clubs, row_id))

    def stored(self, course: Course, row: Participation, *, club: str | None) -> dict[int, bool]:
        """One verdict per record of a stored row."""
        athletes = _persons(row)
        if self._protected(row):
            return {a.id: True for a in athletes}
        # A relay left whole (split refused) is judged per teammate, as its published line was:
        # otherwise it loses its name here and every reread adds it again.
        # shortcut: a whole relay stored under a team name (structured teammates) has no teammate
        # to judge, keep them on the row if such a bibless heat is ever met.
        if course.is_relay and not row.teammate_links:
            pairs = split_relay_teammates(f"{row.athlete.nom} {row.athlete.prenom}")
            if pairs:
                keeps = self._verdicts(course.event_date, pairs, self._records(pairs), [club] * len(pairs), row.id)
                return {row.athlete.id: all(keeps)}
        pairs = [(a.nom, a.prenom) for a in athletes]
        records = [{a.id} for a in athletes]
        if not row.bib_number and normalize_club(club) in self.labels.ambiguous:
            # As for the published line, or a name published the other way round is anonymised
            # once stored, then added again at every reread.
            records = [found if own <= found else own for own, found in zip(records, self._records(pairs), strict=True)]
        verdicts = self._verdicts(course.event_date, pairs, records, [club] * len(athletes), row.id)
        return dict(zip((a.id for a in athletes), verdicts, strict=True))

    def apply(
        self, course: Course, scraped: ScrapedResult, existing: Participation | None, *, same_line: bool,
        active: bool,
    ) -> Decision:
        """The scraped row, stripped of every youth who is not a club youth.

        `existing` is the stored row under the same bib, `same_line` whether it was
        written from this published line, `active` whether it comes from the race's active source,
        the only one that can say a youth left. Race date is the stored one.
        """
        athletes = _persons(existing) if existing else []
        if active and any(
            is_tcn(club) or (
                is_significant_club(club) and not (is_unlicensed(club) or is_placeholder_club(club))
            )
            for club in (scraped.club, *(scraped.teammate_clubs or ()))
        ):
            self._clubbed.add(course.id)
        # An anonymised row stays judged even once the source stops saying it is youth.
        anonymised = any(map(_anonymous, athletes)) and not (
            existing.category or existing.raw_data
            or (existing.club and not self.labels.counts_by_label(existing.club))
        )
        if not anonymised and not self.is_youth_row(course, scraped.category, [scraped.event_name]):
            self.keep(course.id, scraped)
            return Decision(scraped)
        pairs = scraped_pairs(scraped)
        per_member = scraped.teammate_clubs if scraped.teammates else None
        clubs = _line_clubs(scraped, len(pairs))
        # A label naming no club (« Fém ») is never written over the stored one, or the row is
        # judged under it from the next reading and loses its name.
        scraped = replace(
            scraped, club=written(scraped.club),
            teammate_clubs=scraped.teammate_clubs and tuple(map(written, scraped.teammate_clubs)),
        )
        row_id = existing.id if existing else None
        records = self._records(pairs)
        keeps = self._verdicts(course.event_date, pairs, records, clubs, row_id)
        proven = tuple(pair if keep else None for pair, keep in zip(pairs, keeps, strict=True))
        licensees, linked = self._licensees(course.event_date)
        # A line already stored under its bib proves no departure: its namesake is another person.
        departs = active and not (scraped.bib_number and existing)
        if scraped.teammates and any(keeps):
            # Left whole, the row is stored under its team name: a homonymous team does not move it.
            self._named[course.id] |= identity_hashes(scraped.athlete_name, scraped.athlete_firstname)
        for pair, keep, ids, club in zip(pairs, keeps, records, clubs, strict=True):
            if keep:
                self._named[course.id] |= identity_hashes(*pair)
                self._named_records[course.id] |= ids
            # « - » or « . » is unlicensed to `is_unlicensed` but says nothing, unlike an empty column.
            elif is_unlicensed(club) and not (
                (club and is_placeholder_club(club)) or ids & linked or identity_hashes(*pair) & licensees
            ):
                if departs:
                    self._unclubbed[course.id] |= identity_hashes(*pair)
            elif is_significant_club(club) and not (is_unlicensed(club) or is_placeholder_club(club)):
                if departs:
                    self._moved[course.id] |= identity_hashes(*pair)
            else:
                # A city, a label naming no club, or an ambiguous TCN label says nothing.
                self._named[course.id] |= identity_hashes(*pair)
        kept_ids: frozenset[int] = frozenset()
        if existing and self.club_entry(existing):
            clear = all(map(self.labels.counts_by_label, clubs))
            # The official result of club members takes the place of a still pending entry.
            human = participation_repository.is_human_attributed(self.db, existing.id)
            if clear and existing.is_pending_validation and not human:
                if not self.labels.counts_by_label(scraped.club):
                    scraped = replace(scraped, club=clubs[0])
                return Decision(scraped)
            if not (clear and same_line):
                return Decision(scraped, untouched=True)
        protected = existing is not None and self._protected(existing)
        if protected and not same_line and not all(keeps):
            # The bib changed hands, or the spelling did: nothing naming that line is written.
            blank = replace(
                scraped, athlete_name="", athlete_firstname="", club="", category="", team_name="",
                raw_data={}, teammates=None, teammate_clubs=None,
            )
            return Decision(blank)
        # A member proven by their own label gives the row that label, which keeps them
        # named when the stored row is judged again.
        own = next((c for c, keep in zip(clubs, keeps, strict=True) if keep and self.labels.counts_by_label(c)), None)
        if per_member and not own and not scraped.bib_number:
            # Without a bib the stored row is all there is to judge it again: an ambiguous
            # label too has to stay on it, or every reread adds it anew.
            own = next((
                c for c, keep in zip(clubs, keeps, strict=True)
                if keep and normalize_club(c) in self.labels.ambiguous
            ), None)
        if per_member and own and not self.labels.counts_by_label(scraped.club):
            scraped = replace(scraped, club=own)
        if existing and (same_line or protected):
            verdicts = self.stored(course, existing, club=None if per_member else existing.club)
            if per_member and not protected and len(athletes) == len(clubs):
                # The stored row has no club per member: the published one still applies.
                verdicts.update({
                    a.id: keep for a, keep, c in zip(athletes, keeps, clubs, strict=True) if is_significant_club(c)
                })
            elif per_member and not protected and not all(
                keep or not is_significant_club(c) for keep, c in zip(keeps, clubs, strict=True)
            ):
                # A relay left whole is one sheet for two people: a published club still applies.
                verdicts = dict.fromkeys(verdicts, False)
            kept_ids = frozenset(a.id for a in athletes if verdicts[a.id] and not _anonymous(a))
            if len(kept_ids) == len(athletes):
                return Decision(scraped, kept_ids, proven)
            if len(athletes) == len(pairs):
                keeps = [keep or a.id in kept_ids for keep, a in zip(keeps, athletes, strict=True)]
        if all(keeps):
            return Decision(scraped, kept_ids, proven)
        some = scraped.is_relay and len(pairs) > 1 and any(keeps)
        # Without a bib only club youths stay, and their label, even ambiguous, is what keeps
        # them named when the stored row is judged again.
        club = scraped.club if some and (
            self.labels.counts_by_label(scraped.club)
            or (not scraped.bib_number and normalize_club(scraped.club) in self.labels.ambiguous)
        ) else ""
        blank = {"club": "", "team_name": "", "raw_data": {}, "teammate_clubs": None}
        if some and not scraped.bib_number:
            # No bib, so an anonymous teammate has no identity: only the club youth stay.
            kept = tuple(pair for pair, keep in zip(pairs, keeps, strict=True) if keep)
            name, firstname = kept[0] if len(kept) == 1 else (" / ".join(" ".join(p) for p in kept), "")
            return Decision(replace(
                scraped, athlete_name=name, athlete_firstname=firstname,
                teammates=kept if len(kept) > 1 else None, **{**blank, "club": club},
            ))
        teammates = tuple(
            pair if keep else (MASKED, "") for pair, keep in zip(pairs, keeps, strict=True)
        ) if some else None
        return Decision(replace(
            scraped, athlete_name=MASKED, athlete_firstname="", teammates=teammates,
            category="", youth_masked=True, **{**blank, "club": club},
        ), kept_ids, proven)


def anonymise_row(
    db: Session, participation: Participation, keep: Callable[[Athlete], bool], *, club: str | None
) -> list[int] | None:
    """Anonymises the persons of a stored youth row that `keep` rejects, and blanks what
    names them. Returns the replaced record ids, `None` if nothing had to change."""
    athletes = _persons(participation)
    rejected = [a for a in athletes if not _anonymous(a) and not keep(a)]
    # Only a clear label stays: it is the club of a youth still named, and goes on counting.
    club = club if ClubLabels.from_registry().counts_by_label(club) else None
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


def _purge(db: Session, replaced: list[int]) -> tuple[int, int]:
    db.flush()  # sessions are `autoflush=False`: the queries below must see the new teammates
    emptied = athlete_repository.release_emptied(db, replaced)
    deleted = athlete_repository.delete_orphans_among(db, replaced)
    return len(deleted), len(emptied) - len(deleted)


def _hashes_of(course: Course, row: Participation, athlete: Athlete) -> set[str]:
    """The fingerprints a published line may name this person of a stored row by."""
    hashes = identity_hashes(athlete.nom, athlete.prenom)
    if not row.teammate_links:
        # A solo row also answers to its published key, a relay left whole to each teammate.
        pairs = split_relay_teammates(f"{athlete.nom} {athlete.prenom}") if course.is_relay else None
        for pair in [*(pairs or ()), (row.source_identity_key or "").split("|", 1)]:
            hashes |= identity_hashes(*pair) if len(pair) == 2 else set()
    return hashes


def _listed(
    judge: "ClubYouth", course: Course, row: Participation, licensees: set[str], linked: set[int]
) -> set[int]:
    """The persons of a stored row the licensee list names. A relay left whole is one record
    for two people: every teammate has to be listed."""
    listed = set()
    for athlete in _persons(row):
        pairs = course.is_relay and not row.teammate_links and split_relay_teammates(f"{athlete.nom} {athlete.prenom}")
        if pairs:
            records = judge._records(pairs)
            if all(identity_hashes(*pair) & licensees or ids & linked for pair, ids in zip(pairs, records, strict=True)):
                listed.add(athlete.id)
        elif _hashes_of(course, row, athlete) & licensees:
            listed.add(athlete.id)
    return listed


def written(club: str) -> str:
    return "" if is_placeholder_club(club) else club


def anonymise_course(
    db: Session, course: Course, rows: list[Participation], published: Collection[str] = (),
    moved: Collection[str] = frozenset(), named_records: Collection[int] = frozenset(),
    unclubbed: Collection[str] = frozenset(),
) -> tuple[int, int, int, list[int]]:
    """Anonymises the stored youth rows of a race. `published`: the names a scrape gave it.
    `moved`, `named_records`, `unclubbed`: the youth its lines put under another club, the records
    it keeps and those it publishes with no club (`ClubYouth.moved`). A licensee keeps the stored
    name whatever club is published.

    Returns (results changed, records deleted, emptied records kept, replaced record ids).
    The caller recomputes the club verdicts: it takes the club lock, which an import may
    only take after its last race lock.
    """
    judge = ClubYouth(db)
    licensees, linked = judge._licensees(course.event_date)
    changed, replaced = 0, []
    held: set[int] = set()
    if moved or unclubbed:
        # A record an admin or a club entry holds anywhere in the race keeps its name on every row.
        holders = judge.held_rows(course.id)
        held = {row.id for row in holders}
        named_records = {*named_records, *(a.id for row in holders for a in _persons(row))}
    for row in rows:
        if not judge.is_youth_row(course, row.category, published):
            continue
        gone = set()
        if (moved or unclubbed) and not row.bib_number and row.id not in held:
            others = {a.id: _hashes_of(course, row, a) for a in _persons(row) if a.id not in named_records}
            # The licensee list prevails over the club a source publishes.
            listed = linked | _listed(judge, course, row, licensees, linked)
            gone = {i for i, hashes in others.items() if not hashes.isdisjoint(moved) and i not in listed}
            left = {i for i, hashes in others.items() if not hashes.isdisjoint(unclubbed)} - gone
            if left:
                # Judged with no club: a licensee stays named.
                bare = judge.stored(course, row, club=None)
                gone |= {i for i in left if not bare[i]}
        clear = judge.labels.counts_by_label(row.club)
        if clear and not gone:
            continue
        verdicts = (
            {a.id: True for a in _persons(row)} if clear else judge.stored(course, row, club=row.club)
        ) | dict.fromkeys(gone, False)
        ids = anonymise_row(
            db, row, lambda athlete, kept=verdicts: kept[athlete.id],
            club=row.club if any(verdicts[a.id] and not _anonymous(a) for a in _persons(row)) else None,
        )
        if ids is not None:
            changed += 1
            replaced += ids
    if not changed:
        return 0, 0, 0, []
    return (changed, *_purge(db, replaced), replaced)


def anonymise_published(db: Session, participation: Participation, decision: Decision) -> list[int]:
    """A rescrape says this stored row holds another club youth: keep only the names it kept.

    Returns the record ids whose club verdicts the caller has to recompute."""
    kept = {
        digest for pair in decision.row.teammates or () if pair[0] != MASKED
        for digest in identity_hashes(*pair)
    }
    replaced = anonymise_row(
        db, participation,
        lambda a: a.id in decision.kept_ids or bool(identity_hashes(a.nom, a.prenom) & kept),
        club=decision.row.club,
    )
    if replaced:
        _purge(db, replaced)
    return replaced or []


def restore(db: Session, participation: Participation, decision: Decision) -> list[int]:
    """A composed relay teammate anonymised earlier is named again once the scrape proves them.

    Returns the record ids whose club verdicts the caller has to recompute."""
    athletes = _persons(participation)
    if len(athletes) != len(decision.proven) or participation_repository.is_human_attributed(
        db, participation.id
    ):
        return []
    names, replaced = list(athletes), []
    for position, (athlete, pair) in enumerate(zip(athletes, decision.proven, strict=True)):
        if _anonymous(athlete) and pair:
            names[position] = athlete_repository.get_or_create(db, nom=pair[0], prenom=pair[1], gender="")
            replaced.append(athlete.id)
    if not replaced:
        return []
    participation_repository.replace_teammates(db, participation, [a.id for a in names])
    participation.athlete = names[0]
    touched = replaced + [a.id for a in names]
    _purge(db, touched)
    return touched


@dataclass(frozen=True)
class YouthOutcome:
    dry_run: bool
    courses: int
    results: int
    athletes_deleted: int
    athletes_kept: int
    #: Licensee count of each season read whose list is missing or very short.
    short_lists: dict[str, int]


def _short_lists(db: Session, dates: Collection[date | None]) -> dict[str, int]:
    seasons = {season_of(d) for d in dates if d}
    if not all(dates):
        seasons |= set(club_member_repository.seasons(db)) or {season_of(date.today())}
    counts = {season: len(club_member_repository.list_season(db, season)) for season in sorted(seasons)}
    return {str(season): count for season, count in counts.items() if count < MIN_LICENSEES}


def anonymise_stored(db: Session, *, dry_run: bool = False) -> YouthOutcome:
    """Sweeps every stored race (CLI `anonymize-youth`). Commits, or rolls back on `dry_run`."""
    published = published_identity_repository.names_by_course(db)
    candidates = {
        course_id: event_date
        for course_id, category, name, event_date in participation_repository.course_category_rows(db)
        if _youth_race([name, *published.get(course_id, ())], category, event_date)
    }
    courses = results = deleted = retained = 0
    changed_courses, touched = [], []
    for course_id in sorted(candidates):
        course = course_repository.get(db, course_id)
        changed, orphans, kept, replaced = anonymise_course(
            db, course, participation_repository.list_for_course(db, course_id)
        )
        if changed:
            changed_courses.append(course_id)
            touched += replaced
        courses += bool(changed)
        results += changed
        deleted += orphans
        retained += kept
    # Once, after the last row write: it takes the club lock an import waits for.
    tcn_count_repository.recompute_counts_for_tcn(db, course_ids=changed_courses, athlete_ids=touched)
    short_lists = _short_lists(db, candidates.values())
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return YouthOutcome(
        dry_run=dry_run, courses=courses, results=results, athletes_deleted=deleted,
        athletes_kept=retained, short_lists=short_lists,
    )

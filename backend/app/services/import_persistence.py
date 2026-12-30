"""Persistance d'un import : des résultats déjà scrapés vers la base (#914, #1186).

Seul point d'entrée : `persist_steps`, et `persist_results` qui l'épuise. Les
rattrapages de lot (datation #972, classification #294, réidentification,
renumérotations #757, #785 et #672) passent avant la première ligne écrite.
Ne clôt jamais la transaction : l'appelant commite ou annule.
"""
import logging
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from app.core.athlete_identity import athlete_identity_keys, identity_key
from app.core.club import (
    canonical_club_key,
    is_placeholder_club,
    is_significant_club,
    is_tcn,
    normalize_club,
)
from app.core.gender import normalize_gender
from app.core.identity import identity_hashes
from app.models.athlete import Athlete
from app.models.course import Course
from app.models.course_source import CourseSource
from app.models.participation import Participation
from app.repositories import (
    athlete_alias_repository,
    athlete_repository,
    club_alias_repository,
    course_repository,
    course_source_repository,
    ignored_athlete_pair_repository,
    lock_repository,
    opposition_repository,
    participation_repository,
    tcn_count_repository,
)
from app.repositories.athlete_repository import IdentityKey
from app.scrapers.base import ScrapedResult
from app.scrapers.utils import heat_is_challenge, is_masked_name
from app.services import (
    import_fields,
    import_passes,
    mapping,
    opposition_service,
    published_identity,
    quality,
    youth_anonymity,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reassignment:
    """Une identité réconciliée : ancienne graphie → nouvelle, et sa nature.

    `fusion` = True quand la cible corrigée préexistait (deux fiches en une),
    False quand elle vient d'être créée (simple renommage). Labels figés à la
    réassignation : ils survivent au rollback d'un dry-run.
    """
    ancien: str
    nouveau: str
    fusion: bool


@dataclass(frozen=True)
class PassiveSource:
    """Une URL enregistrée comme source **passive** d'une épreuve déjà connue (#283).

    Ni une erreur, ni un import : rien n'a échoué, et rien n'a été ajouté au
    classement. C'est un fait à rapporter — même forme que `BatchFailure` (url,
    libellé, message) pour qu'un seul objet serve le SSE, le `--json` et le
    bilan texte de la CLI.

    Le message est figé ici, à l'endroit qui connaît le nom de l'épreuve : plus
    haut, le bilan de batch n'aurait plus que des URLs à recoller entre elles.
    """
    url: str
    course_name: str
    message: str


#: Taille de la tranche de résolution par lot (#706) : au-delà, une course
#: déclenche sa résolution d'athlètes avant la fin du scrape plutôt que
#: d'accumuler une file sans borne. Ordre de grandeur repris de l'audit
#: source (`research.md` de la feature #706) — un détail d'implémentation,
#: pas un critère d'acceptation.
_CHUNK_SIZE = 500


#: What a pending manual entry loses when a published line replaces it (#1906, #2112).
_TYPED_BY_HAND = {
    "rank_overall": None, "rank_category": None, "rank_gender": None, "total_time": None, "splits": None,
    "category": None, "team_name": None, "evidence_url": None, "is_pending_validation": False,
}


@dataclass(frozen=True)
class _PendingResolution:
    """Une ligne en attente de résolution d'athlète par lot (#706), mise en
    file plutôt que résolue immédiatement par `add()`.

    `participation` porte la ligne déjà appariée par dossard à réconcilier
    (chemin `_reconcile`) ; `None` pour une participation neuve à créer
    (chemin dossard neuf ou sans dossard — `bib` distingue les deux, `None`
    valant « sans dossard », pour rejouer `_match_without_bib`/les crédits
    une fois l'athlète connu).
    """
    scraped: ScrapedResult
    bib: str | None
    participation: Participation | None
    teammates: tuple[tuple[str, str], ...] | None = None
    reconcile_blocked: bool = False


def _team_of(scraped: ScrapedResult) -> tuple:
    """Lines of one race published under one team name, however it is cut in last and first name."""
    name = identity_key(import_fields.published_name(scraped))
    return scraped.event_name, scraped.event_date, scraped.event_type, scraped.is_relay, name


class _Persister:
    """Persiste les résultats scrapés en **upsert**, avec déduplication.

    Point de persistance unique des trois entrées (rescrape-db, import-sheet, web
    SSE). Deux clés d'appariement, par course :
      - le dossard, quand il existe (`uq_participation_bib`) ;
      - sinon la clé source de la ligne (`source_identity_key`, #896), en
        **multiset** — mais la mise à jour ne s'applique que si la clé n'a qu'une
        seule participation sur la course (cf. `add`).

    Une ligne appariée est **fusionnée prudemment** (`import_fields.merge_fields`) : la source
    ne réécrit que ses valeurs non vides. `athlete_id` échappe à cette fusion —
    seule la **réconciliation d'identité** (`_reconcile_resolved`, sur le chemin
    dossard) le réassigne, quand la clé source a changé, et jamais sur un
    résultat verrouillé par un admin (`athlete_locked`).
    """

    def __init__(
        self, db: Session, event_url: str, published: set, namesakes: Counter | None = None,
        namesake_clubs: dict[tuple, list[str | None]] | None = None, result_clubs: dict[tuple, list[str | None]] | None = None,
        team_lines: dict[tuple, list[tuple[str | None, str | None, str | None]]] | None = None,
        adult_lines: list[ScrapedResult] | None = None,
    ):
        self.db = db
        self._namesakes = namesakes or Counter()
        self._namesake_clubs = namesake_clubs or {}
        #: Clubs of the lines published with a time or a rank, per name.
        self._result_clubs = result_clubs or {}
        #: (club, bib, source key) of the published lines, per team name: see `_team_of`.
        self._team_lines = team_lines or {}
        self._adult_lines = adult_lines or []
        # Source key per bib stored before this scrape, held entries included (#2212).
        self._stored_bibs: dict[int, dict[str, str | None]] = {}
        # Hand-typed results no line writes on (#2112), left out of every matching index.
        self._held: dict[int, list[Participation]] = {}
        # Bibs whose published line is not stored because such a result takes its place.
        self._held_bibs: defaultdict[int, set[str]] = defaultdict(set)
        # Pending entries a composed relay has already left a line to (#2097).
        self._awaited: set[int] = set()
        self.event_url = event_url
        #: Couples (URL, identité publiée) du lot, dont dépend le sort d'une ligne absorbée.
        self._published = published
        # Empreintes des personnes opposées (#334), lues une fois : chaque ligne se teste en mémoire.
        self._opposed: set[str] = opposition_repository.all_hashes(db)
        self._by_bib: dict[int, dict[str, Participation]] = {}
        self._added_bibs: dict[int, set[str]] = {}
        self._duplicate_bibs: Counter[int] = Counter()
        self._excluded_ranks: defaultdict[int, set[int]] = defaultdict(set)
        # Lignes sans dossard par clé source (#896) : une ligne réattribuée par un
        # admin se retrouve ainsi sans que sa fiche d'origine soit recréée.
        self._without_bib: dict[int, dict[str | None, list[Participation]]] = {}
        self._teams_without_bib: dict[int, dict[str, list[Participation | None]]] = {}
        # Garde des relais découpés (#895, FR-010) : un coureur ne figure qu'une
        # fois par course. Les ids couvrent la base, les clés d'identité les
        # équipiers de ce scrape, qui n'ont pas encore d'id quand on décide.
        self._present_ids: dict[int, set[int]] = {}
        self._reserved_keys: dict[int, set[IdentityKey]] = {}
        # Lignes à découper, résolues après toutes les autres lignes de la course
        # (`finalize`) : la garde voit ainsi chaque coureur de la course, quelle
        # que soit la tranche où il apparaît.
        self._pending_splits: dict[int, list[_PendingResolution]] = {}
        # Stored bibless rows a line of this scrape has already matched or counted.
        self._used: set[int] = set()
        # Bibless pending entries, as they were before this scrape.
        self._entry_ids: dict[int, set[int]] = {}
        # Hand-typed youth entries already given their published line, before it is resolved.
        self._served_entries: set[int] = set()
        self._courses: dict[int, Course] = {}
        self._reached_by_active: set[int] = set()
        #: Changements de club et de genre, appliqués une fois par `finalize` (#980).
        self._athlete_updates: dict[int, tuple[Athlete, dict[str, str]]] = {}
        # Cache de résolution de course par lot (#759) : sans lui, `add()`
        # rappelle `mapping.get_or_create_course` (3 requêtes DB minimum) à
        # chaque participation, même quand tout le lot appartient à la même
        # course — mesuré à ~7000 requêtes sur une course à 2396 participants.
        # Clé = les deux axes dont dépend la course résolue : la réconciliation
        # par URL (`provider`, `source_url`) et l'identité stricte
        # (`uq_course_identity` : nom, date, type, relais) — une seule URL peut
        # faire fan-out sur plusieurs heats au sein d'un même lot (#156), donc
        # `(provider, url)` seul collapserait des courses distinctes.
        self._course_resolutions: dict[tuple, mapping.CourseResolution] = {}
        # Identités d'épreuves absorbées par fusion, lues une fois par lot (#983).
        self._absorbed: dict[tuple, Course | None] = {}
        self._ignored: dict[tuple[str, int], tuple[PassiveSource, Course]] = {}
        # Résolution par lot (#706) : lignes en attente et participations
        # connues d'une course, par `course_id` — `_participations` remplace
        # le second `list_for_course` de `write_courses()` (cf. `_index_course`).
        self._pending: dict[int, list[_PendingResolution]] = {}
        self._participations: dict[int, list[Participation]] = {}
        self.imported = 0
        self.updated = 0
        self.skipped = 0
        self.reconciled = 0
        self.challenges = 0
        self.reassignments: list[Reassignment] = []
        # Fiches qui ont perdu un résultat par réconciliation : leur verdict du club se recalcule (#1206).
        self._previous_athlete_ids: set[int] = set()
        # Lignes dont le repli d'identité a trouvé plusieurs fiches (#908) : une
        # fiche est créée, rien n'est deviné, l'admin tranche.
        self.ambiguous_identities: list[dict] = []
        # Fiches d'homonyme créées parce qu'une fiche portait déjà un autre dossard
        # de la même épreuve individuelle (#967).
        self.homonyms_created: list[dict] = []
        self._bibs_by_athlete: dict[int, dict[int, set[str]]] = {}
        # Clé d'identité publiée pour chaque dossard de ce scrape : un dossard
        # d'une fiche ne signale un homonyme que s'il court encore sous ce nom.
        self._bib_keys: dict[int, dict[str, IdentityKey]] = {}
        # Fiches créées par `_athlete_for_bib` (homonyme ou principale d'une clé
        # trouvée par repli) : s'y rattacher est une création, pas une fusion.
        self._created_for_bibs: set[int] = set()
        # Signal de club (#1209) : alias lus une fois, et l'homonyme choisi pour
        # chaque couple (clé d'identité, club) de ce scrape.
        self._club_aliases: dict[str, str] = club_alias_repository.canonical_map(db)
        self._club_homonyms: dict[tuple[IdentityKey, str], Athlete] = {}
        # Dédup par `id` de source, pas par ligne scrapée : `add` résout l'épreuve
        # une fois par participant, un classement de 250 lignes rendrait sinon
        # 250 fois la même phrase et ferait compter 250 sources pour une.
        self._passive: dict[int, PassiveSource] = {}
        self._youth = youth_anonymity.ClubYouth(db)
        #: (course, bib, published key) of the rows anonymised as youth (#1906).
        self.masked_youth: list[tuple[int, str, str]] = []
        self._replaced_records: set[int] = set()
        #: Names the scrape gave each race, which may say youth when the stored one does not.
        self._heat_names: defaultdict[int, set[str]] = defaultdict(set)

    @property
    def passive_sources(self) -> list[PassiveSource]:
        """Les sources passives rencontrées, dans l'ordre de première rencontre.

        S'y ajoutent les URL ignorées après fusion quand aucune ligne n'a rejoint
        une épreuve, ou quand la cible dont c'est la source active n'est pas
        atteinte : sans cela, elle se figerait sans un mot (#1898).
        """
        silent = [
            notice for (url, _), (notice, target) in self._ignored.items()
            if not self._courses or (target.id not in self._courses and target.source_url == url)
        ]
        return [*self._passive.values(), *silent]

    def reads_last(self, scraped: ScrapedResult) -> bool:
        return not scraped.bib_number and normalize_club(scraped.club) in self._youth.labels.ambiguous

    def reached(self, course_id: int) -> bool:
        """Vrai si au moins une ligne a rejoint cette épreuve."""
        return course_id in self._courses

    def courses_summary(self) -> list[dict]:
        """Résumé des courses touchées, dans l'ordre où elles ont été rencontrées
        (Python 3.7+ : ordre d'insertion du dict).

        Alimente le SSE `done` : le front en tire des liens « Voir les
        résultats » (#135). Ordre stable → boutons stables entre deux imports.
        """
        return [
            {
                "id": c.id, "name": c.name,
                "event_type": c.event_type, "is_relay": bool(c.is_relay),
            }
            for c in self._courses.values()
        ]

    def _index_course(self, course_id: int) -> None:
        """Charge et indexe une fois les participations de la course (une requête)."""
        if course_id in self._by_bib:
            return
        rows = participation_repository.list_for_course(self.db, course_id)
        self._stored_bibs[course_id] = {
            row.bib_number: import_fields.stored_source_key(row) for row in rows if row.bib_number
        }
        self._held[course_id] = [row for row in rows if self._holds(self._courses[course_id], row)]
        held_ids = {row.id for row in self._held[course_id]}
        matchable = [row for row in rows if row.id not in held_ids]
        by_bib: dict[str, Participation] = {}
        without: dict[str | None, list[Participation]] = {}
        for row in matchable:
            if row.bib_number:
                by_bib[row.bib_number] = row
            else:
                without.setdefault(import_fields.stored_source_key(row), []).append(row)
        self._by_bib[course_id] = by_bib
        # Relais attribués sans dossard (#894) : appariés par nom d'équipe, la
        # fiche de l'équipe ayant disparu au profit des équipiers.
        teams: dict[str, list[Participation]] = {}
        for row in matchable:
            if not row.bib_number and row.teammate_links and row.team_name:
                teams.setdefault(import_fields.team_key(row.team_name), []).append(row)
        # Plusieurs relais composés sous le même nom : on ne devine pas lequel
        # correspond à une ligne publiée, chacune consomme une place sans rien
        # mettre à jour (même règle que le multiset sans dossard).
        self._teams_without_bib[course_id] = {
            key: team_rows if len(team_rows) == 1 else [None] * len(team_rows)
            for key, team_rows in teams.items()
        }
        self._present_ids[course_id] = {row.athlete_id for row in rows} | {
            link.athlete_id for row in rows for link in row.teammate_links
        }
        self._reserved_keys[course_id] = set()
        self._added_bibs[course_id] = set()
        self._without_bib[course_id] = without
        self._entry_ids[course_id] = {
            row.id for row in matchable
            if not (row.bib_number or row.teammate_links or row.is_rejected) and row.is_pending_validation
        }
        # `write_courses()` réutilise cette liste (#706) au lieu d'un second
        # `list_for_course` : les créations de ce scrape s'y ajoutent au fil de
        # `_resolve_pending`, les mises à jour mutent les objets déjà dedans.
        self._participations[course_id] = list(rows)
        bibs_by_athlete: dict[int, set[str]] = {}
        for row in rows:
            if row.bib_number:
                bibs_by_athlete.setdefault(row.athlete_id, set()).add(row.bib_number)
        self._bibs_by_athlete[course_id] = bibs_by_athlete
        self._bib_keys[course_id] = {}

    def _holds(self, course: Course, row: Participation) -> bool:
        """Vrai pour une saisie manuelle validée, ou un relais qu'un admin a composé
        sur une saisie en attente (#2097)."""
        composed = (
            row.teammate_links and row.is_pending_validation and not row.is_rejected
            and participation_repository.is_human_attributed(self.db, row.id)
        )
        return bool(composed or import_fields.is_validated_entry(row))

    def _held_by_entry(self, course_id: int, bib: str | None, scraped: ScrapedResult) -> bool:
        """Vrai si la ligne publiée est celle d'une saisie protégée : même dossard,
        sinon même nom. Sous un autre dossard, seul un nom publié une fois désigne
        la personne ; deux homonymes ont chacun leur résultat."""
        entries = self._held[course_id]
        course = self._courses[course_id]
        youth = self._youth.is_youth_row(course, scraped.category, [scraped.event_name])
        if not youth and self._youth.is_youth_row(course, None):
            # The line is skipped, but its adult category must reach an entry typed without one, or
            # the race name alone makes it a youth and anonymises it. A typed category stays.
            for row in entries:
                # Another bib under another club is another person: the entry stays judged as a youth.
                other = bib and row.bib_number and row.bib_number != bib and import_fields.is_other_club(
                    row.club, scraped.club, self._club_aliases, youth=True
                )
                if (
                    not (row.category or other) and import_fields.names_entry(row, scraped)
                    and (bib and row.bib_number == bib or self._namesakes[import_fields.namesake_key(scraped)] == 1)
                ):
                    row.category = scraped.category
        # Entries that took the label of their own line, which names no club.
        relabelled: set[int] = set()
        if youth:
            # Youth anonymity (#1906) comes before another club's entry of the same person.
            for row in [r for r in entries if not self._youth.club_entry(r)]:
                same_bib = bib and row.bib_number == bib
                names = (same_bib or not (bib and row.bib_number)) and import_fields.names_entry(row, scraped)
                label = names and self._youth.tcn_label_of(scraped)
                if label:
                    # The source puts this youth in the club: the entry takes that label, nothing else.
                    # A name published twice, or a bib line already counted, may be somebody else.
                    key = import_fields.namesake_key(scraped)
                    somebody_else = not same_bib and (self._namesakes[key] > 1 or any(
                        club != scraped.club and not self._youth.labels.counts_by_label(club)
                        and not import_fields.is_other_club(row.club, club, self._club_aliases, youth=youth)
                        for club in self._namesake_clubs.get(key, ())
                    ) or bool(bib and not row.bib_number and bib in self._by_bib[course_id])
                        # The line already has its row or its own entry, or the entry's name order is published apart.
                        or bool(bib is None and self._without_bib[course_id].get(key[-1]))
                        or any(other is not row and bib and other.bib_number == bib for other in entries)
                        or (import_fields.stored_source_key(row) != key[-1]
                            and self._namesakes[(*key[:-1], import_fields.stored_source_key(row))] > 0))
                    if not somebody_else:
                        row.club = label
                        # The TCN line read next has to see the record attached to the club.
                        self.db.flush()
                # An anonymised row names nobody any more: its bib is all that designates it.
                elif same_bib and youth_anonymity.is_anonymised(row):
                    self._release(course_id, row)
                elif (
                    names and (same_bib or self._only_result_of_its_name(course_id, row, bib, scraped))
                    and self._youth.keeps_names(course, scraped, row.id)
                ):
                    # An empty label too: « Non licencié » left on a licensee would anonymise them.
                    row.club = youth_anonymity.written(scraped.club)
                    self.db.flush()
                    relabelled.add(row.id)
                elif names and same_bib:
                    self._release(course_id, row)
                elif names and not (
                    row.category
                    or import_fields.is_other_club(row.club, scraped.club, self._club_aliases, youth=True)
                    or self._has_adult_line(row, scraped)
                ):
                    # It stays protected: without this, a race whose name says nothing never judges it.
                    row.category = scraped.category
        else:
            # An anonymised entry protects nobody: its bib goes back to the published line.
            for row in [r for r in entries if bib and r.bib_number == bib and youth_anonymity.is_anonymised(r)]:
                self._release(course_id, row)
        at_bib = next((row for row in entries if bib and row.bib_number == bib), None)
        if at_bib is not None:
            if import_fields.names_entry(at_bib, scraped):
                self._bib_keys[course_id][bib] = import_fields.identity_key(scraped)
                self._served_entries.add(at_bib.id)
            elif not self._is_opposed(scraped):
                # The entry stays unserved: its own line may come under another bib.
                self._held_bibs[course_id].add(bib)
            return True
        if bib and (bib in self._by_bib[course_id] or self._namesakes[import_fields.namesake_key(scraped)] > 1):
            return False
        for row in entries:
            if row.id in self._served_entries or not import_fields.names_entry(row, scraped):
                continue
            if self._another_persons_line(row, scraped, youth=youth):
                continue
            if row.teammate_links and self._pending_entry_awaits(course_id, import_fields.source_key(scraped)):
                continue
            if youth and row.id not in relabelled and not self._youth.club_entry(row):
                label = self._youth.tcn_label_of(scraped)
                if not label:
                    continue  # both stay anonymous, each on its own row, from the first reading
                row.club = label
                self.db.flush()
            elif not youth and not row.category and self._youth.is_youth_row(course, None):
                row.category = scraped.category
            self._served_entries.add(row.id)
            if bib and row.bib_number:
                # Deux dossards pour un nom : la saisie s'est trompée, ou ce sont deux personnes.
                self._held_bibs[course_id].add(bib)
            return True
        return False

    def _only_result_of_its_name(
        self, course_id: int, row: Participation, bib: str | None, scraped: ScrapedResult
    ) -> bool:
        """Without a common bib, a line is an entry's only when nothing else can be its owner."""
        return not (
            is_significant_club(row.club)
            or youth_anonymity.is_adult_category(row.category)
            or len(self._namesake_clubs.get(import_fields.namesake_key(scraped), ())) > 1
            or bib in self._by_bib[course_id]
            or any(o is not row and import_fields.names_entry(o, scraped) for o in self._participations[course_id])
        )

    def _has_adult_line(self, row: Participation, scraped: ScrapedResult) -> bool:
        """An adult line of the heat may be the entry's own: same bib, or a compatible club."""
        heat = import_fields.namesake_key(scraped)[:-1]
        return any(
            (line.bib_number and line.bib_number == row.bib_number
             or not import_fields.is_other_club(row.club, line.club, self._club_aliases, youth=True))
            and import_fields.namesake_key(line)[:-1] == heat and import_fields.names_entry(row, line)
            for line in self._adult_lines
        )

    def _another_persons_line(self, row: Participation, scraped: ScrapedResult, *, youth: bool) -> bool:
        """A name match gives way to another club, or to a line published in the stored name order.
        A line without a club also gives way to one of the same name published under the entry's
        club, whichever the source publishes first."""
        if import_fields.is_other_club(row.club, scraped.club, self._club_aliases, youth=youth):
            return True
        stored = import_fields.stored_source_key(row)
        key = import_fields.namesake_key(scraped)
        no_club = is_placeholder_club if youth else import_fields.is_clubless
        if no_club(scraped.club) and any(
            not no_club(club) and not no_club(row.club)
            and not import_fields.is_other_club(row.club, club, self._club_aliases, youth=youth)
            for club in self._namesake_clubs.get(key, ())
        ):
            return True
        return stored != key[-1] and self._namesakes[(*key[:-1], stored)] > 0

    def _under_club_of(self, row: Participation, club: str | None) -> bool:
        return import_fields.is_clubless(club) == import_fields.is_clubless(row.club) and not (
            import_fields.is_other_club(row.club, club, self._club_aliases, youth=False)
        )

    def _left_to_its_club(self, row: Participation | None, scraped: ScrapedResult) -> bool:
        """Another line of the name is published under the composed relay's club, this one is not."""
        if row is None or self._under_club_of(row, scraped.club):
            return False
        clubs = self._namesake_clubs.get(import_fields.namesake_key(scraped), ())
        return any(self._under_club_of(row, club) for club in clubs)

    def _renumber_composed_relay(self, course_id: int, bib: str, scraped: ScrapedResult) -> None:
        """A composed relay is only found by its team name while it has no bib: it takes the one
        its line now carries, when a single new bib under its club can be that line (#2212)."""
        name = import_fields.team_key(import_fields.published_name(scraped))
        teams = self._teams_without_bib[course_id].get(name)
        if not teams or len(teams) != 1 or teams[0] is None:
            return
        row = teams[0]
        stored = self._stored_bibs[course_id]
        if (
            row.is_rejected or bib in stored or bib in self._added_bibs[course_id]
            or not self._under_club_of(row, scraped.club)
        ):
            return
        # Two towns are not "another club" for `_under_club_of`: a bib needs the very same club.
        if not import_fields.is_clubless(row.club) and (
            canonical_club_key(row.club, self._club_aliases) != canonical_club_key(scraped.club, self._club_aliases)
        ):
            return
        # A bib stored under another name is as new as an unknown one; `None` is a line still without bib.
        if {
            other for club, other, key in self._team_lines.get(_team_of(scraped), ())
            if self._under_club_of(row, club) and (other is None or other not in stored or stored[other] != key)
        } != {bib}:
            return
        teams.clear()
        key = import_fields.stored_source_key(row)
        self._without_bib[course_id][key] = [r for r in self._without_bib[course_id].get(key, []) if r is not row]
        participation_repository.update(self.db, row, flush=False, bib_number=bib)
        self._by_bib[course_id][bib] = row
        self._bibs_by_athlete[course_id].setdefault(row.athlete_id, set()).add(bib)

    def _spare_club_duplicates(self, course: Course, scraped: ScrapedResult) -> None:
        """A line without a club never rewrites the member's club row already stored beside a
        validated entry (an earlier duplicate), when the one club line of that name is the entry's."""
        clubs = self._namesake_clubs.get(import_fields.namesake_key(scraped), ())
        club_lines = [club for club in clubs if not import_fields.is_clubless(club)]
        if len(club_lines) != 1 or self._youth.is_youth_row(course, scraped.category, [scraped.event_name]):
            return

        def same_club(one: str | None, other: str | None) -> bool:
            return not import_fields.is_clubless(one) and not import_fields.is_other_club(
                one, other, self._club_aliases, youth=False
            )

        entries = {
            row.athlete_id: row.club for row in self._held[course.id]
            if import_fields.names_entry(row, scraped) and same_club(row.club, club_lines[0])
            # The entry leaves a line in the swapped name order to the one in its own.
            and not self._another_persons_line(row, replace(scraped, club=club_lines[0]), youth=False)
        }
        key = import_fields.source_key(scraped)
        rows = self._without_bib[course.id].get(key, [])
        kept = [
            row for row in rows
            if row.athlete_locked or row.athlete_id not in entries or not same_club(row.club, entries[row.athlete_id])
        ]
        if len(kept) != len(rows):
            self._without_bib[course.id][key] = kept

    def _release(self, course_id: int, row: Participation) -> None:
        """Give a held entry back to the normal flow."""
        self._held[course_id].remove(row)
        if row.bib_number:
            self._by_bib[course_id][row.bib_number] = row
        else:
            key = import_fields.stored_source_key(row)
            self._without_bib[course_id].setdefault(key, []).append(row)

    def _pending_entry_awaits(self, course_id: int, source_key: str | None) -> bool:
        """A composed relay leaves one line to each pending entry of the same name (#2097)."""
        rows = [*self._without_bib[course_id].get(source_key, []), *(
            row for row in self._by_bib[course_id].values() if import_fields.stored_source_key(row) == source_key
        )]
        for row in rows:
            if row.id not in self._awaited and row.is_pending_validation and not (row.is_rejected or row.teammate_links):
                self._awaited.add(row.id)
                return True
        return False

    def _bibless_rows(self, course_id: int, scraped: ScrapedResult) -> list[Participation]:
        """The stored bibless rows a published line may be matched to. A pending entry is compared
        by club as a validated one (#2143), and so is every row beside it; the entry comes first
        among namesakes."""
        rows = self._without_bib[course_id].get(import_fields.source_key(scraped), [])
        entries = self._entry_ids[course_id]
        if not any(row.id in entries for row in rows):
            return rows
        youth = self._youth.is_youth_row(self._courses[course_id], scraped.category, [scraped.event_name])
        mine = [row for row in rows if not self._another_persons_line(row, scraped, youth=youth)]
        alike = [row for row in mine if import_fields.is_clubless(row.club) == import_fields.is_clubless(scraped.club)]
        published = self._namesake_clubs.get(import_fields.namesake_key(scraped), ())
        if not any(row.id in entries for row in mine):
            # A row naming no club is left to the line that still publishes none.
            if import_fields.is_clubless(scraped.club) or not any(map(import_fields.is_clubless, published)):
                return sorted(mine, key=lambda row: row not in alike)
            return alike
        lost = []
        if import_fields.is_clubless(scraped.club):
            # A row whose club no line publishes any more may be this one, its club lost by the source.
            lost = [
                row for row in mine if row.id not in entries and row not in alike and not any(
                    not import_fields.is_clubless(club)
                    and not import_fields.is_other_club(row.club, club, self._club_aliases, youth=youth)
                    for club in published
                )
            ]
        # Failing a row of its own kind, the line is the entry's rather than a counted namesake.
        return sorted(alike + lost or [row for row in mine if row.id in entries], key=lambda row: row.id not in entries)

    def _count_without_bib(self, course_id: int, scraped: ScrapedResult) -> bool:
        """Namesakes without a bib are only counted: a line uses up one stored row, if any is left."""
        for row in self._bibless_rows(course_id, scraped):
            if row.id not in self._used:
                self._used.add(row.id)
                return True
        return False

    def _upsert(self, existing: Participation, scraped: ScrapedResult) -> None:
        """Fusionne prudemment une ligne appariée. Compte `updated` ou `skipped`."""
        if existing.is_pending_validation and not existing.is_rejected:
            if import_fields.awaits_result(existing, scraped):
                self.skipped += 1
                return
            # Une saisie en attente est remplacée : rien de tapé à la main ne survit.
            participation_repository.update(self.db, existing, **_TYPED_BY_HAND)
        fields = import_fields.participation_fields(
            scraped, athlete_id=existing.athlete_id, course_id=existing.course_id
        )
        changes = import_fields.merge_fields(existing, fields)
        changes.update(import_fields.non_finisher_overrides(existing, scraped, fields))
        status = import_fields.resolve_status(existing, scraped, changes)
        if status != existing.status:
            changes["status"] = status
        # La clé source suit la ligne sans faire compter un résultat « mis à jour ».
        source_key = changes.pop("source_identity_key", None)
        if changes:
            self.updated += 1
        else:
            self.skipped += 1
        if source_key is not None:
            changes["source_identity_key"] = source_key
        if changes:
            # Parti au flush de fin de tranche ou de `finalize` (#1503).
            participation_repository.update(self.db, existing, flush=False, **changes)

    def _note_passive(self, course: Course, source: CourseSource) -> None:
        """Retient une source passive **une fois**, et rédige le message qui la nomme.

        Le message dit trois choses parce qu'il en faut trois pour être
        actionnable : l'épreuve qui a absorbé l'URL, la raison pour laquelle le
        classement affiché ne change pas, et qui peut décider l'inverse (#285).
        """
        if source.id in self._passive:
            return
        self._passive[source.id] = PassiveSource(
            url=source.url,
            course_name=course.name,
            message=(
                f"Cette URL est enregistrée comme source secondaire de "
                f"« {course.name} », dont les résultats affichés viennent d'un autre "
                f"chronométreur. Un administrateur peut la rendre principale."
            ),
        )

    def add(self, scraped: ScrapedResult) -> None:
        # Jamais de résolution sur une identité vide (`-`, clé normalisée vide,
        # #907) ni sur un nom masqué constant (« Anonymous », « XXX XXX », #897) :
        # toutes ces lignes, épreuves et événements confondus, fusionnaient sur
        # une seule fiche.
        published = import_fields.published_name(scraped)
        nameless = (
            is_masked_name(published)
            or athlete_identity_keys(scraped.athlete_name, scraped.athlete_firstname)[0] is None
        )
        opposed = not nameless and self._is_opposed(scraped)
        if (nameless or opposed) and not scraped.bib_number:
            logger.warning(
                "Row with a masked or empty name and no bib skipped: %s (%s)",
                scraped.event_name, scraped.source_url or self.event_url,
            )
            self.skipped += 1
            return
        cache_key = (
            scraped.provider,
            scraped.source_url or self.event_url,
            scraped.event_name,
            scraped.event_date,
            scraped.event_type,
            scraped.is_relay,
        )
        absorbed_key = (*cache_key, scraped.published_identity)
        if absorbed_key not in self._absorbed:
            absorbed = self._absorbed[absorbed_key] = mapping.absorbing_course(
                self.db, scraped, self.event_url, self._published
            )
            if absorbed:
                logger.info(
                    "Rows of a merged course ignored: %s (%s)",
                    scraped.event_name, scraped.source_url or self.event_url,
                )
        absorbed = self._absorbed[absorbed_key]
        if absorbed:
            # Ni recréée, ni versée dans la cible (#983) : ni course résolue, ni
            # source rattachée. Le message ne sert que si le lot entier est ignoré.
            url = scraped.source_url or self.event_url
            self._ignored.setdefault((url, absorbed.id), (PassiveSource(
                url=url,
                course_name=absorbed.name,
                message=(
                    f"Des résultats publiés par cette URL appartiennent à une épreuve absorbée "
                    f"dans « {absorbed.name} » par une fusion : ils n'ont pas été enregistrés."
                ),
            ), absorbed))
            self.skipped += 1
            return
        resolution = self._course_resolutions.get(cache_key)
        if resolution is None:
            resolution = self._resolve_locked_course(scraped)
            self._course_resolutions[cache_key] = resolution
        course = resolution.course
        if resolution.passive_source is not None:
            self._note_passive(course, resolution.passive_source)
        elif course.id not in self._reached_by_active:
            self._reached_by_active.add(course.id)
            # Constat de la machine, réécrit à chaque passage (#993) de la source active :
            # une source passive ne sait pas toujours reconnaître ce format.
            course.ranked_by_laps = scraped.ranked_by_laps
        self._courses[course.id] = course
        self._heat_names[course.id].add(scraped.event_name)
        self._excluded_ranks[course.id] |= scraped.excluded_ranks
        self._index_course(course.id)
        bib = scraped.bib_number or None
        if self._held[course.id] and self._held_by_entry(course.id, bib, scraped):
            self._youth.keep(course.id, scraped)
            if scraped.rank_overall:
                self._excluded_ranks[course.id].add(scraped.rank_overall)
            self.skipped += 1
            return
        # A secondary source would hide the relay from the active one, which would add it again.
        if bib and resolution.passive_source is None and (scraped.is_relay or course.is_relay):
            self._renumber_composed_relay(course.id, bib, scraped)
        if bib is None and self._held[course.id] and import_fields.is_clubless(scraped.club):
            self._spare_club_duplicates(course, scraped)
        decision = youth_anonymity.Decision(scraped)
        youth_entry = None  # the hand-typed youth entry this bibless line belongs to
        if not opposed:
            youth = self._youth.is_youth_row(course, scraped.category, [scraped.event_name])
            stored = (
                self._by_bib[course.id].get(bib) if bib
                else self._entry_without_bib(course.id, scraped, youth=youth)
            )
            # A composed relay is keyed by its first teammate: only its team name finds it (#2085).
            team_rows = None
            if bib is None and stored is None and (scraped.is_relay or course.is_relay):
                team_rows = self._teams_without_bib[course.id].get(
                    import_fields.team_key(import_fields.published_name(scraped))
                )
                if team_rows and team_rows[-1] is not None and self._youth.club_entry(team_rows[-1]):
                    stored = team_rows[-1]
            decision = self._youth.apply(
                course, scraped, stored,
                same_line=stored is not None and import_fields.stored_source_key(stored) == import_fields.source_key(scraped),
                active=resolution.passive_source is None,
            )
            if bib is None and stored is not None:
                if youth:
                    youth_entry = stored
                if decision.untouched:
                    if scraped.rank_overall:
                        self._excluded_ranks[course.id].add(scraped.rank_overall)
                    # This line was the entry's own: a second namesake still gets its row.
                    if self._youth.labels.counts_by_label(scraped.club):
                        # A composed entry found by its first teammate frees its team slot too.
                        own_team = self._teams_without_bib[course.id].get(import_fields.team_key(stored.team_name))
                        if own_team and own_team[-1] is stored:
                            own_team.pop()
                        if team_rows is None:
                            self._match_without_bib(course.id, scraped)
                    self.skipped += 1
                    return
                self._served_entries.add(stored.id)
            if decision.row.youth_masked:
                if bib is None:
                    if scraped.rank_overall:
                        # The row is not stored: its rank must not read as a gap (#1222).
                        self._excluded_ranks[course.id].add(scraped.rank_overall)
                    self.skipped += 1
                    return
                self.masked_youth.append((course.id, bib, import_fields.source_key(scraped)))
            scraped = decision.row
        if nameless or opposed or scraped.youth_masked:
            # Le dossard est unique sur l'épreuve : l'identité se retrouve au rescrape.
            name = opposition_service.anonymous_name(course.id, bib, None)
            scraped = replace(scraped, athlete_name=name, athlete_firstname="")
            if scraped.youth_masked and scraped.teammates:
                scraped = replace(scraped, teammates=tuple(
                    (f"{name}-e{position}", "") if pair[0] == youth_anonymity.MASKED else pair
                    for position, pair in enumerate(scraped.teammates, start=1)
                ))
        if opposed:
            # Opposition (#334) : rien de ce qui désigne la personne n'est gardé, rangs et temps si.
            # Un relais qui la compte reste entier mais anonyme : son libellé la nomme, et le
            # découper ferait renaître ce libellé en fiche d'équipe dès qu'un découpage est refusé.
            scraped = replace(scraped, club="", category="", raw_data={}, team_name="", teammates=None)

        if bib is not None:
            added = self._added_bibs[course.id]
            if bib in added:
                # La source se contredit dans ce scrape : deux lignes, même
                # dossard. La 2e est perdue — anomalie de fiabilité.
                self.skipped += 1
                self._duplicate_bibs[course.id] += 1
                return
            self._bib_keys[course.id][bib] = import_fields.identity_key(scraped)
            existing = self._by_bib[course.id].get(bib)
            if existing is not None:
                added.add(bib)
                # Before any reconciliation or split: a line with no result must not change who the entry names.
                if import_fields.awaits_result(existing, scraped) and not scraped.youth_masked:
                    if scraped.status and not import_fields.names_entry(existing, scraped):
                        self._held_bibs[course.id].add(bib)
                    self.skipped += 1
                    return
                if decision.untouched:
                    if scraped.rank_overall:
                        # The published row is not stored: its rank must not read as a gap (#1222).
                        self._excluded_ranks[course.id].add(scraped.rank_overall)
                    self.skipped += 1
                    return
                if scraped.youth_masked:
                    self._previous_athlete_ids.update(
                        youth_anonymity.anonymise_published(self.db, existing, decision)
                    )
                if existing.teammate_links:
                    self._previous_athlete_ids.update(youth_anonymity.restore(self.db, existing, decision))
                if existing.teammate_links or existing.athlete_locked:
                    # Relais attribué à ses équipiers (#894), ou fiche choisie par
                    # un admin (#896) : l'identité scrapée n'est ni résolue ni
                    # réconciliée, seules les valeurs suivent.
                    self._upsert(existing, scraped)
                    return
                teammates = import_fields.proposed_teammates(scraped)
                if teammates is not None:
                    # Relais importé avant #895 : découpé au lieu d'être réconcilié.
                    # La garde #66 suit la ligne, pour le cas où le découpage
                    # serait refusé à la résolution (FR-010).
                    self._enqueue(
                        course.id, scraped, bib=bib, participation=existing, teammates=teammates,
                        reconcile_blocked=self._reconcile_blocked(scraped, existing),
                    )
                    return
                if (nameless or opposed or scraped.youth_masked) and self._keeps_anonymous(existing, scraped):
                    self._upsert(existing, scraped)
                    return
                # Deux axes indépendants sur une ligne appariée : l'identité
                # (`athlete_id`, #66) puis les valeurs (#68). La réconciliation
                # ne touche jamais aux valeurs, `_upsert` jamais à `athlete_id` —
                # les deux se rejouent dans `_resolve_pending`, une fois
                # l'athlète connu (#706, résolution par lot).
                if self._reconcile_blocked(scraped, existing):
                    # « BERGE | LOLA » → « LOLA BERGE |  » : refusé *avant*
                    # toute résolution, sinon une identité `(nom, "")` neuve
                    # serait mise en attente et créerait une fiche orpheline
                    # que le chemin web/SSE ne nettoie jamais (#66) — la
                    # garde doit trancher ici, pas après coup dans le lot.
                    self._upsert(existing, scraped)
                else:
                    self._enqueue(course.id, scraped, bib=bib, participation=existing)
                return
            # Dossard neuf : réservé tout de suite, sinon deux lignes neuves
            # du même scrape avec le même dossard passeraient toutes les deux
            # ce test (la résolution est différée, `_by_bib` ne les connaît
            # pas encore) et heurteraient `uq_participation_bib` à la création.
            added.add(bib)
        elif scraped.is_relay or course.is_relay:
            # `course.is_relay` : l'épreuve peut avoir été marquée relais à la
            # main, et `set_teammates` compose alors ses résultats.
            team_rows = self._teams_without_bib[course.id].get(import_fields.team_key(import_fields.published_name(scraped)))
            # A line that belongs to a youth entry is not the composed relay's.
            if team_rows and self._left_to_its_club(team_rows[-1], scraped):
                self._used.add(team_rows[-1].id)
            elif team_rows and not (youth_entry is not None and team_rows[-1] is not youth_entry):
                team_row = team_rows.pop()
                if team_row is not None:
                    self._used.add(team_row.id)  # a second team of the name never takes it back
                    self._upsert(team_row, scraped)
                else:
                    self.skipped += 1
                return

        if not bib:
            locked = self._locked_without_bib(course.id, scraped)
            if locked is not None:
                self._upsert(locked, scraped)
                return
        self._enqueue(
            course.id, scraped, bib=bib, participation=None,
            teammates=import_fields.proposed_teammates(scraped),
        )

    @staticmethod
    def _keeps_anonymous(existing: Participation, scraped: ScrapedResult) -> bool:
        """An anonymous record already on the row stays, whatever the format of its name; a
        record shared with another result is a past name collision, and is split."""
        athlete = existing.athlete
        return opposition_service.is_anonymous(athlete.prenom, athlete.nom) and (
            athlete.nom == scraped.athlete_name or len(athlete.participations) == 1
        )

    def masked_matches(self, event_date) -> list[tuple[int, str, int]]:
        """(record, published key, course) of the anonymised youth rows of that day."""
        by_course: dict[int, dict[str, int]] = {}
        matches = []
        for course_id, bib, key in self.masked_youth:
            if self._courses[course_id].event_date != event_date:
                continue
            if course_id not in by_course:
                by_course[course_id] = {
                    row.bib_number: row.athlete_id
                    for row in participation_repository.list_for_course(self.db, course_id)
                }
            if athlete_id := by_course[course_id].get(bib):
                matches.append((athlete_id, key, course_id))
        return matches

    def _is_opposed(self, scraped: ScrapedResult) -> bool:
        """La ligne désigne une personne opposée (#334) : elle-même, ou l'un des équipiers
        qu'un libellé de relais nomme."""
        if not self._opposed:
            return False
        labels = [
            import_fields.published_name(scraped), scraped.team_name,
            *(" ".join(pair) for pair in scraped.teammates or ()),
        ]
        hashes = opposition_service.named_hashes(*labels)
        for pair in ((scraped.athlete_name, scraped.athlete_firstname), *(scraped.teammates or ())):
            hashes |= identity_hashes(*pair)
        return not self._opposed.isdisjoint(hashes)

    def _enqueue(
        self, course_id: int, scraped: ScrapedResult, *, bib: str | None,
        participation: Participation | None,
        teammates: tuple[tuple[str, str], ...] | None = None,
        reconcile_blocked: bool = False,
    ) -> None:
        """Met une ligne en attente de résolution d'athlète (#706) au lieu de
        la résoudre immédiatement. Déclenche le lot dès que la tranche est
        pleine — le reliquat de chaque course se résout à `finalize()`."""
        item = _PendingResolution(
            scraped=scraped, bib=bib, participation=participation, teammates=teammates,
            reconcile_blocked=reconcile_blocked,
        )
        if teammates is not None:
            self._pending_splits.setdefault(course_id, []).append(item)
            return
        pending = self._pending.setdefault(course_id, [])
        pending.append(item)
        if len(pending) >= _CHUNK_SIZE:
            self._resolve_pending(course_id)

    def _resolve_pending(self, course_id: int) -> None:
        """Résout par lot toutes les lignes en attente d'une course (#706).

        Un aller-retour DB pour retrouver les athlètes déjà connus
        (`get_by_identity_keys_batch`), un pour le repli d'identité des lignes
        restées sans fiche (`find_fallback_matches`, #908), un pour créer les manquants
        (`create_batch`, dédupliqué par identité — deux lignes du même scrape
        pour un même athlète neuf ne créent qu'une fiche), un seul pour les
        participations neuves. Rejoue ensuite, ligne par ligne mais sans
        requête, exactement la logique de `add`/`_reconcile` d'origine.
        Une ligne d'un autre club qu'une fiche de membre part sur un homonyme
        (#1209, `_athlete_for_club`).
        """
        pending = self._pending.pop(course_id, [])
        if not pending:
            return
        # `autoflush` est coupé : les mises à jour en attente (tranche précédente,
        # `_upsert` faits dès `add`) partent ici en un `executemany` (#1503), avant
        # que `latest_club_dates` et `_club_routing` ne relisent les clubs.
        self.db.flush()

        # Une ligne source inchangée garde sa fiche : ni recherche ni repli pour elle.
        kept = [self._kept_record(course_id, item) if item.teammates is None else None for item in pending]
        pairs = [
            (item.scraped.athlete_name, item.scraped.athlete_firstname)
            for item, record in zip(pending, kept, strict=True) if record is None
        ]
        teammate_pairs = [pair for item in pending for pair in item.teammates or ()]
        pairs += teammate_pairs + [pair[::-1] for pair in teammate_pairs]
        found = athlete_repository.get_by_identity_keys_batch(self.db, [import_fields.pair_key(pair) for pair in pairs])
        unresolved = [
            key for key in dict.fromkeys(
                import_fields.identity_key(item.scraped)
                for item, record in zip(pending, kept, strict=True)
                if item.teammates is None and record is None
            )
            if key not in found
        ]
        # Une graphie absorbée par une fusion admin est une variante de la fiche
        # conservée (#908) : elle passe avant tout repli, et sous la même garde
        # (deux dossards d'une épreuve sont deux personnes, FR-008). Les équipiers
        # d'un relais la suivent aussi, dans les deux sens de lecture.
        teammate_keys = [
            key for pair in teammate_pairs for key in (import_fields.pair_key(pair), import_fields.pair_key(pair[::-1])) if key not in found
        ]
        found.update(athlete_alias_repository.get_by_keys_batch(self.db, teammate_keys))
        aliased = athlete_alias_repository.get_by_keys_batch(self.db, unresolved)
        unresolved = [key for key in unresolved if key not in aliased]
        fallback, ambiguous = athlete_repository.find_fallback_matches(self.db, unresolved)
        found.update(self._safe_fallbacks(course_id, pending, found, {**aliased, **fallback}))
        pending = [
            replace(item, teammates=import_fields.oriented_teammates(item.teammates, found))
            if item.teammates else item
            for item in pending
        ]
        decisions = self._split_decisions(course_id, pending, found)

        to_create: dict[IdentityKey, dict] = {}
        creation_order: list[IdentityKey] = []
        for item, teammates, record in zip(pending, decisions, kept, strict=True):
            if teammates is None and (item.reconcile_blocked or record is not None):
                continue
            if teammates is None:
                candidates = [
                    (import_fields.identity_key(item.scraped), mapping.athlete_creation_fields(item.scraped))
                ]
            else:
                # Un équipier ne reçoit ni le club ni le genre de l'équipe (#895) ;
                # la fiche au nom de l'équipe n'est jamais créée.
                candidates = [
                    (import_fields.pair_key(pair), {"nom": pair[0], "prenom": pair[1], "gender": "",
                                       "birth_date": None, "club": None})
                    for pair in teammates
                ]
            for key, fields in candidates:
                if key in found or key in to_create:
                    continue
                to_create[key] = fields
                creation_order.append(key)
        if creation_order:
            created_athletes, inserted_ids = athlete_repository.create_batch(
                self.db, [to_create[key] for key in creation_order]
            )
            found.update(zip(creation_order, created_athletes, strict=True))
            # Une fiche rendue sans avoir été insérée vient d'un import concurrent :
            # s'y rattacher est une fusion, pas une création (#981).
            created_keys = {
                key for key, athlete in zip(creation_order, created_athletes, strict=True)
                if athlete.id in inserted_ids
            }
        else:
            created_keys = set()
        self.ambiguous_identities.extend(
            {"course_id": course_id, "athlete_id": found[key].id, "candidate_ids": candidate_ids}
            for key, candidate_ids in ambiguous.items()
            if key in found
        )

        # Une seule requête par tranche, bornée aux fiches dont le club changerait.
        course_date = self._courses[course_id].event_date
        member_clubs, club_homonyms = self._club_routing(course_id, pending, decisions, kept, found)
        club_changes = {
            athlete.id
            for item, teammates, record in zip(pending, decisions, kept, strict=True)
            if teammates is None and not item.reconcile_blocked and item.scraped.club
            for athlete in [record or found[import_fields.identity_key(item.scraped)]]
            if self._club_of(athlete) != item.scraped.club and not athlete.club_locked
        }
        # Un homonyme repris par le signal de club suit la même garde de date (#965).
        club_changes.update(
            homonym.id for listed in club_homonyms.values() for homonym, _ in listed if not homonym.club_locked
        )
        club_changes.update(homonym.id for homonym in self._club_homonyms.values() if not homonym.club_locked)
        latest_clubs = athlete_repository.latest_club_dates(self.db, list(club_changes))

        creation_consumed: set[IdentityKey] = set()
        new_participation_fields: list[dict] = []
        new_participation_items: list[_PendingResolution] = []
        team_athletes: list[int] = []

        for item, teammates, record in zip(pending, decisions, kept, strict=True):
            if teammates is not None:
                self._apply_split(
                    course_id, item, [found[import_fields.pair_key(pair)] for pair in teammates],
                    team=found.get(import_fields.identity_key(item.scraped)),
                    new_fields=new_participation_fields, new_items=new_participation_items,
                    team_athletes=team_athletes,
                )
                continue
            if item.reconcile_blocked:
                self._upsert(item.participation, item.scraped)
                continue
            key = import_fields.identity_key(item.scraped)
            athlete = resolved = record or found[key]
            if record is None and item.participation is None and athlete.id in member_clubs:
                athlete = self._athlete_for_club(
                    course_id, item, athlete, member_clubs[athlete.id], club_homonyms.get(key, [])
                )
            if record is None and item.bib is not None:
                athlete = self._athlete_for_bib(course_id, item, athlete)
            created_for_bib = athlete is not resolved and athlete.id in self._created_for_bibs
            self._present_ids[course_id].add(athlete.id)
            club = None if is_placeholder_club(item.scraped.club) else item.scraped.club
            if (
                club and self._club_of(athlete) != club and not athlete.club_locked
                and (is_tcn(club) or not self._rereads_namesakes_clubs(course_id, item))
                and athlete_repository.club_is_current(course_date, latest_clubs.get(athlete.id))
            ):
                # Même règle que la branche « existant » de
                # `athlete_repository.resolve` — sans effet sur la ligne qui
                # vient de créer `athlete` (son club est déjà le sien).
                self._defer_update(athlete, club=club)
            gender = normalize_gender(item.scraped.gender)
            if gender and not self._gender_of(athlete):
                self._defer_update(athlete, gender=gender)

            is_creator = created_for_bib or (
                record is None and key in created_keys and key not in creation_consumed
            )
            if is_creator:
                creation_consumed.add(key)

            if item.participation is not None:
                self._reconcile_resolved(
                    item.scraped, item.participation, athlete, created=is_creator
                )
                self._upsert(item.participation, item.scraped)
                continue

            if item.bib is None:
                if not self._leaves_the_entry(course_id, item.scraped):
                    existing = self._match_without_bib(course_id, item.scraped)
                    if existing is not None:
                        self._upsert(existing, item.scraped)
                        continue
                    if self._count_without_bib(course_id, item.scraped):
                        self.skipped += 1
                        continue

            new_participation_fields.append(
                import_fields.participation_fields(item.scraped, athlete_id=athlete.id, course_id=course_id)
            )
            new_participation_items.append(item)

        if new_participation_fields:
            created_participations = participation_repository.create_batch(
                self.db, new_participation_fields
            )
            self._participations[course_id].extend(created_participations)
            for item, participation in zip(
                new_participation_items, created_participations, strict=True
            ):
                # `_added_bibs` est déjà à jour depuis `add` (réservé dès
                # l'enfilement, cf. commentaire associé) — seul `_by_bib` a
                # besoin de l'objet créé, indisponible avant la création.
                if item.bib is not None:
                    self._by_bib[course_id][item.bib] = participation
                self.imported += 1
        if team_athletes:
            # `autoflush` est coupé : sans ce flush, la purge lirait encore
            # l'ancien porteur d'un résultat repris sans autre changement.
            self.db.flush()
            athlete_repository.delete_orphans_among(self.db, team_athletes)

    def _athlete_for_bib(self, course_id: int, item: _PendingResolution, athlete: Athlete) -> Athlete:
        """La fiche d'un dossard : celle de son identité, sauf si un autre dossard
        de cette épreuve individuelle court déjà sous ce nom sur cette fiche (#967).

        Un coureur ne prend pas deux dossards sur une course individuelle : le
        second reçoit une fiche d'homonyme distinguée, que l'import ne visera plus
        par l'identité. Vaut pour un dossard neuf comme pour une correction de nom
        de la source (FR-008). Une fiche trouvée par repli (nom inversé ou
        concaténé) n'a pas la clé de la ligne : c'est alors la fiche principale de
        cette clé qui est créée, jamais un homonyme sans principale.
        """
        if not (self._yields_to_club_line(course_id, item) or self._races_twice(course_id, item, athlete)):
            self._bibs_by_athlete[course_id].setdefault(athlete.id, set()).add(item.bib)
            return athlete
        fields = mapping.athlete_creation_fields(item.scraped)
        if (athlete.last_name_key, athlete.first_name_key) != import_fields.identity_key(item.scraped):
            [principal], inserted = athlete_repository.create_batch(self.db, [fields])
            self._created_for_bibs.update(inserted)
            if not self._races_twice(course_id, item, principal):
                self._bibs_by_athlete[course_id].setdefault(principal.id, set()).add(item.bib)
                return principal
            athlete = principal
        homonym = athlete_repository.create_homonym(self.db, fields)
        self._created_for_bibs.add(homonym.id)
        self._bibs_by_athlete[course_id][homonym.id] = {item.bib}
        self.homonyms_created.append({
            "course_id": course_id, "bib": item.bib, "athlete_id": homonym.id, "homonym_of": athlete.id,
        })
        return homonym

    def _yields_to_club_line(self, course_id: int, item: _PendingResolution) -> bool:
        """A line naming no club, published under several bibs with a TCN one: the member's record
        is the latter's, whichever comes first (#2164)."""
        key = import_fields.namesake_key(item.scraped)
        return (
            not (self._courses[course_id].is_relay or item.scraped.is_relay)
            and is_placeholder_club(item.scraped.club) and self._namesakes[key] > 1
            and any(map(is_tcn, self._namesake_clubs.get(key, ())))
        )

    def _rereads_namesakes_clubs(self, course_id: int, item: _PendingResolution) -> bool:
        """A bibless name under several clubs, read again: the line is not routed to its namesake's
        record, so its club would overwrite whichever record the identity reaches."""
        if item.bib is not None or not self._without_bib[course_id].get(import_fields.source_key(item.scraped)):
            return False
        clubs = self._namesake_clubs.get(import_fields.namesake_key(item.scraped), ())
        return len({canonical_club_key(c, self._club_aliases) for c in clubs if not is_placeholder_club(c)}) > 1

    def _club_keys(self, athlete_ids: set[int]) -> dict[int, set[str]]:
        return mapping.club_keys(self.db, athlete_ids, self._club_aliases)

    def _club_routable(self, course_id: int, item: _PendingResolution) -> bool:
        """Vrai si le club de la ligne peut l'envoyer sur un homonyme (#1209). Une
        ligne sans dossard dont la clé source a déjà des résultats sur l'épreuve ne
        fait que mettre à jour ou sauter l'un d'eux : l'homonyme resterait vide."""
        club = item.scraped.club
        if (
            self._courses[course_id].is_relay or item.scraped.is_relay
            or is_placeholder_club(club) or not is_significant_club(club)
        ):
            return False
        return item.bib is not None or not self._bibless_rows(course_id, item.scraped)

    def _club_routing(
        self, course_id: int, pending: list[_PendingResolution], decisions: list,
        kept: list[Athlete | None], found: dict[IdentityKey, Athlete],
    ) -> tuple[dict[int, set[str]], dict[IdentityKey, list[tuple[Athlete, set[str]]]]]:
        """Ce que `_athlete_for_club` lit, en quelques requêtes par tranche (#1209) :
        les clubs des fiches de membre qu'une ligne d'un autre club pourrait viser,
        puis les homonymes de ces lignes avec leurs clubs."""
        # La fiche de membre se juge sur l'état d'avant l'import : les verdicts du
        # club ne se recalculent qu'en `finalize`. Une fiche qui devient membre par
        # cet import même est rattrapée par la revue `multi_club`.
        candidates = [
            (import_fields.identity_key(item.scraped), canonical_club_key(item.scraped.club, self._club_aliases))
            for item, teammates, record in zip(pending, decisions, kept, strict=True)
            if teammates is None and record is None and item.participation is None
            and not item.reconcile_blocked and self._club_routable(course_id, item)
        ]
        principals = {found[key].id for key, _ in candidates}
        if not principals:
            return {}, {}
        member_clubs = self._club_keys(athlete_repository.member_record_ids(self.db, principals))
        # Une fois par tranche, pas par ligne (#1970).
        self._emptied = set(member_clubs) - athlete_repository.with_results(self.db, member_clubs)
        foreign = {
            key for key, club_key in candidates
            if found[key].id in member_clubs and club_key not in member_clubs[found[key].id]
            and (key, club_key) not in self._club_homonyms
        }
        homonyms = athlete_repository.homonyms_of(self.db, foreign)
        clubs = self._club_keys({homonym.id for listed in homonyms.values() for homonym in listed})
        return member_clubs, {
            key: [(homonym, clubs[homonym.id]) for homonym in listed] for key, listed in homonyms.items()
        }

    def _athlete_for_club(
        self, course_id: int, item: _PendingResolution, athlete: Athlete, known_keys: set[str],
        homonyms: list[tuple[Athlete, set[str]]],
    ) -> Athlete:
        """La fiche d'une ligne publiée sous un autre club que ceux d'une fiche de
        membre (#1209) : l'homonyme de même nom qui porte déjà ce club, sinon un
        nouvel homonyme, jugé distinct d'office pour que la reprise ne le refusionne
        pas. Une fiche trouvée par variante ou par repli n'a pas la clé de la
        ligne : rien n'est décidé sur elle. Libellé sans club, ville ou libellé
        du club : la ligne reste sur la fiche de membre."""
        if not self._club_routable(course_id, item):
            return athlete
        club_key = canonical_club_key(item.scraped.club, self._club_aliases)
        identity = import_fields.identity_key(item.scraped)
        if club_key in known_keys or (athlete.last_name_key, athlete.first_name_key) != identity:
            return athlete
        routed = self._club_homonyms.get((identity, club_key))
        if routed is None:
            routed = next((homonym for homonym, clubs in homonyms if club_key in clubs), None)
        if routed is None and athlete.id in self._emptied:
            # Sans résultat, la fiche n'a plus de club qui désignerait une autre personne (#1970).
            return athlete
        if routed is None:
            routed = athlete_repository.create_homonym(self.db, mapping.athlete_creation_fields(item.scraped))
            ignored_athlete_pair_repository.create(
                self.db, athlete_id_a=athlete.id, athlete_id_b=routed.id, user_id=None
            )
            self._created_for_bibs.add(routed.id)
            self.homonyms_created.append({
                "course_id": course_id, "bib": item.bib, "athlete_id": routed.id, "homonym_of": athlete.id,
            })
        self._club_homonyms[(identity, club_key)] = routed
        return routed

    def _races_twice(self, course_id: int, item: _PendingResolution, athlete: Athlete) -> bool:
        """Vrai si `athlete` porte, sur cette épreuve individuelle, un autre dossard
        que ce scrape publie sous la même identité que la ligne. Un dossard absent
        du scrape (périmé) ou passé à un autre nom ne compte pas. Jamais sur un
        relais, où une même personne peut figurer plusieurs fois."""
        if self._courses[course_id].is_relay or item.scraped.is_relay:
            return False
        key = import_fields.identity_key(item.scraped)
        published = self._bib_keys[course_id]
        return any(
            bib != item.bib and published.get(bib) == key
            for bib in self._bibs_by_athlete[course_id].get(athlete.id, ())
        )

    def _kept_record(self, course_id: int, item: _PendingResolution) -> Athlete | None:
        """La fiche qu'une ligne source inchangée garde, sans résolution (#896).

        Même clé source qu'au dernier passage : la ligne reste sur la fiche de sa
        participation, même renommée, datée ou distinguée par un admin depuis.
        La résoudre recréerait l'ancienne graphie en fiche vide.
        """
        if item.participation is not None:
            same = import_fields.stored_source_key(item.participation) == import_fields.source_key(item.scraped)
            return item.participation.athlete if same else None
        if item.bib is not None:
            return None
        # Sans dossard, seulement si la ligne sera bien appariée ou comptée sur
        # une seule fiche : une ligne de plus que la base, ou une clé dont une
        # ligne a été réattribuée par un admin, se résout comme une ligne neuve,
        # sans quoi elle irait à la fiche choisie par l'admin.
        rows = self._bibless_rows(course_id, item.scraped)
        if (
            all(row.id in self._used for row in rows)
            or len({row.athlete_id for row in rows}) != 1
            or any(row.athlete_locked or row.teammate_links for row in rows)
        ):
            return None
        return rows[0].athlete

    def _safe_fallbacks(
        self, course_id: int, pending: list[_PendingResolution],
        direct: dict[IdentityKey, Athlete], fallback: dict[IdentityKey, Athlete],
    ) -> dict[IdentityKey, Athlete]:
        """Les rattachements par repli qui ne fusionnent pas deux personnes (#908).

        « THOMAS Martin » (dossard 1) et « MARTIN Thomas » (dossard 2) sur une
        même épreuve sont deux coureurs : un repli est écarté si sa fiche porte,
        sur l'épreuve, un dossard que ses propres lignes n'ont pas (participation
        connue, ou ligne de ce lot résolue en direct), ou si une autre clé y
        aboutit aussi. Comparer les dossards, et non la seule présence, garde le
        rescrape : la participation déjà rattachée porte celui de la ligne.
        """
        if not fallback:
            return fallback
        bibs_by_key: dict[IdentityKey, set[str | None]] = {}
        for item in pending:
            if item.teammates is None:
                bibs_by_key.setdefault(import_fields.identity_key(item.scraped), set()).add(item.bib)
        claimed: dict[int, set[str | None]] = {}
        for key, athlete in direct.items():
            claimed.setdefault(athlete.id, set()).update(bibs_by_key.get(key, ()))
        for participation in self._participations[course_id]:
            claimed.setdefault(participation.athlete_id, set()).add(participation.bib_number or None)
        targets = Counter(athlete.id for athlete in fallback.values())
        return {
            key: athlete for key, athlete in fallback.items()
            if targets[athlete.id] == 1 and claimed.get(athlete.id, set()) <= bibs_by_key.get(key, set())
        }

    def _split_decisions(
        self, course_id: int, pending: list[_PendingResolution],
        found: dict[IdentityKey, Athlete],
    ) -> list[tuple[tuple[str, str], ...] | None]:
        """Équipiers retenus par ligne, `None` si la ligne n'est pas découpée (#895).

        FR-010 : un équipier déjà présent sur la course (en base, ou réservé par
        une ligne de ce scrape, découpée ou non) laisse la ligne entière, qui suit
        alors le chemin d'avant #895.
        """
        present_ids = self._present_ids[course_id]
        reserved = self._reserved_keys[course_id]
        reserved.update(import_fields.identity_key(item.scraped) for item in pending if item.teammates is None)
        claimed_teams: set[str | None] = set()
        decisions = []
        for item in pending:
            teammates = item.teammates
            if teammates is not None:
                keys = [import_fields.pair_key(pair) for pair in teammates]
                ids = {found[key].id for key in keys if key in found}
                if (
                    len(set(keys)) != len(keys)
                    or reserved.intersection(keys) or present_ids & (ids - self._own_athlete(course_id, item))
                    or not self._bibless_team_claimable(course_id, item, found, claimed_teams)
                ):
                    teammates = None
                    reserved.add(import_fields.identity_key(item.scraped))
                else:
                    reserved.update(keys)
                    present_ids.update(ids)
            decisions.append(teammates)
        return decisions

    def _own_athlete(self, course_id: int, item: _PendingResolution) -> set[int]:
        """L'athlète que porte seule la ligne reprise : une épreuve importée en solo
        rattache le duo à son premier équipier, qui n'est pas « déjà présent » (#1254)."""
        existing = item.participation
        if existing is None:
            return set()
        others = (p for p in self._participations[course_id] if p is not existing)
        if any(p.athlete_id == existing.athlete_id for p in others):
            return set()
        return {existing.athlete_id}

    def _bibless_team_claimable(
        self, course_id: int, item: _PendingResolution,
        found: dict[IdentityKey, Athlete], claimed_teams: set[str | None],
    ) -> bool:
        """Faux si la fiche d'équipe d'une ligne sans dossard a des lignes sur la
        course sans qu'une seule puisse être reprise : découper créerait un
        résultat en double, là où le chemin d'avant #895 les compte (crédits).
        """
        if item.bib is not None or item.participation is not None:
            return True
        source_key = import_fields.source_key(item.scraped)
        rows = self._bibless_rows(course_id, item.scraped)
        if not rows:
            return True
        # Decided before the teammate records exist: an entry still waiting takes no teammates.
        if len(rows) == 1 and import_fields.awaits_result(rows[0], item.scraped) and not self._leaves_the_entry(
            course_id, item.scraped
        ):
            return False
        if len(rows) != 1 or rows[0].id in self._used or source_key in claimed_teams:
            return False
        claimed_teams.add(source_key)
        return True

    def _apply_split(
        self, course_id: int, item: _PendingResolution, teammates: list[Athlete], *,
        team: Athlete | None, new_fields: list[dict], new_items: list[_PendingResolution],
        team_athletes: list[int],
    ) -> None:
        """Rattache une ligne de relais découpée à ses équipiers (#895).

        Un résultat existant sans composition (importé avant #895, par dossard ou
        par sa fiche d'équipe) est repris sur place et sa fiche d'équipe devient
        candidate à la purge ; sinon la participation est créée composée.
        """
        scraped = replace(item.scraped, team_name=import_fields.published_name(item.scraped))
        ids = [athlete.id for athlete in teammates]
        self._present_ids[course_id].update(ids)
        existing = item.participation
        if existing is None and item.bib is None and not self._leaves_the_entry(course_id, item.scraped):
            existing = self._match_without_bib(course_id, item.scraped)
        if existing is None:
            fields = import_fields.participation_fields(scraped, athlete_id=ids[0], course_id=course_id)
            fields["teammate_ids"] = ids
            new_fields.append(fields)
            new_items.append(item)
            return
        team_athletes.append(existing.athlete_id)
        participation_repository.replace_teammates(self.db, existing, ids)
        existing.athlete = teammates[0]
        self._upsert(existing, scraped)

    def _reconcile_blocked(self, scraped: ScrapedResult, participation: Participation) -> bool:
        """Vrai si la réconciliation de cette ligne doit être refusée sans
        même résoudre d'athlète — jamais une correction qui viderait le
        prénom : « BERGE | LOLA » → « LOLA BERGE |  » créerait une identité
        `(nom, "")` neuve, orpheline, que le chemin web/SSE ne nettoie jamais
        (#66). Vérifié à l'enfilement (`add`), avant toute mise en attente de
        résolution — trancher après coup, une fois l'identité déjà mise en
        lot, serait trop tard pour éviter la création."""
        previous = participation.athlete
        return not (scraped.athlete_firstname or "").strip() and (previous.prenom or "").strip()

    def _reconcile_resolved(
        self, scraped: ScrapedResult, participation: Participation, athlete: Athlete,
        *, created: bool,
    ) -> None:
        """Réassigne l'athlète d'une participation existante si sa clé source a
        changé (le chronométreur a corrigé le nom, #896). `athlete`/`created` sont déjà connus (résolus par lot dans
        `_resolve_pending`, `_reconcile_blocked` déjà écarté à l'enfilement) —
        c'est la seule différence avec l'ancien `_reconcile`, qui résolvait
        lui-même l'athlète par une requête. Ne touche QUE `athlete_id` (via la
        relation, pour un déplacement propre entre fiches sans déclencher le
        cascade delete-orphan) : les valeurs de la ligne relèvent d'`_upsert`,
        appelé juste après. Compte « réconciliée » quand l'athlète change —
        jamais `skipped`, qui reste l'affaire d'`_upsert` pour ne pas compter
        deux fois la même ligne.
        """
        if athlete.id == participation.athlete_id:
            return
        # Même ligne source qu'au dernier passage : le chronométreur n'a rien
        # changé, la fiche actuelle (renommée, datée ou homonyme distingué par un
        # admin) reste la bonne (#896, #900).
        if import_fields.stored_source_key(participation) == import_fields.source_key(scraped):
            return
        reassignment = Reassignment(
            ancien=import_fields.identity(participation.athlete), nouveau=import_fields.identity(athlete), fusion=not created
        )
        self._previous_athlete_ids.add(participation.athlete_id)
        if participation.is_pending_validation:
            self._replaced_records.add(participation.athlete_id)
        participation.athlete = athlete
        if participation.bib_number:
            self._bibs_by_athlete[participation.course_id].setdefault(athlete.id, set()).add(
                participation.bib_number
            )
        self.reconciled += 1
        self.reassignments.append(reassignment)

    def _leaves_the_entry(self, course_id: int, scraped: ScrapedResult) -> bool:
        """A line a pending entry does not take (no time nor rank) must not use up its match when
        a namesake it can take carries a result: it gets its own row, whichever is published first."""
        rows = self._bibless_rows(course_id, scraped)
        if len(rows) != 1 or not import_fields.awaits_result(rows[0], scraped):
            return False
        youth = self._youth.is_youth_row(self._courses[course_id], scraped.category, [scraped.event_name])
        return any(
            not self._another_persons_line(rows[0], replace(scraped, club=club), youth=youth)
            for club in self._result_clubs.get(import_fields.namesake_key(scraped), ())
        )

    def _match_without_bib(self, course_id: int, scraped: ScrapedResult) -> Participation | None:
        """Ligne sans dossard à mettre à jour : seulement si la clé source n'a
        qu'**une** participation sur la course, et pas déjà mise à jour dans ce scrape.

        Deux occurrences ou plus : on ne devine pas quelle ligne source correspond
        à quelle ligne en base, on conserve le skip multiset (cf. `add`).
        """
        rows = self._bibless_rows(course_id, scraped)
        if len(rows) != 1 or rows[0].id in self._used:
            return None
        self._used.add(rows[0].id)
        return rows[0]

    def _entry_without_bib(self, course_id: int, scraped: ScrapedResult, *, youth: bool) -> Participation | None:
        """The hand-typed club entry a bibless row would be matched to by name (#1906)."""
        source_key = import_fields.source_key(scraped)
        rows = self._bibless_rows(course_id, scraped)
        # A composed relay under the same name leaves the line to the still pending entry (#2097).
        single = [row for row in rows if not row.teammate_links]
        if youth and len(rows) > len(single) == 1 and single[0].is_pending_validation and self._youth.club_entry(single[0]):
            rows = single
            index = self._without_bib[course_id]
            index[source_key] = [row for row in index[source_key] if not row.teammate_links]
        if len(rows) != 1 or rows[0].id in self._used or not self._youth.club_entry(rows[0]):
            return None
        return None if rows[0].id in self._served_entries else rows[0]

    def _locked_without_bib(self, course_id: int, scraped: ScrapedResult) -> Participation | None:
        """La ligne sans dossard réattribuée par un admin que cette clé source
        désigne, appariée **avant** toute résolution : la fiche d'origine, purgée
        à la réattribution, n'est pas recréée (#896)."""
        rows = self._bibless_rows(course_id, scraped)
        if len(rows) != 1 or not rows[0].athlete_locked:
            return None
        return self._match_without_bib(course_id, scraped)

    def _resolve_locked_course(self, scraped: ScrapedResult) -> mapping.CourseResolution:
        """Résout l'épreuve, puis la verrouille (#982).

        Le verrou attend la fin d'un geste admin sur l'épreuve plutôt que
        d'écrire sous lui ; le geste, lui, reçoit un 409 tant que l'import la
        tient. Si ce geste l'a supprimée pendant l'attente, la ligne résolue
        n'existe plus : on la résout de nouveau, ce qui la recrée.
        """
        resolution = mapping.get_or_create_course(self.db, scraped, self.event_url)
        if resolution.course.id in self._courses:
            return resolution
        lock_repository.lock_course(self.db, resolution.course.id)
        if course_repository.get_fresh(self.db, resolution.course.id) is None:
            self.db.expunge(resolution.course)
            resolution = mapping.get_or_create_course(self.db, scraped, self.event_url)
            lock_repository.lock_course(self.db, resolution.course.id)
        return resolution

    def _defer_update(self, athlete: Athlete, **fields: str) -> None:
        """Retient un changement de club ou de genre, appliqué par `finalize` (#980).

        Écrits au fil des tranches, dans l'ordre du chronométreur, ces UPDATE
        partaient sur plusieurs flush : SQLAlchemy ne les trie par clé qu'à
        l'intérieur d'un flush, et deux imports concurrents prenaient les mêmes
        lignes dans des ordres croisés, jusqu'au deadlock (#771).
        """
        self._athlete_updates.setdefault(athlete.id, (athlete, {}))[1].update(fields)

    def _club_of(self, athlete: Athlete) -> str | None:
        pending = self._athlete_updates.get(athlete.id)
        return pending[1].get("club", athlete.club) if pending else athlete.club

    def _gender_of(self, athlete: Athlete) -> str:
        pending = self._athlete_updates.get(athlete.id)
        return pending[1].get("gender", athlete.gender) if pending else athlete.gender

    def drop_replaced_records(self) -> None:
        """Deletes the records of replaced manual entries that nothing else holds (#1906):
        an empty one shows in the search."""
        self.db.flush()
        athlete_repository.delete_orphans_among(self.db, list(self._replaced_records))

    def recompute_verdicts(self) -> None:
        """Verdict et compteur club (#1206), dont la portée s'étend aux autres
        résultats des athlètes importés.

        Prend le verrou club : à appeler après le dernier `lock_course`, sans quoi
        l'import attendrait une épreuve en tenant le verrou de tous les gestes.
        """
        tcn_count_repository.recompute_counts_for_tcn(
            self.db, course_ids=list(self._courses), athlete_ids=self._previous_athlete_ids
        )

    def finalize(self) -> None:
        # Reliquat de chaque course : ce qui n'a pas atteint une pleine
        # tranche pendant `add` se résout ici (#706).
        for course_id in list(self._pending.keys()):
            self._resolve_pending(course_id)
        for course_id, splits in self._pending_splits.items():
            self._pending[course_id] = splits
            self._resolve_pending(course_id)
        # Un second passage (lignes Challenge rendues au flux normal, #1008) ne
        # doit pas résoudre deux fois les mêmes découpages.
        self._pending_splits.clear()
        # Mises à jour posées par `add` hors de toute tranche, lues par le recalcul.
        self.db.flush()
        if self._athlete_updates:
            athlete_repository.apply_updates(
                self.db, [self._athlete_updates[aid] for aid in sorted(self._athlete_updates)]
            )
            self._athlete_updates.clear()
        # Stored youth of other clubs that no line of this scrape settled lose their name (#1906).
        for course_id, course in self._courses.items():
            # A passive source does not say who changed club.
            moved = self._youth.moved(course_id) if course_id in self._reached_by_active else ()
            *_, replaced = youth_anonymity.anonymise_course(
                self.db, course, self._participations[course_id], self._heat_names[course_id], *moved,
            )
            self._previous_athlete_ids.update(replaced)

    def write_courses(self) -> None:
        """Horodatage, qualité et compteurs des épreuves atteintes.

        Après `recompute_verdicts` : écrire la ligne d'une épreuve avant le verrou
        club croiserait un geste d'administration qui tient ce verrou et la recompte.
        """
        for course_id, course in self._courses.items():
            # Une source passive ne ranime pas un cache périmé par un import incomplet (#1910).
            if course_id in self._reached_by_active or course.scraped_at != course_repository.EXPIRED:
                course_repository.touch_scraped_at(self.db, course)
            course_source_repository.touch_active_scraped_at(self.db, course_id)
            # Réutilise la liste déjà chargée par `_index_course` (#706), tenue à
            # jour par `_resolve_pending`, au lieu d'un second `list_for_course`.
            # Les compteurs, eux, se recalculent en base (#1099).
            rows = self._participations[course_id]
            report = quality.analyze(
                rows,
                duplicate_bibs=self._duplicate_bibs[course_id],
                held_bibs=len(self._held_bibs[course_id]),
                excluded_ranks=self._excluded_ranks[course_id],
                ranked_by_laps=bool(course.ranked_by_laps),
            )
            course_repository.set_quality(
                self.db,
                course,
                is_reliable_computed=report.is_reliable,
                quality_issues=report.anomalies,
            )
            course_repository.recount(self.db, course)
            import_passes.flag_fallback(self.db, course, rows)
        self.db.flush()


def persist_steps(
    db: Session, url: str, results: list[ScrapedResult]
) -> Iterator[tuple[int, "_Persister"]]:
    """Écrit des résultats déjà scrapés, ligne par ligne. **Ne clôt pas la transaction.**

    Seul point d'entrée de la persistance (#914) : les rattrapages de lot, datation
    (#972), classification (#294), renumérotation par doublon de rang (#757, #785)
    puis solo/relais (#672), passent **avant** la première ligne, sinon la seconde
    `Course` est déjà née, ou déjà écrite avec son rang brut, quand on la cherche.
    Le re-scrape admin les sautait en instanciant `_Persister` lui-même.

    Les heats Challenge (#1008) sont mis de côté puis appariés **après** la
    première finalisation, qui a écrit les participations du jour ; ceux qui
    échouent au test repassent par le persister comme des épreuves.

    Rend `(lignes écrites, persister)` : une première fois à 0, puis après chaque
    ligne, pour qu'un flux SSE rapporte sa progression. Le persister est finalisé,
    le verdict club recalculé et les épreuves écrites, une fois le générateur épuisé.
    """
    published_identity.name_heats(db, url, results)
    published = {(r.source_url or url, published_identity.published_of(r)) for r in results}
    scraped_all = results
    held = [r for r in results if heat_is_challenge(r.event_name)]
    results = [r for r in results if not heat_is_challenge(r.event_name)]
    import_passes.prepare_batch(db, url, results)
    namesake_clubs = defaultdict(list)
    result_clubs = defaultdict(list)
    team_lines = defaultdict(list)
    for scraped in scraped_all:
        team_lines[_team_of(scraped)].append(
            (scraped.club, scraped.bib_number or None, import_fields.source_key(scraped))
        )
        namesake_clubs[import_fields.namesake_key(scraped)].append(scraped.club)
        if scraped.total_time or scraped.rank_overall:
            result_clubs[import_fields.namesake_key(scraped)].append(scraped.club)
    persisted = _Persister(db, url, published, Counter(
        key for key, _ in {(import_fields.namesake_key(r), r.bib_number) for r in scraped_all}
    ), namesake_clubs, result_clubs, team_lines, [
        r for r in scraped_all
        if not youth_anonymity.needs_anonymity(r.event_name, r.category, r.event_date.year if r.event_date else None)
    ])
    # A bibless « TCN » line is read last: the line naming the club has attached the record by then.
    results.sort(key=persisted.reads_last)
    yield 0, persisted
    for done, scraped in enumerate(results, start=1):
        persisted.add(scraped)
        yield done, persisted
    persisted.finalize()
    leftovers = import_passes.persist_challenges(db, url, held, persisted)
    if leftovers:
        import_passes.prepare_batch(db, url, leftovers)
        for scraped in leftovers:
            persisted.add(scraped)
        persisted.finalize()
    persisted.drop_replaced_records()
    persisted.recompute_verdicts()
    persisted.write_courses()
    # Après `write_courses`, qui horodate : il défairait la péremption.
    import_passes.expire_partial_batch(db, url, scraped_all, persisted)


def persist_results(db: Session, url: str, results: list[ScrapedResult]) -> dict:
    """Écrit des résultats déjà scrapés. **Ne clôt pas la transaction.**

    Le cœur d'`import_event`, extrait pour qu'un appelant qui gère lui-même sa
    transaction puisse l'utiliser (#285) : ni `commit`, ni `rollback`, ni
    `try/except` — l'appelant a des écritures à lui dans la même transaction, et
    c'est à lui de la clore, sur le patron « le service `flush`, la route
    `commit` » du reste du dépôt.

    `courses` est le résumé **brut** du persister : le repli sur les heats
    cachés (`import_dispatch.merge_cached_courses`) appartient au compte rendu d'import, pas à
    l'écriture.
    """
    *_, (_done, persisted) = persist_steps(db, url, results)
    return {
        "imported": persisted.imported,
        "updated": persisted.updated,
        "skipped": persisted.skipped,
        "reconciled": persisted.reconciled,
        "challenges": persisted.challenges,
        "passive_sources": persisted.passive_sources,
        "ambiguous_identities": persisted.ambiguous_identities,
        "homonyms_created": persisted.homonyms_created,
        "courses": persisted.courses_summary(),
    }

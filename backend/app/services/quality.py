"""
Indice de fiabilité d'une course, calculé à l'import.

La base est alimentée par scraping : rien ne garantit que les résultats d'une
course soient complets ni cohérents. Après persistance, on confronte les
participations en base aux lignes réellement scrapées et on relève les anomalies
listées ci-dessous. Le rapport est stocké sur `Course` (`is_reliable` +
`quality_issues`) pour repérer les courses à revalider — l'admin sait alors
*pourquoi* une course est suspecte, et pas seulement *qu'elle* l'est.

Une course est fiable si, et seulement si, aucune anomalie n'est relevée : c'est
un signal de revue humaine, pas une note. Seul `ranks_against_times` tolère un écart,
mesuré sur la base de production (#2163).
"""
from bisect import bisect_right
from collections.abc import Iterable, Set
from dataclasses import dataclass

from app.scrapers.base import STATUS_DNF, STATUS_DNS, STATUS_DSQ, STATUS_FINISHER
from app.scrapers.utils import normalize_time
from app.services.mapping import parse_duration

# Lignes scrapées jetées : deux lignes de la source partagent un dossard, la
# seconde n'atteint jamais la base (cf. `import_persistence._Persister.add`).
ANOMALY_DUPLICATE_BIB = "duplicate_bib"
# Résultat publié non enregistré : une saisie manuelle protégée tient son dossard,
# ou son nom sous un autre dossard (#2112).
ANOMALY_BIB_HELD = "bib_held_by_entry"
# Statut hors nomenclature (« DQ », « OTL », « Abandon »…) : atterrit dans les
# indéterminés côté front.
ANOMALY_UNKNOWN_STATUS = "unknown_status"
# Deux finishers partagent un `rank_overall`.
ANOMALY_DUPLICATE_RANK = "duplicate_rank"
# Trous dans le classement des finishers (rangs non contigus depuis 1).
ANOMALY_RANK_GAP = "rank_gap"
# Finisher dont le temps total est vide ou nul.
ANOMALY_FINISHER_WITHOUT_TIME = "finisher_without_time"
# Course importée sans aucune participation.
ANOMALY_NO_PARTICIPATION = "no_participation"
# Course dont aucune participation n'est finisher (#909) : typiquement une
# épreuve entière mal statuée en DNF.
ANOMALY_NO_FINISHER = "no_finisher"
# Finisher dont le temps total, non vide, n'est pas une durée positive
# (« Abandon », « -00:00:06 »…) (#909).
ANOMALY_INVALID_FINISHER_TIME = "invalid_finisher_time"
# DNF, DNS ou DSQ qui porte un rang ou un temps total non nul (#909).
ANOMALY_NON_FINISHER_WITH_RESULT = "non_finisher_with_result"
# Rangs qui ne suivent pas l'ordre des temps affichés (#2163).
ANOMALY_RANKS_AGAINST_TIMES = "ranks_against_times"

# Mesuré le 2026-12-25 sur les 714 épreuves classées au temps : quatre épreuves
# dépassent 9 % de rangs déplacés de plus d'une minute, toutes les autres restent
# sous 1,3 %. Sous la minute, l'ordre d'un sprint ou un départ décalé suffit.
MISPLACED_SECONDS = 60
MISPLACED_SHARE = 0.05

KNOWN_STATUSES = frozenset(
    s.lower() for s in (STATUS_FINISHER, STATUS_DNF, STATUS_DNS, STATUS_DSQ)
)

# Un temps total « zéro » vaut temps absent : les chronos le rendent de plusieurs façons.
ZERO_TIMES = frozenset({"", "00:00:00", "0:00:00", "00:00", "0:00", "0"})


@dataclass(frozen=True)
class QualityReport:
    is_reliable: bool
    anomalies: dict[str, int]


def _normalized_status(participation) -> str:
    return (participation.status or "").strip().lower()


def _has_no_time(participation) -> bool:
    return (participation.total_time or "").strip() in ZERO_TIMES


def _has_invalid_time(participation) -> bool:
    """Temps non nul qui n'est pas une durée positive, avec les parseurs de l'import.

    `normalize_time` d'abord, pour que les formats bruts d'avant #969 encore en
    base (`00:13:39 (00:13:39)`, `00:33'41"000`) ne soient pas signalés.
    """
    if _has_no_time(participation):
        return False
    seconds = parse_duration(normalize_time(participation.total_time))
    return seconds is None or seconds <= 0


def _rank_anomalies(finishers: list, excluded_ranks: Set[int]) -> dict[str, int]:
    """Doublons et trous dans le classement des finishers.

    Solos et relais sont classés séparément (TimePulse mélange les deux dans une
    même course) : deux « rang 1 » n'y sont pas un doublon. Un rang de
    `excluded_ranks`, tenu par une ligne jeune écartée à l'import, n'est pas un
    trou (#1222).
    """
    anomalies: dict[str, int] = {}
    for is_relay in (False, True):
        ranks = [
            p.rank_overall
            for p in finishers
            if bool(p.is_relay) is is_relay and p.rank_overall
        ]
        if not ranks:
            continue
        distinct = set(ranks)
        duplicates = len(ranks) - len(distinct)
        # Un classement sain va de 1 à N sans trou : `max` borne le nombre attendu.
        # ponytail: rangs exclus partagés entre solos et relais, à séparer si un
        # relais jeune écarté masque un jour un vrai trou.
        top = max(distinct)
        gaps = top - len(distinct | {r for r in excluded_ranks if r < top})
        if duplicates:
            anomalies[ANOMALY_DUPLICATE_RANK] = anomalies.get(ANOMALY_DUPLICATE_RANK, 0) + duplicates
        if gaps:
            anomalies[ANOMALY_RANK_GAP] = anomalies.get(ANOMALY_RANK_GAP, 0) + gaps
    return anomalies


def _misplaced_ranks(times: list[int]) -> int:
    """Rangs à déplacer de plus de `MISPLACED_SECONDS` pour que les temps, donnés
    dans l'ordre des rangs, ne décroissent plus.

    La plus longue suite croissante sert de référence : un seul temps faux en tête
    compte pour un rang, pas pour tous ceux qui le suivent.
    """
    tails: list[int] = []  # index du dernier temps de la meilleure suite de chaque longueur
    previous: list[int | None] = []
    for index, seconds in enumerate(times):
        length = bisect_right(tails, seconds, key=times.__getitem__)
        previous.append(tails[length - 1] if length else None)
        tails[length:length + 1] = [index]
    in_order: list[int] = []
    index = tails[-1] if tails else None
    while index is not None:
        in_order.append(index)
        index = previous[index]
    in_order.reverse()

    misplaced = 0
    for index, seconds in enumerate(times):
        following = bisect_right(in_order, index)
        too_fast = following and times[in_order[following - 1]] - seconds > MISPLACED_SECONDS
        too_slow = following < len(in_order) and seconds - times[in_order[following]] > MISPLACED_SECONDS
        misplaced += bool(too_fast or too_slow)
    return misplaced


def _ranks_against_times(finishers: list) -> int:
    """Rangs déplacés des classements, solos et relais à part, où leur part est notable."""
    total = 0
    for is_relay in (False, True):
        ranked = sorted(
            (p.rank_overall, seconds)
            for p in finishers
            if bool(p.is_relay) is is_relay and p.rank_overall and not _has_no_time(p)
            and (seconds := parse_duration(normalize_time(p.total_time)))
        )
        misplaced = _misplaced_ranks([seconds for _, seconds in ranked])
        if misplaced > MISPLACED_SHARE * len(ranked):
            total += misplaced
    return total


def has_complete_ranking(quality_issues: dict[str, int] | None) -> bool:
    """Classement évalué sans trou : l'épreuve porte tous ses finishers, pas le club seul."""
    return quality_issues is not None and ANOMALY_RANK_GAP not in quality_issues


def analyze(
    participations: Iterable, *, duplicate_bibs: int = 0, held_bibs: int = 0,
    excluded_ranks: Set[int] = frozenset(), ranked_by_laps: bool = False,
) -> QualityReport:
    """Rapport de fiabilité d'une course.

    `participations` = celles réellement persistées ; `duplicate_bibs` = les lignes
    scrapées jetées faute de dossard unique, et `excluded_ranks` les rangs des
    lignes jeunes écartées, `held_bibs` les lignes cédées à une saisie manuelle,
    tous connus du seul import. `ranked_by_laps` : le temps n'y fait pas le rang (#993).
    """
    participations = list(participations)
    anomalies: dict[str, int] = {}

    if duplicate_bibs:
        anomalies[ANOMALY_DUPLICATE_BIB] = duplicate_bibs
    if held_bibs:
        anomalies[ANOMALY_BIB_HELD] = held_bibs

    if not participations:
        anomalies[ANOMALY_NO_PARTICIPATION] = 1
        return QualityReport(is_reliable=False, anomalies=anomalies)

    unknown = sum(1 for p in participations if _normalized_status(p) not in KNOWN_STATUSES)
    if unknown:
        anomalies[ANOMALY_UNKNOWN_STATUS] = unknown

    finishers = [p for p in participations if _normalized_status(p) == STATUS_FINISHER]
    if not finishers:
        anomalies[ANOMALY_NO_FINISHER] = 1
    without_time = sum(1 for p in finishers if _has_no_time(p))
    if without_time:
        anomalies[ANOMALY_FINISHER_WITHOUT_TIME] = without_time
    invalid_time = sum(1 for p in finishers if _has_invalid_time(p))
    if invalid_time:
        anomalies[ANOMALY_INVALID_FINISHER_TIME] = invalid_time

    non_finishers = (
        p for p in participations
        if _normalized_status(p) in KNOWN_STATUSES and _normalized_status(p) != STATUS_FINISHER
    )
    with_result = sum(1 for p in non_finishers if p.rank_overall or not _has_no_time(p))
    if with_result:
        anomalies[ANOMALY_NON_FINISHER_WITH_RESULT] = with_result

    anomalies.update(_rank_anomalies(finishers, excluded_ranks))
    if not ranked_by_laps and (misplaced := _ranks_against_times(finishers)):
        anomalies[ANOMALY_RANKS_AGAINST_TIMES] = misplaced

    return QualityReport(is_reliable=not anomalies, anomalies=anomalies)

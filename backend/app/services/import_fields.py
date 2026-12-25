"""Utilitaires de champs d'un import : fusion prudente, statut, clés d'identité et équipiers."""
from app.core.athlete_identity import athlete_identity_keys
from app.core.club import (
    canonical_club_key,
    is_placeholder_club,
    is_significant_club,
    is_unlicensed,
)
from app.core.text import deaccent
from app.models.athlete import Athlete
from app.models.participation import Participation
from app.repositories.athlete_repository import IdentityKey
from app.scrapers.base import (
    STATUS_DNF,
    STATUS_DNS,
    STATUS_DSQ,
    STATUS_FINISHER,
    ScrapedResult,
)
from app.scrapers.utils import split_relay_teammates
from app.services import mapping


def identity(athlete) -> str:
    """Libellé d'identité pour le bilan : « NOM | Prénom »."""
    return f"{athlete.nom} | {athlete.prenom}"


#: Clés d'appariement / d'identité : jamais réécrites par la fusion prudente.
#: `athlete_id` en fait partie — la réconciliation d'identité (#66) est un axe
#: séparé, traité par `_Persister._reconcile_resolved`, pas par ce rafraîchissement de
#: valeurs : les deux s'appliquent à la suite sans jamais écrire les mêmes champs.
_MATCH_KEYS = frozenset({"athlete_id", "course_id", "bib_number"})


def _is_empty(value: object) -> bool:
    """Vide au sens de la fusion prudente : `None`, chaîne vide, dict vide.

    `False` et `0` n'en sont **pas** : un `is_relay=False` est une affirmation du
    scraper, pas une absence, et doit pouvoir corriger un `True` erroné. Un test
    de vérité pythonien (`if value:`) confondrait les deux — d'où l'égalité
    explicite, qui distingue `False`/`0` de `""`/`{}` (`False == {}` est faux).
    """
    return value is None or value == "" or value == {}


def merge_fields(existing, fields: dict) -> dict:
    """Champs à écrire : source non vide ET différente de la base.

    `status` est exclu ici (traité par `resolve_status`, car jamais vide) ; les
    clés d'appariement aussi. Comparer avant d'écrire évite des `UPDATE` inutiles
    sur des milliers de lignes inchangées et distingue `updated` de `skipped`.
    """
    changes = {}
    for key, value in fields.items():
        if key in _MATCH_KEYS or key == "status":
            continue
        # `raw_data` est la ligne source du moment, pas une valeur à préserver :
        # vide, elle remplace quand même l'ancienne, sans quoi une colonne que la
        # source ne publie plus y survivait (#1200).
        if _is_empty(value) and key != "raw_data":
            continue
        # « Fém » in the club column is as empty as no club: it takes nothing from a named one (#2184).
        # Only for the same person: a bib handed to someone else does not keep the club.
        if key == "club" and is_placeholder_club(value) and not is_placeholder_club(existing.club) and (
            fields.get("source_identity_key") == existing.source_identity_key
        ):
            continue
        if getattr(existing, key) != value:
            changes[key] = value
    return changes


def resolve_status(existing, scraped: ScrapedResult, changes: dict) -> str:
    """Statut fusionné. Un statut explicite du scraper écrase ; sinon on le
    re-dérive du `total_time` **fusionné** (base + écrasement éventuel), jamais du
    scrapé seul : une source ayant perdu le temps ne doit pas basculer un
    finisher en DNF alors que le temps, lui, survit (vide n'écrase pas).
    """
    if scraped.status:
        return scraped.status
    merged_total = changes.get("total_time", existing.total_time)
    return STATUS_FINISHER if merged_total else STATUS_DNF


_NON_FINISHER_STATUSES = frozenset({STATUS_DNS, STATUS_DNF, STATUS_DSQ})


_NON_FINISHER_FIELDS = ("rank_overall", "rank_category", "rank_gender", "total_time")


def non_finisher_overrides(existing, scraped: ScrapedResult, fields: dict) -> dict:
    """Exception à « vide n'écrase pas » (#962) : sur un statut non-finisher
    **explicite**, le scraper vide volontairement rangs et temps (et les splits
    d'un DNS). Sa valeur, vide comprise, fait alors foi ; sinon un rescrape ne
    corrigerait jamais une ligne importée avant ce vidage.
    """
    if scraped.status not in _NON_FINISHER_STATUSES:
        # Un total illisible en base (« Abandon », #969) n'est pas une valeur à protéger.
        if existing.total_time and mapping.parse_duration(existing.total_time) is None:
            return {"total_time": fields["total_time"]}
        return {}
    keys = _NON_FINISHER_FIELDS + (("splits",) if scraped.status == STATUS_DNS else ())
    return {key: fields[key] for key in keys if getattr(existing, key) != fields[key]}


def team_key(team_name: str | None) -> str:
    """Nom d'équipe comparable d'un scrape à l'autre : casse, accents et espaces ignorés."""
    return " ".join((deaccent(team_name) or "").lower().split())


def identity_key(scraped: ScrapedResult) -> IdentityKey:
    """Clé d'identité d'une ligne scrapée, celle que stockent les fiches (#907)."""
    return pair_key((scraped.athlete_name, scraped.athlete_firstname))


def pair_key(pair: tuple[str | None, str | None]) -> IdentityKey:
    """Une paire sans identité (`-`) garde sa graphie brute comme clé en mémoire :
    elle ne correspond à aucune fiche et n'en partage aucune avec une autre
    paire. `add` a déjà renommé ou écarté les lignes dans ce cas ; ne restent
    que des équipiers de relais."""
    key = athlete_identity_keys(*pair)
    return key if key[0] is not None else (None, "|".join(part or "" for part in pair))


def source_key(scraped: ScrapedResult) -> str | None:
    """Clé source d'une ligne (`<nom>|<prénom>`, #896), celle que retient
    `Participation.source_identity_key`."""
    last_name_key, first_name_key = athlete_identity_keys(scraped.athlete_name, scraped.athlete_firstname)
    return None if last_name_key is None else f"{last_name_key}|{first_name_key}"


def stored_source_key(participation: Participation) -> str | None:
    """Un résultat saisi à la main n'a pas de clé source : celle de sa fiche en tient lieu."""
    if participation.source_identity_key is not None:
        return participation.source_identity_key
    athlete = participation.athlete
    return None if athlete.last_name_key is None else f"{athlete.last_name_key}|{athlete.first_name_key}"


def is_validated_entry(row: Participation) -> bool:
    """Typed by hand, then validated: no reread of the source writes on it (#2112).

    Only a hand-typed result is ever pending, so `validated_at` names one. Before
    that date was kept, its proof link does: no scraper publishes one."""
    if row.is_pending_validation or row.is_rejected:
        return False
    return row.validated_at is not None or bool(row.evidence_url)


def awaits_result(row: Participation, scraped: ScrapedResult) -> bool:
    """A pending entry the published line does not replace: the line carries no result, or
    neither time nor rank (DNF, DNS, DSQ) while the entry holds a time, which would be lost."""
    if not row.is_pending_validation or row.is_rejected or scraped.total_time or scraped.rank_overall:
        return False
    # Youth anonymity (#1906) comes before the typed time.
    return not scraped.status or bool(row.total_time and not scraped.youth_masked)


def is_clubless(label: str | None) -> bool:
    """Outside youth races: a label naming no club, or « Non licencié »."""
    return is_placeholder_club(label) or is_unlicensed(label)


def is_other_club(stored: str | None, published: str | None, aliases: dict[str, str], *, youth: bool) -> bool:
    """Whether two clubs set two namesakes apart.

    Outside youth races, « Non licencié » is no club: an unlicensed namesake is the accepted loss."""
    clubs = (stored, published)
    no_club = is_placeholder_club if youth else is_clubless
    return not any(map(no_club, clubs)) and any(map(is_significant_club, clubs)) and (
        canonical_club_key(stored, aliases) != canonical_club_key(published, aliases)
    )


def _any_order(key: str) -> str:
    return "|".join(sorted(key.split("|")))


def _compact_team(name: str | None) -> str:
    """Spaces ignored: a source key holds none."""
    return "".join(team_key(name).split())


def _team_of(row: Participation) -> str:
    """A relay published without teammates bears its team name on its sheet."""
    if row.team_name or row.teammate_links or not row.is_relay:
        return _compact_team(row.team_name)
    return _compact_team(f"{row.athlete.nom} {row.athlete.prenom}")


def persons(row: Participation) -> set[str]:
    """Who a stored result names: identity keys (either name order), published key and team name."""
    athletes = [link.athlete for link in row.teammate_links] or [row.athlete]
    keys = {_any_order(f"{a.last_name_key}|{a.first_name_key}") for a in athletes if a.last_name_key is not None}
    if row.source_identity_key:
        keys.add(_any_order(row.source_identity_key))
    if _team_of(row):
        keys.add(f"team:{_team_of(row)}")
    return keys


def published_persons(source_identity_key: str | None) -> set[str]:
    """What a published line alone names, comparable to `persons()`."""
    if not source_identity_key:
        return set()
    return {_any_order(source_identity_key), f"team:{_compact_team(source_identity_key.replace('|', ' '))}"}


def published_aliases(keys: set[str]) -> set[str]:
    """Known variants of a sheet, comparable to `persons()`."""
    return {_any_order(key) for key in keys}


def same_result(one: Participation, other: Participation) -> bool:
    """Same team name or whole composition, or for two solo results the same name."""
    if _team_of(one) and _team_of(one) == _team_of(other):
        return True
    if one.teammate_links or other.teammate_links:
        teams = [
            {link.athlete_id for link in row.teammate_links} or {row.athlete_id} for row in (one, other)
        ]
        return teams[0] == teams[1]
    return one.athlete_id == other.athlete_id or bool(persons(one) & persons(other))


def names_entry(row: Participation, scraped: ScrapedResult) -> bool:
    """Whether a published line names who a stored result names, in either name order."""
    key, stored = source_key(scraped), stored_source_key(row)
    if key and stored in (key, "|".join(reversed(key.split("|")))):
        return True
    if row.team_name and team_key(row.team_name) == team_key(published_name(scraped)):
        return True
    if not row.teammate_links:
        return False
    persons = {pair_key((link.athlete.nom, link.athlete.prenom)) for link in row.teammate_links}
    return persons == set(map(pair_key, proposed_teammates(scraped) or ()))


def namesake_key(scraped: ScrapedResult) -> tuple:
    """Lines of one race published under one name."""
    return scraped.event_name, scraped.event_date, scraped.event_type, scraped.is_relay, source_key(scraped)


def participation_fields(scraped: ScrapedResult, *, athlete_id: int, course_id: int) -> dict:
    return {
        **mapping.participation_fields(scraped, athlete_id=athlete_id, course_id=course_id),
        "source_identity_key": source_key(scraped),
    }


def published_name(scraped: ScrapedResult) -> str:
    """Nom publié d'une ligne, reconstitué depuis la coupe nom/prénom du scraper.

    Même formule que le nom d'équipe posé par `set_teammates` (#894) : la clé
    d'appariement sans dossard (`team_key`) reste stable d'un scrape à l'autre.
    """
    return " ".join(filter(None, [scraped.athlete_name, scraped.athlete_firstname]))


def proposed_teammates(scraped: ScrapedResult) -> tuple[tuple[str, str], ...] | None:
    """Équipiers nommés d'une ligne de relais (#895) ; jamais hors relais (#63)."""
    if not scraped.is_relay:
        return None
    if scraped.teammates:
        return scraped.teammates
    teammates = split_relay_teammates(published_name(scraped))
    return tuple(teammates) if teammates else None


def oriented_teammates(
    teammates: tuple[tuple[str, str], ...], found: dict[IdentityKey, Athlete]
) -> tuple[tuple[str, str], ...]:
    """Tout en majuscules, « PRÉNOM NOM » se lit « NOM PRÉNOM » (klikego) : une
    fiche connue à l'envers, et pas à l'endroit, tranche l'ordre."""
    return tuple(
        pair[::-1] if pair_key(pair) not in found and pair_key(pair[::-1]) in found else pair
        for pair in teammates
    )

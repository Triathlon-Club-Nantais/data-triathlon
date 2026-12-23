"""
Scraper chronoplace.fr — chronométreur sarthois, application Laravel + Livewire.

URL de classement :
  https://www.chronoplace.fr/classement/<slug>/epreuve/<id>

Le composant Livewire `classement-table` synchronise ses paramètres avec l'URL
(son `wire:effects` déclare `search`, `sortField`, `perPage`, `page`) : un simple
`GET ?perPage=100&page=N` rend 100 lignes par page (`perPage=all` est plafonné
à 100 depuis décembre 2026 ; 219 lignes sur l'épreuve sondée, soit 3 pages). D'où ni POST `/livewire/update` — dont le snapshot et le
checksum seraient à re-signer à chaque déploiement du site — ni parsing du PDF
de classement.

Flux (cf. docs/superpowers/specs/2026-07-25-chronoplace-scraper-design.md) :
  1. `_parse_url`        → (slug, race_id)
  2. `_fetch`            → GET de l'épreuve, page par page (`?perPage=100&page=N`)
  3. `_parse_snapshot`   → isTeam + analyticsContext (année, type, nom d'épreuve)
  4. `_parse_table`      → une ligne = {clé de colonne → cellule}, lues **par clé**
                           (`sortBy('...')` du `<th>`), jamais par position
  5. `_fetch_event_date` → 1 GET sur l'annuaire /recherche (la date est absente
                           de la page de classement)
  6. les épreuves sœurs de l'événement (onglets) sont importées elles aussi
"""
import json
import logging
import re
from collections.abc import Callable, Sequence
from datetime import date
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.core import http
from app.core.exceptions import ScraperError

from .base import (
    STATUS_DNF,
    FanoutTrace,
    MissingResultsError,
    ScrapedResult,
    UnhandledUrlError,
)
from .classify import classify_event_type
from .utils import (
    DEFAULT_HEADERS,
    collapse_spaces,
    heat_is_relay,
    normalize_rank,
    normalize_time,
    parse_fr_date,
    qualify_event_name,
    split_athlete_name,
    to_seconds,
)

logger = logging.getLogger(__name__)




BASE_URL = "https://www.chronoplace.fr"
HEADERS = {**DEFAULT_HEADERS}

_URL_RE = re.compile(r"^/classement/(?P<slug>[^/]+)(?:/epreuve/(?P<id>\d+))?/?$")
_SORT_RE = re.compile(r"sortBy\('([^']+)'\)")
# Utilisé par `_parse_event_date` pour compter les liens /classement/ d'un ancêtre.
_RANKING_HREF_RE = re.compile(r"/classement/")
# Ce à quoi doit ressembler une valeur pour être prise pour un temps. Le site
# rend « — » sur un split vide et « -- » / « +5:16 » dans la colonne d'écart :
# `normalize_time` les laisse passer tels quels, il faut donc filtrer ici.
_TIME_RE = re.compile(r"^\d{1,3}:\d{2}:\d{2}$")

# Ids de catégorie de l'annuaire /recherche, relevés dans le `<select name="categorie">`
# de /classements. Table statique : 17 entrées, changement improbable, et la date
# n'est qu'un bonus (catégorie inconnue → pas de recherche, pas de date).
_CATEGORY_IDS = {
    "caisse à savon": 10, "canicross": 14, "course à pied": 2,
    "courses de tracteurs tondeuses": 19, "cyclisme": 4, "cyclo-cross": 3,
    "duathlon": 18, "fauteuils roulants": 17, "gravel": 13, "hyrox": 16,
    "moto cross": 11, "multiple": 9, "trail": 1, "triathlon": 12,
    "voiture à pédales": 15, "vtt": 5, "xco": 7,
}

# Colonne source → slot positionnel de ScrapedResult. Les slots portent des noms
# triathlon par convention ; services/mapping.build_splits les ré-étiquette selon
# `event_type` (duathlon → course1/course2, swimrun → swim/run…).
_SPLIT_FIELDS = {
    "T_natation": "swim_time",
    "T1": "t1_time",
    "T_velo": "bike_time",
    "T2": "t2_time",
    "T_course_a_pied": "run_time",
}


def _parse_url(url: str) -> tuple[str, str]:
    """(slug, id d'épreuve). L'id est "" si l'URL ne pointe que l'événement."""
    m = _URL_RE.match(urlparse(url).path)
    if not m:
        raise UnhandledUrlError(f"URL chronoplace.fr non reconnue : {url}")
    return m.group("slug"), m.group("id") or ""


# `perPage=all` est plafonné à 100 lignes par le site (constaté le 2026-12-15,
# #1842) : le classement complet se lit page par page.
_PAGE_SIZE = 100
_MAX_PAGES = 50


def _race_path(slug: str, race_id: str, page: int = 1) -> str:
    """Chemin d'une page de 100 lignes du classement d'une épreuve."""
    return f"/classement/{slug}/epreuve/{race_id}?perPage={_PAGE_SIZE}&page={page}"


def _race_source_url(slug: str, race_id: str) -> str:
    """URL canonique d'une épreuve — clé de cache TTL et `source_url` du résultat.

    Une seule fonction pour les deux rôles : sans quoi le `cache_probe` recevrait
    une graphie et la `Course` en persisterait une autre, le cache ne pourrait
    pas raccrocher au ré-import (patron fan-out #195).
    """
    return f"{BASE_URL}/classement/{slug}/epreuve/{race_id}?perPage=all"


def _more_pages(client: httpx.Client, slug: str, race_id: str, first_page: str) -> list[str]:
    """Pages 2..n du classement, jusqu'à une page vide ou déjà vue.

    Ni le compte de lignes analysées ni `_PAGE_SIZE` ne disent la dernière page :
    une ligne sautée ou un plafond abaissé par le site tronquerait l'épreuve
    (#1911, #1842). Le snapshot Livewire porte la page réellement servie (`paginators.page`) :
    un site qui ignore `page` rendrait la page 1 en boucle, soit des doublons. La
    page hors limite le porte aussi : une page vide sans lui n'est pas la fin.
    """
    pages: list[str] = []
    rows = _raw_rows(first_page)
    seen: list[list[list[str]]] = []
    while rows and rows not in seen:
        seen.append(rows)
        number = len(seen) + 1
        if number > _MAX_PAGES:
            raise ScraperError(
                f"Plafond de {_MAX_PAGES} pages atteint pour l'épreuve chronoplace "
                f"{slug}/{race_id} : le classement serait tronqué."
            )
        last = _fetch(client, _race_path(slug, race_id, number))
        served = (_parse_snapshot(last).get("paginators") or {}).get("page")
        if served is not None and served != number:
            logger.warning(
                "Épreuve chronoplace %s/%s : page %s au lieu de la page %d, pagination arrêtée.",
                slug, race_id, served, number,
            )
            break
        rows = _raw_rows(last)
        if not rows and served is None:
            raise ScraperError(
                f"Page {number} illisible pour l'épreuve chronoplace {slug}/{race_id} : "
                "le classement serait tronqué."
            )
        if rows and rows not in seen:
            pages.append(last)
    return pages


def _unwrap(value):
    """Déballe un tableau sérialisé par Livewire : `[valeur, {"s": "arr"}]` → valeur."""
    if (
        isinstance(value, list) and len(value) == 2
        and isinstance(value[1], dict) and value[1].get("s") == "arr"
    ):
        return value[0]
    return value


def _parse_snapshot(html: str) -> dict:
    """Le `data` du composant `classement-table`, tableaux déballés.

    Préféré aux attributs `data-track-*` dispersés dans le markup : tout y est
    déjà structuré (isTeam, inventaire des colonnes, contexte analytics).
    """
    el = BeautifulSoup(html, "lxml").find(attrs={"wire:snapshot": True})
    if not el:
        return {}
    try:
        data = json.loads(el["wire:snapshot"]).get("data", {})
    except (json.JSONDecodeError, TypeError):
        logger.warning("wire:snapshot illisible")
        return {}
    unwrapped = {key: _unwrap(value) for key, value in data.items()}
    # Garde-fou : si Livewire changeait sa sérialisation, `analyticsContext`
    # pourrait rester une liste après déballage. Les appelants font tous
    # `.get(...)` dessus ; un dict vide évite un `AttributeError` cryptique.
    if not isinstance(unwrapped.get("analyticsContext"), dict):
        unwrapped["analyticsContext"] = {}
    return unwrapped


def _column_keys(table) -> list[str]:
    """Clé de chaque colonne, lue dans `wire:click="sortBy('<clé>')"` du `<th>`
    ou, depuis septembre 2026, du `<button>` qu'il contient (#993).

    Vocabulaire fermé : position, dossard, nom, genre, club, categorie,
    clasmt_genre, nb_tours, ecart, temps, T_natation, T1, T_velo, T2,
    T_course_a_pied. Un `<th>` sans `sortBy` occupe une place vide pour ne pas
    décaler les colonnes suivantes.
    """
    keys = []
    for th in table.select("thead th"):
        holder = th if th.get("wire:click") else th.find(attrs={"wire:click": True})
        m = _SORT_RE.search((holder.get("wire:click") if holder else "") or "")
        keys.append(m.group(1) if m else "")
    return keys


def _find_table(soup: BeautifulSoup):
    """La `<table>` du composant `classement-table`, repérée via `wire:snapshot`.

    Scoper à cet élément porteur évite de prendre « la première table de la
    page » si une autre `<table>` (bandeau, pub…) précède le composant. Repli
    sur le document entier **seulement si l'élément est absent** : les HTML de
    test réduits (`test_parse_table_ignore_une_ligne_desalignee`) sont une
    `<table>` nue, sans `wire:snapshot` — un ciblage strict casserait ce cas
    légitime. En revanche, un composant présent mais privé de sa `<table>` est
    une anomalie de markup : `None` laisse `_parse_table` la journaliser, là où
    un repli irait lire une table décorative hors composant.
    """
    container = soup.find(attrs={"wire:snapshot": True})
    if container is not None:
        return container.find("table")
    return soup.find("table")


def _raw_rows(html: str) -> list[list[str]]:
    """Cellules des lignes servies, alignées ou non ; un message sur une cellule n'en est pas une."""
    table = _find_table(BeautifulSoup(html, "lxml"))
    if table is None:
        return []
    rows = [
        [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        for tr in table.select("tbody tr")
    ]
    return [cells for cells in rows if len(cells) > 1]


def _parse_table(html: str) -> list[dict[str, str]]:
    """Lignes du classement : une ligne = {clé de colonne → texte de la cellule}.

    `thead` et `tbody` partagent les mêmes conditions d'affichage Livewire
    (`<!--[if BLOCK]-->`), donc l'alignement en-tête ↔ cellule est garanti ; une
    ligne au compte divergent est une anomalie, journalisée et sautée plutôt
    que décalée.

    Deux anomalies structurelles sont journalisées (`<table>` absente, ou
    aucune clé `sortBy` dans le `thead` : le markup a changé) car un import
    silencieux à 0 participant ne se distinguerait pas d'un succès. À
    l'inverse, un `<tbody>` vide (épreuve créée mais pas encore chronométrée)
    est un cas légitime : `[]` sans un mot.
    """
    table = _find_table(BeautifulSoup(html, "lxml"))
    if table is None:
        logger.warning("Page de classement sans <table> : markup chronoplace inattendu.")
        return []
    keys = _column_keys(table)
    if not any(keys):
        logger.warning(
            "Aucune clé de colonne (wire:click=\"sortBy(...)\") dans le <thead> : "
            "markup chronoplace inattendu."
        )
        return []
    rows = []
    for tr in table.select("tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cells) != len(keys):
            logger.warning("Ligne ignorée : %d cellules pour %d colonnes", len(cells), len(keys))
            continue
        rows.append({key: value for key, value in zip(keys, cells, strict=True) if key})
    return rows


def _time_or_empty(raw: str) -> str:
    """Temps normalisé, ou "" si la valeur n'en est pas un."""
    normalized = normalize_time((raw or "").strip())
    return normalized if _TIME_RE.match(normalized) else ""


# Marqueurs connus d'une cellule de temps vide de sens (case vide, tiret cadratin
# de split non chronométré, écart nul ou signé) : leur rejet par `_time_or_empty`
# est normal et ne doit rien journaliser.
_KNOWN_NON_TIME_VALUES = ("", "—", "--")


def _is_unknown_time_rejection(raw: str) -> bool:
    """Vrai si `_time_or_empty` rejette `raw` sans que ce soit un marqueur connu.

    Distingue le cas légitime (`""`, `—`, `--`, `+5:16`) d'un format de temps
    réellement inattendu (ex. un champ de plus ajouté par le site) : ce dernier ne
    doit pas se noyer en DNF silencieux (Important 2 de la revue).
    """
    value = (raw or "").strip()
    if value in _KNOWN_NON_TIME_VALUES or value.startswith("+"):
        return False
    return _time_or_empty(value) == ""


# Colonnes passées à `_time_or_empty` dans `_build_result` : le temps total, plus
# les 5 splits positionnels. `ecart` et `nb_tours` n'en font pas partie : ce ne
# sont pas des temps (cf. `raw_data`).
_TIME_COLUMNS = ("temps", *_SPLIT_FIELDS.keys())


def _log_unknown_time_rejections(rows: list[dict[str, str]], slug: str) -> None:
    """Signal agrégé (une fois par épreuve, pas une fois par cellule) des rejets
    de temps au format inconnu. Pas d'état global : tout vit dans cet appel.

    L'échantillon nomme la colonne, car la conséquence en dépend : seul un rejet
    sur `temps` prive la participation de temps total, donc la fait classer DNF
    par `mapping.derive_status` ; un split rejeté laisse juste ce segment vide.
    """
    unknown = [
        f"{column}={row[column]!r}"
        for row in rows
        for column in _TIME_COLUMNS
        if column in row and _is_unknown_time_rejection(row[column])
    ]
    if unknown:
        logger.warning(
            "Épreuve %s : %d cellule(s) de temps au format inattendu — un rejet "
            "sur « temps » fait classer la participation DNF, un rejet sur un "
            "split laisse le segment vide (échantillon : %s)",
            slug, len(unknown), unknown[:5],
        )


#: Préfixe du `<h2>` qui porte l'épreuve depuis le markup de 2026 (#979).
_H2_RACE = re.compile(r"^Classement\s*[–-]\s*")


def _event_name(html: str, slug: str, race: str = "") -> str:
    """Nom de la Course : « <événement> - <épreuve> ».

    Le nom de l'épreuve **doit** y figurer, sinon deux épreuves d'un même
    événement partageant date et type fusionneraient (`uq_course_identity`).
    Depuis 2026, le `<h1>` ne porte plus que l'événement (#979) : l'épreuve vient
    de `analyticsContext.epreuve_name` (`race`), à défaut du `<h2>`
    « Classement – <épreuve> ». L'ancien `<h1>` la portait déjà :
    `qualify_event_name` ne l'ajoute pas deux fois.
    Replis de l'événement : meta `description` privée de son préfixe
    « Résultats », puis slug.
    """
    soup = BeautifulSoup(html, "lxml")
    if not race:
        for h2 in soup.find_all("h2"):
            text = collapse_spaces(h2.get_text(" ", strip=True))
            if _H2_RACE.match(text):
                race = _H2_RACE.sub("", text)
                break
    return qualify_event_name(_event_title(soup, slug), race)


def _event_title(soup: BeautifulSoup, slug: str) -> str:
    h1 = soup.find("h1")
    if h1:
        text = collapse_spaces(h1.get_text(" ", strip=True))
        if text:
            return text
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        return re.sub(r"^Résultats\s+", "", meta["content"].strip())
    return slug.replace("-", " ").title()


def _enumerate_races(html: str, slug: str) -> list[tuple[str, str]]:
    """Tabs d'épreuves : `(id, label)` dans l'ordre du document, dédupliqués.

    Le libellé est le texte du lien (« Spay'cific Triathlon S »), servi tel quel
    à `on_heat_start`. Filtre sur le slug de l'événement courant : un lien vers un
    autre événement n'a rien à faire dans l'import. `urlparse(href).path`
    neutralise le cas d'un href absolu (`https://www.chronoplace.fr/classement/...`) :
    sans lui, un passage du site aux URLs absolues ferait disparaître les épreuves
    sœurs en silence.
    """
    pattern = re.compile(rf"^/classement/{re.escape(slug)}/epreuve/(\d+)/?$")
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        m = pattern.match(urlparse(a["href"].strip()).path)
        if not m:
            continue
        race_id = m.group(1)
        if race_id in seen:
            continue
        seen.add(race_id)
        label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        out.append((race_id, label))
    return out


def _event_type(analytics: dict, event_name: str) -> str:
    """Type d'épreuve, classé sur le **nom d'épreuve**.

    `analyticsContext.event_type` décrit l'**événement**, pas l'épreuve : celui de
    Spay'cific est typé « Triathlon » alors qu'il porte aussi un swimrun, celui
    du Bike & Run de Lèves aussi. Il ne sert donc qu'en dernier recours.

    Le titre de l'événement (`<h1>`) sert de **contexte** au nom d'épreuve, sans
    lui être concaténé : une épreuve jeune nommée par sa catégorie d'âge
    (« Mini poussins ») prend le sport du titre, un « Trail 12 km » garde le
    sien (#1095).
    """
    race = analytics.get("epreuve_name")
    if race:
        return classify_event_type(
            race, context=event_name or analytics.get("event_type") or ""
        )
    return classify_event_type(analytics.get("event_type") or event_name)


def _is_relay_category(category: str) -> bool:
    """Vrai si la catégorie désigne une équipe (« Relais Mixte », « Duo Masculin »)."""
    return heat_is_relay(category)


def _fetch(client: httpx.Client, path: str, *, message_404: str | None = None) -> str:
    """GET sur le site. 404 → `ValueError` explicite (le site exige slug + id exacts).

    `message_404` permet aux appelants dont la page 404 n'est pas un classement
    (l'annuaire /recherche, par ex.) de fournir un message adapté : le défaut
    parle d'« épreuve », ce qui serait trompeur ailleurs.
    """
    response = client.get(f"{BASE_URL}{path}")
    if response.status_code == 404:
        raise MissingResultsError(
            message_404
            or f"Épreuve chronoplace introuvable ({path}) : slug obsolète ou épreuve retirée."
        )
    response.raise_for_status()
    return response.text


def _parse_event_date(html: str, slug: str) -> date | None:
    """Date lue sur la carte de l'annuaire qui pointe vers ce slug.

    La carte porte `<time datetime="2025-09-21 00:00:00">21 septembre 2025</time>`
    dans un ancêtre du lien : on remonte les parents jusqu'à le trouver. Repli sur
    le texte français si l'attribut manque.

    Garde-fou : un ancêtre n'est retenu que s'il ne contient qu'un seul lien
    `/classement/` — sur un markup aplati (cartes non isolées par un conteneur
    propre), un ancêtre plus large engloberait plusieurs événements et son
    premier `<time>` en document ne serait pas forcément le bon. Mieux vaut
    `None` (contrat du design) qu'une date d'un autre événement.
    """
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        if f"/classement/{slug}/" not in a["href"]:
            continue
        node = a
        for _ in range(6):
            node = node.parent
            if node is None:
                break
            time_el = node.find("time")
            if not time_el:
                continue
            if len(node.find_all("a", href=_RANKING_HREF_RE)) > 1:
                continue  # ancêtre trop large : plusieurs événements dedans
            try:
                return date.fromisoformat((time_el.get("datetime") or "")[:10])
            except ValueError:
                return parse_fr_date(time_el.get_text(" ", strip=True))
    return None


def _fetch_event_date(client: httpx.Client, slug: str, year: str, category_label: str) -> date | None:
    """Date de l'événement via l'annuaire filtré (1 requête). `None` en cas de doute.

    La page de classement ne porte aucune date. Filtrer par année + catégorie
    ramène l'annuaire à une seule page, donc pas de pagination à parcourir.
    """
    if not year:
        logger.info("Date non cherchée pour %s : année d'événement inconnue.", slug)
        return None
    category_id = _CATEGORY_IDS.get((category_label or "").strip().lower())
    if not category_id:
        logger.info("Date non cherchée pour %s (catégorie %r inconnue)", slug, category_label)
        return None
    path = f"/recherche?module=classement&annee={year}&categorie={category_id}"
    try:
        html = _fetch(
            client,
            path,
            message_404=f"Annuaire chronoplace introuvable ({path}).",
        )
    except (ValueError, httpx.HTTPError) as exc:
        logger.warning("Annuaire /recherche indisponible pour %s : %s", slug, exc)
        return None
    return _parse_event_date(html, slug)


def _build_result(
    row: dict[str, str],
    *,
    url: str,
    event_name: str,
    event_type: str,
    event_date: date | None,
    is_team: bool,
) -> ScrapedResult:
    """Une ligne de classement → un participant.

    `status` reste vide : aucun label DNF/DNS/DSQ n'a été observé sur les épreuves
    sondées, et `services/mapping.derive_status` applique alors son heuristique.
    """
    category = (row.get("categorie") or "").strip()
    is_relay = bool(is_team) or _is_relay_category(category)
    # `get_text(" ")` double les espaces autour des balises (« A  /  B »).
    name = " ".join((row.get("nom") or "").split())
    club = (row.get("club") or "").strip()
    # Épreuve 551 : colonne « Équipe » vide, l'équipe est publiée sous « Club ».
    if is_team and not name and club:
        name, club = club, ""
    surname, firstname = (name, "") if is_relay else split_athlete_name(name)

    result = ScrapedResult(source_url=url, provider="chronoplace")
    result.event_name = event_name
    result.event_type = event_type
    result.event_date = event_date
    result.athlete_name = surname
    result.athlete_firstname = firstname
    result.bib_number = (row.get("dossard") or "").strip()
    result.club = club
    result.category = category
    result.gender = (row.get("genre") or "").strip()
    result.rank_overall = normalize_rank(row.get("position"))
    result.rank_gender = normalize_rank(row.get("clasmt_genre"))
    # rank_category reste None : aucune colonne source ne le porte (contrairement
    # à `status`, aucune classe cachée n'a été observée à corriger davantage).
    result.total_time = _time_or_empty(row.get("temps", ""))
    for column, field in _SPLIT_FIELDS.items():
        setattr(result, field, _time_or_empty(row.get(column, "")))
    result.is_relay = is_relay
    # Tout le brut est conservé : `nb_tours` et `ecart` ne vivent que là.
    result.raw_data = dict(row)
    return result


#: Écart relatif maximal des temps d'une épreuve **à durée fixe** : tout le
#: monde est arrêté à la même heure (9 % mesurés sur le SwimRun Spay'cific 566,
#: 0 % sur les 24 h VTT de 493). Une épreuve à tours fixés s'étale bien plus
#: (91 % sur le Vétathlon de la Colmont 551, abandons compris). Sondage :
#: docs/superpowers/specs/2026-09-30-chronoplace-tours-sondage.md.
_FIXED_DURATION_MAX_SPREAD = 0.2

#: Part minimale des lignes au maximum de tours pour conclure à des tours fixés :
#: 94 % sur 551, contre 5 % et 50 % sur les durées fixes 566 et 493. En dessous,
#: le format n'est pas établi, et déclarer DNF tous ceux sous le maximum
#: effacerait le classement d'une durée fixe au premier abandon précoce.
_FIXED_LAPS_MIN_SHARE_AT_MAX = 0.8


def _apply_lap_format(results: list[ScrapedResult], slug: str) -> None:
    """Épreuve classée au nombre de tours (#993) : durée fixe ou tours fixés.

    La source ne dit pas lequel (ni le snapshot Livewire, ni la page) : les
    données le disent. Si les tours varient, un temps quasi constant signe une
    durée fixe, et l'épreuve est marquée `ranked_by_laps` (le temps ne compare
    rien). Sinon, et seulement si une nette majorité a bouclé le maximum de
    tours, ce sont des tours fixés : une ligne sous ce maximum est un abandon, le
    seul que publie la source. Entre les deux, on ne touche à rien.
    """
    laps = {id(r): _lap_count(r) for r in results}
    counted = [count for count in laps.values() if count is not None]
    if len(set(counted)) < 2:
        return
    seconds = [to_seconds(r.total_time) for r in results if r.total_time]
    seconds = [value for value in seconds if value]
    if seconds and (max(seconds) - min(seconds)) / max(seconds) <= _FIXED_DURATION_MAX_SPREAD:
        for result in results:
            result.ranked_by_laps = True
        logger.info("Épreuve chronoplace %s : durée fixe, classée au nombre de tours.", slug)
        return
    maximum = max(counted)
    if sum(1 for count in counted if count == maximum) / len(counted) < _FIXED_LAPS_MIN_SHARE_AT_MAX:
        logger.warning(
            "Épreuve chronoplace %s : tours variables, format indéterminé ; classement laissé tel quel.",
            slug,
        )
        return
    dnf_count = 0
    for result in results:
        count = laps[id(result)]
        if count is None or count >= maximum or result.status:
            continue
        # Invariant du dépôt : un non-finisher n'a ni temps total ni rang.
        result.status = STATUS_DNF
        result.total_time = ""
        result.rank_overall = result.rank_gender = result.rank_category = None
        dnf_count += 1
    if dnf_count:
        logger.info(
            "Épreuve chronoplace %s : %d abandon(s) sous les %d tours.", slug, dnf_count, maximum
        )


def _lap_count(result: ScrapedResult) -> int | None:
    raw = str(result.raw_data.get("nb_tours", "")).strip()
    return int(raw) if raw.isdigit() else None


def _race_results(
    html: str, url: str, slug: str, event_date: date | None, extra_pages: Sequence[str] = ()
) -> list[ScrapedResult]:
    """HTML d'une page de classement (+ pages suivantes) → participants. Pur : aucune requête."""
    snapshot = _parse_snapshot(html)
    analytics = snapshot.get("analyticsContext") or {}
    event_name = _event_name(html, slug, analytics.get("epreuve_name") or "")
    event_type = _event_type(analytics, event_name)
    is_team = bool(snapshot.get("isTeam"))
    rows = [row for page in (html, *extra_pages) for row in _parse_table(page)]
    _log_unknown_time_rejections(rows, slug)
    results = [
        _build_result(
            row,
            url=url,
            event_name=event_name,
            event_type=event_type,
            event_date=event_date,
            is_team=is_team,
        )
        for row in rows
    ]
    _apply_lap_format(results, slug)
    # Une identité vide fusionne toutes ces lignes à l'import (#897).
    nameless = sum(1 for r in results if not r.athlete_name and not r.athlete_firstname)
    if nameless:
        logger.warning(
            "Épreuve chronoplace %s : %d ligne(s) sans nom ni équipe.", slug, nameless
        )
    return results


def _resolve_race_id(client: httpx.Client, slug: str) -> str:
    """Id de la première épreuve d'un événement, pour une URL sans `/epreuve/<id>`.

    Le site redirige bien `/classement/<slug>` vers cette épreuve, mais la
    redirection **perd la query string** : suivre le 302 avec `?perPage=all`
    rendrait les 50 premières lignes seulement. On résout donc l'id d'abord.
    """
    html = _fetch(client, f"/classement/{slug}")
    race_id = str(_parse_snapshot(html).get("epreuveId") or "")
    if not race_id:
        raise MissingResultsError(f"Aucune épreuve trouvée pour l'événement chronoplace « {slug} ».")
    return race_id


def scrape_event_all(url: str) -> list[ScrapedResult]:
    """Tous les participants de **toutes** les épreuves de l'événement.

    Contrat historique conservé pour les tests et les appelants directs :
    délègue au fan-out (`scrape_event_fanout`) sans `cache_probe` ni
    `on_heat_start`. Coût : une requête par page, plus la page
    vide qui clôt chaque épreuve et une pour la date.
    """
    results, _trace = scrape_event_fanout(url)
    return results


def scrape_event_fanout(
    url: str,
    *,
    cache_probe: Callable[[str], bool] | None = None,
    on_heat_start: Callable[[str, str, int, int], None] | None = None,
) -> tuple[list[ScrapedResult], FanoutTrace]:
    """Fan-out par épreuve — patron cache TTL par sous-unité (épique #195).

    La page pointée par l'URL liste les épreuves sœurs (onglets) : chacune est
    une sous-unité, avec sa propre `source_url` (`_race_source_url`), et
    donc son propre horizon de cache TTL. `cache_probe(sub_url)` permet de
    sauter une épreuve fraîche **avant** sa requête. `on_heat_start` est
    notifié une fois par épreuve **effectivement scrapée**, avec `total = len(à
    scraper)` — la progression ne saute plus d'indices sur un ré-import
    majoritairement caché.

    La date d'événement (une requête d'annuaire) reste en amont : elle vaut
    pour l'événement entier — la déplacer dans la boucle irait la re-chercher
    autant de fois qu'il y a d'épreuves.
    """
    trace = FanoutTrace()
    all_results: list[ScrapedResult] = []
    slug, race_id = _parse_url(url)

    with http.client(timeout=30, headers=HEADERS) as client:
        if not race_id:
            race_id = _resolve_race_id(client, slug)
        html = _fetch(client, _race_path(slug, race_id))

        analytics = _parse_snapshot(html).get("analyticsContext") or {}
        event_date = _fetch_event_date(
            client, slug, analytics.get("event_year", ""), analytics.get("event_type", "")
        )

        # Énumération : ordre des onglets. L'épreuve demandée y figure en
        # règle générale — on la préfixe sinon (redirection vers une épreuve
        # non listée), avec le libellé du `<h1>` comme repli.
        enumerated = _enumerate_races(html, slug)
        if not any(eid == race_id for eid, _ in enumerated):
            enumerated = [(race_id, _event_name(html, slug))] + enumerated

        trace.heats_enumerated = len(enumerated)

        # Pré-filtre : le total notifié à `on_heat_start` doit être le nombre
        # d'épreuves effectivement scrapées, pas le nombre énuméré, sinon un
        # ré-import majoritairement caché paraîtrait sauter des indices.
        to_scrape: list[tuple[str, str, str]] = []
        for sub_id, sub_label in enumerated:
            sub_url = _race_source_url(slug, sub_id)
            if cache_probe is not None and cache_probe(sub_url):
                trace.heats_cached += 1
                trace.cached_urls.append(sub_url)
                continue
            to_scrape.append((sub_id, sub_label, sub_url))

        # L'épreuve en tête a déjà été GETée pour lire les onglets et
        # l'analyticsContext. Si elle est à scraper, on réutilise ce HTML —
        # sinon (cache_probe True dessus), elle est sautée comme les autres.
        total = len(to_scrape)
        for index, (sub_id, sub_label, sub_url) in enumerate(to_scrape, start=1):
            if on_heat_start is not None:
                on_heat_start(sub_id, sub_label, index, total)
            try:
                if sub_id == race_id:
                    page = html
                else:
                    page = _fetch(client, _race_path(slug, sub_id))
                all_results.extend(
                    _race_results(
                        page, sub_url, slug, event_date, _more_pages(client, slug, sub_id, page)
                    )
                )
            except Exception as exc:
                # Isolation d'échec par épreuve : les autres continuent.
                logger.warning("Épreuve %s ignorée : %s", sub_id, exc)
                trace.failures.append({"heat_slug": sub_id, "reason": str(exc)})

    return all_results, trace

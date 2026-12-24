"""
Scraper for wiclax G-Live results (chronosmetron.wiclax-results.com, etc.)
URL example:
  https://chronosmetron.wiclax-results.com/G-Live/g-live.html
    ?f=../Triathlon%20de%20la%20Roche%202026/Triathlon%20de%20la%20Roche.clax&B=6159

The .clax file is an XML file containing all results.
We fetch it and find the competitor by bib number (B param).
"""
import logging
import re
import xml.etree.ElementTree as ET  # annotations de type seulement
from collections.abc import Callable
from urllib.parse import (
    parse_qs,
    quote,
    unquote,
    urlencode,
    urljoin,
    urlparse,
    urlunparse,
)

import httpx
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring as parse_xml

from app.core import http
from app.core.athlete_identity import athlete_identity_keys
from app.core.text import strip_accents
from app.core.youth import is_youth

from .base import (
    STATUS_DNF,
    STATUS_DNS,
    STATUS_DSQ,
    FanoutTrace,
    MissingResultsError,
    ScrapedResult,
    UnhandledUrlError,
)
from .classify import classify_event_type
from .utils import (
    DEFAULT_HEADERS,
    MAX_RELAY_TEAMMATES,
    MIN_RELAY_TEAMMATES,
    derive_status_from_label,
    heat_is_relay,
    normalize_rank,
    normalize_time,
    parse_fr_date,
    qualify_event_name,
    split_athlete_name,
    to_seconds,
)

logger = logging.getLogger(__name__)



HEADERS = {**DEFAULT_HEADERS}


# Attributs candidats (forward-compat) ; le vrai signal Wiclax est le flag np.
_STATUS_ATTRS = ("Status", "status", "State", "state", "Etat", "etat", "st")


def _competitor_status(comp: ET.Element) -> str:
    """Statut explicite d'un élément (E/Competitor/R) ; "" sinon.

    Découverte (épreuve réelle) : Wiclax ne pose pas d'attribut de statut nommé
    mais un flag binaire np="1" sur le <E> pour les non-partants (→ DNS), comme
    TimePulse. Les attributs nommés restent scannés par sécurité/forward-compat.
    """
    for name in _STATUS_ATTRS:
        val = comp.get(name)
        if val:
            status = derive_status_from_label(val)
            if status:
                return status
    if (comp.get("np") or "").strip() not in ("", "0"):
        return STATUS_DNS
    return ""


def _parse_competitor(comp, url: str, event_name: str, event_type: str) -> ScrapedResult:
    """Build a ScrapedResult from a single competitor XML element.
    Handles both Wiclax Competitor/Runner format and TimePulse-style E format.
    """
    result = ScrapedResult(source_url=url, provider="wiclax", bib_number=_display_bib(comp))

    # p= (parcours) gives per-competitor discipline in ChronoSmetron format
    # e.g. "Triathlon M", "Triathlon L", "Relais S" — takes priority over root event name
    p_attr = comp.get("p") or comp.get("P") or ""
    if p_attr:
        result.is_relay = heat_is_relay(p_attr)
        # Chaque parcours ChronoSmetron est une épreuve distincte : classement
        # propre et dossards réutilisés d'un parcours à l'autre. On qualifie le
        # nom de course par le parcours pour éviter que plusieurs parcours de même
        # type ne fusionnent en une seule Course (issue #21 : collisions de
        # dossards → participants manquants, rangs dupliqués).
        # Le parcours seul est classé, l'épreuve servant de contexte : « S Duo »
        # d'un swimrun reprend le sport de l'épreuve, un « Trail 12 km » d'un
        # triathlon reste un trail (#941).
        event_type = classify_event_type(p_attr, context=event_name)
        event_name = qualify_event_name(event_name, p_attr)

    result.event_name = event_name
    result.event_type = event_type

    # Try standard Competitor/Runner attributes first
    name = comp.get("Name") or comp.get("name") or ""
    firstname = comp.get("FirstName") or comp.get("firstname") or ""
    if not name and not firstname:
        full = _get_competitor_fullname(comp)
        if full:
            surname, fname = split_athlete_name(full)
            name, firstname = surname, fname

    result.athlete_name = name
    result.athlete_firstname = firstname
    result.club = comp.get("Club") or comp.get("club") or comp.get("c") or ""
    result.category = comp.get("Category") or comp.get("category") or comp.get("ca") or ""
    result.gender = comp.get("Gender") or comp.get("gender") or comp.get("x") or ""
    # Rang général : Rank/rank en format Competitor uniquement. En ChronoSmetron
    # E/R le rang N'EST PAS stocké (l'attribut `v` est le dossard réel, pas le
    # rang) → il est calculé au tri par scrape_event_all (_compute_er_ranks).
    result.rank_overall = normalize_rank(comp.get("Rank") or comp.get("rank"))
    result.rank_category = normalize_rank(
        comp.get("CategoryRank") or comp.get("categoryrank")
    )
    result.rank_gender = normalize_rank(
        comp.get("GenderRank") or comp.get("genderrank")
    )
    result.total_time = normalize_time(comp.get("Time") or comp.get("time") or "")

    stages = comp.findall(".//SplitTime") + comp.findall(".//Stage")
    raw: dict = {}
    for s in stages:
        sname = (s.get("Name") or s.get("name") or "").lower()
        stime = normalize_time(s.get("Time") or s.get("time") or "")
        raw[f"split_{sname}"] = stime
        if "swim" in sname or "natation" in sname or "nage" in sname:
            if not result.swim_time:
                result.swim_time = stime
        elif "t1" in sname:
            if not result.t1_time:
                result.t1_time = stime
        elif "bike" in sname or "velo" in sname or "vélo" in sname or "cycle" in sname:
            if not result.bike_time:
                result.bike_time = stime
        elif "t2" in sname:
            if not result.t2_time:
                result.t2_time = stime
        elif "run" in sname or "cap" in sname or "course" in sname:
            if not result.run_time:
                result.run_time = stime

    result.status = _competitor_status(comp)
    if result.status in (STATUS_DNF, STATUS_DNS, STATUS_DSQ):
        result.total_time = ""
        result.rank_overall = None
        result.rank_category = None
        result.rank_gender = None

    result.raw_data = raw
    return result


# Sauts max dans la chaîne « page épreuve → coquille → iframe G-Live ».
# Garde anti-boucle : une page qui se pointe elle-même s'arrête sur ValueError.
_MAX_RESOLVE_HOPS = 3
_RESULTS_HOST = "wiclax-results.com"


def _is_results_host(host: str) -> bool:
    """Domaine exact ou vrai sous-domaine : un suffixe brut suivrait aussi un
    host sosie du type `evilwiclax-results.com`."""
    return host == _RESULTS_HOST or host.endswith(f".{_RESULTS_HOST}")


def _find_glive_url(html: str, page_url: str) -> str | None:
    """URL absolue du moteur G-Live référencé par une <iframe> de la page.

    BeautifulSoup et non une regex : le `src` contient des apostrophes dès que le
    nom d'épreuve en a une (« LOC'orrida 2026.clax »), ce qui tronquait la capture
    d'une classe `[^"']*` et produisait un 404 (issue #35). Le parseur décode aussi
    les entités HTML. Le `src` est résolu contre l'URL de la page : correct pour un
    src absolu (ChronoWest) comme racine-relatif (ChronoSmetron).
    """
    soup = BeautifulSoup(html, "lxml")
    for iframe in soup.find_all("iframe"):
        src = iframe.get("src") or ""
        if "g-live.html" in src.lower():
            return urljoin(page_url, src)
    return None


def _find_wiclax_link(html: str, page_url: str) -> str | None:
    """Lien sortant menant à une page de résultats Wiclax, ou None.

    Deux formes, unifiées ici :
      - un lien vers `*.wiclax-results.com` (page événement ChronoSmetron) ;
      - un lien vers la coquille `/resultats/<slug>/` du même host (page épreuve
        WordPress d'un déploiement type ChronoWest). Le lien de nav
        `/resultats-des-courses-et-classement/` ne matche pas : on exige le
        segment `resultats` exact suivi d'un unique slug.
    """
    soup = BeautifulSoup(html, "lxml")
    host = urlparse(page_url).netloc.lower()
    for a in soup.find_all("a", href=True):
        target = urljoin(page_url, a["href"])
        parsed = urlparse(target)
        target_host = parsed.netloc.lower()
        if _is_results_host(target_host):
            # Les espaces du nom d'épreuve vivent tels quels dans le href.
            quoted_path = quote(parsed.path, safe="/%+").rstrip("/") + "/"
            return parsed._replace(path=quoted_path).geturl()
        if parsed.netloc.lower() == host and re.fullmatch(
            r"/resultats/[^/]+/?", parsed.path
        ):
            return target
    return None


def _resolve_to_wiclax_url(url: str, client: httpx.Client, _hops: int = 0) -> str:
    """Remonte de n'importe quelle page Wiclax jusqu'à l'URL du `g-live.html`.

    Chaîne : page épreuve WordPress → coquille `/resultats/<slug>/` → iframe
    G-Live. Une page portant directement l'iframe court-circuite les sauts.
    """
    if _hops >= _MAX_RESOLVE_HOPS:
        raise MissingResultsError(
            f"Trop de sauts en cherchant le moteur G-Live depuis : {url}"
        )

    resp = client.get(url, headers=HEADERS)
    resp.raise_for_status()

    glive_url = _find_glive_url(resp.text, url)
    if glive_url:
        return glive_url

    link = _find_wiclax_link(resp.text, url)
    if link:
        return _resolve_to_wiclax_url(link, client, _hops + 1)

    raise MissingResultsError(f"Impossible de trouver le lien G-Live dans la page Wiclax : {url}")


def _clax_event_date(event_elem: ET.Element):
    """Date de l'épreuve d'un `.clax`, `None` si le fichier n'en porte aucune.

    Trois attributs coexistent selon l'âge du fichier :
      - `dt1` : date ISO — absente des fichiers anciens ;
      - `dates` : libellé français (« dimanche 1 juin 2025 ») — le repli ;
      - `date` : numéro de série du logiciel. **Volontairement ignoré** : il vaut
        la date saisie à la création du fichier, parfois fausse (Couëron :
        sérial au 2024-10-01, épreuve courue le 2024-10-06). Pas de date vaut
        mieux qu'une date inventée.
    """
    from datetime import date as date_t

    iso = event_elem.get("dt1", "") or event_elem.get("Dt1", "")
    if iso:
        try:
            return date_t.fromisoformat(iso[:10])
        except ValueError:
            pass
    return parse_fr_date(event_elem.get("dates", "") or event_elem.get("Dates", ""))


def _clax_url(glive_url: str) -> str:
    """URL absolue du `.clax` depuis une URL de moteur `g-live.html?f=…`.

    Le `f=` est résolu contre l'URL réelle du `g-live.html` — et non contre un
    `/G-Live/` codé en dur. Ça couvre les deux familles connues : moteur sous
    `/G-Live/` avec un `f=` relatif (ChronoSmetron), et moteur sous
    `/wp-content/glive/` avec un `f=` racine-absolu (ChronoWest).

    Le fichier doit vivre sur le host du moteur ou sous `wiclax-results.com`.
    """
    f_param = parse_qs(urlparse(glive_url).query).get("f", [""])[0]
    if not f_param:
        raise UnhandledUrlError(f"Paramètre f= absent de l'URL G-Live : {glive_url}")
    clax_url = urljoin(glive_url, f_param)
    # `httpx.URL` et non `urlparse` : c'est lui qui choisit le host contacté.
    try:
        clax_host, glive_host = httpx.URL(clax_url).host, httpx.URL(glive_url).host
    except httpx.InvalidURL as exc:
        raise UnhandledUrlError(f"Paramètre f= illisible dans l'URL G-Live : {glive_url}") from exc
    if clax_host != glive_host and not _is_results_host(clax_host):
        raise MissingResultsError(f"Fichier de résultats hébergé hors du chronométreur : {glive_url}")
    return clax_url


def _fetch_clax(url: str) -> tuple[ET.Element, str, str, str, object]:
    """
    Fetch and parse a .clax XML file from a Wiclax G-Live URL.
    Directory URLs (no f= param) are resolved via iframe extraction first.
    Returns (root, clax_url, event_name, event_type, event_date).
    """
    with http.client(timeout=30) as client:
        # Toute URL qui ne porte pas déjà le `f=` du moteur (page épreuve, coquille
        # WordPress, annuaire ChronoSmetron) est remontée jusqu'au `g-live.html`.
        if not parse_qs(urlparse(url).query).get("f"):
            url = _resolve_to_wiclax_url(url, client)

        clax_url = _clax_url(url)
        f_param = parse_qs(urlparse(url).query).get("f", [""])[0]

        resp = client.get(clax_url, headers=HEADERS)
        resp.raise_for_status()
        # Les octets : le parseur lit l'encodage déclaré par le fichier (#1913).
        xml_content = resp.content

    root = parse_xml(xml_content)
    event_elem = next(
        (elem for elem in (root.find(".//Event"), root.find(".//RACE")) if elem is not None),
        root,
    )
    event_name = (
        event_elem.get("nom", "")
        or event_elem.get("Name", "")
        or event_elem.get("name", "")
        or unquote(f_param).split("/")[-1].replace(".clax", "")
    )
    event_type = classify_event_type(event_name)

    return root, clax_url, event_name, event_type, _clax_event_date(event_elem)


def _get_competitor_fullname(comp) -> str:
    """Extract full name from a competitor element (handles both XML formats)."""
    # Format 1: Competitor/Runner with Name + FirstName attributes
    name = comp.get("Name") or comp.get("name") or ""
    firstname = comp.get("FirstName") or comp.get("firstname") or ""
    if name or firstname:
        return re.sub(r"\s+", " ", f"{firstname} {name}").strip()
    # Format 2: TimePulse/Wiclax E element with n="Firstname\xa0SURNAME"
    n = comp.get("n") or comp.get("N") or ""
    return re.sub(r"[\s\xa0]+", " ", n).strip()


def _get_competitor_bib(comp) -> str:
    """Clé de jointure E↔R (et bib en format Competitor).

    En ChronoSmetron, `d` est l'identifiant interne (numéroté par vague, ex.
    5176) qui relie le <E> à son <R> — c'est la clé de jointure, PAS le dossard
    affiché (cf. _display_bib)."""
    return (comp.get("Bib") or comp.get("bib") or
            comp.get("d") or comp.get("D") or "")


def _display_bib(comp) -> str:
    """Dossard affiché à l'athlète.

    Format Competitor : attribut Bib. Format ChronoSmetron E/R : l'attribut `v`
    porte le *dossard réel* (« NumVoitureOuDosRéel », ex. 176) ; `d` n'est qu'un
    id interne préfixé par vague (ex. 5176). On préfère donc `v`, repli sur `d`.
    """
    return (comp.get("Bib") or comp.get("bib") or
            comp.get("v") or comp.get("V") or
            comp.get("d") or comp.get("D") or "")


def _compute_er_ranks(
    root: ET.Element, r_by_bib: dict[str, ET.Element]
) -> dict[str, tuple[int, int, int]]:
    """Rangs (général, sexe, catégorie) des finishers, calculés au tri par temps.

    ChronoSmetron ne stocke pas le classement dans le .clax : la page live le
    calcule en triant les finishers par temps total, au sein de chaque parcours
    (`p`). On reproduit ce tri. Le dict renvoyé est indexé par la clé de jointure
    `d` ; les non-finishers et temps absents sont exclus du classement.
    """
    from collections import defaultdict

    by_heat: dict[str, list[tuple[int, str, str, str]]] = defaultdict(list)
    for comp in root.iter("E"):
        d = comp.get("d") or comp.get("D")
        if not d:
            continue
        result_elem = r_by_bib.get(d)
        if result_elem is None:
            continue
        raw_t = result_elem.get("t", "")
        status = (_competitor_status(comp) or _competitor_status(result_elem)
                  or derive_status_from_label(raw_t))
        if status in (STATUS_DNF, STATUS_DNS, STATUS_DSQ):
            continue
        secs = to_seconds(normalize_time(raw_t))
        if not secs:
            continue
        heat = comp.get("p") or comp.get("P") or ""
        by_heat[heat].append((secs, d, comp.get("x") or "", comp.get("ca") or ""))

    ranks: dict[str, tuple[int, int, int]] = {}
    for entries in by_heat.values():
        entries.sort(key=lambda e: e[0])
        overall = 0
        gender_pos: dict[str, int] = defaultdict(int)
        cat_pos: dict[tuple[str, str], int] = defaultdict(int)
        for _secs, d, gender, cat in entries:
            overall += 1
            gender_pos[gender] += 1
            # Catégorie = même sexe + même catégorie (les catégories sont
            # genrées en triathlon FR : S2H/S2F distincts).
            cat_pos[(gender, cat)] += 1
            ranks[d] = (overall, gender_pos[gender], cat_pos[(gender, cat)])
    return ranks


# Codes `disc` Wiclax → discipline (trans="1"/disc="-1" = transition, traité à part).
_DISC_KIND = {"5": "swim", "0": "bike", "6": "run"}


def _segment_kind(s: ET.Element) -> str:
    if s.get("trans") == "1" or s.get("disc") == "-1":
        return "transition"
    return _DISC_KIND.get(s.get("disc") or "", "other")


def _segment_chain(segments: list[ET.Element], heat: str) -> list[tuple[int, str]]:
    """Splits « totaux » d'un parcours, ordonnés du départ à l'arrivée.

    Le `.clax` partage UN bloc <Segments> entre tous les parcours, chaque <S>
    étant scopé par l'attribut `pcs`. On filtre les segments du parcours, puis on
    voit chaque <S> comme une arête `ptg1→ptg2` et on prend le chemin du
    checkpoint de départ (`-999`) à l'arrivée (`999`) comptant le MOINS d'arêtes :
    il retient les segments totaux et écarte les tours/laps (qui subdivisent un
    total en plusieurs arêtes). Renvoie une liste de (index sN, nature) où
    nature ∈ {swim, bike, run, transition, other}.
    """
    from collections import defaultdict, deque

    adj: dict[str, list[tuple[str, int, ET.Element]]] = defaultdict(list)
    for idx, s in enumerate(segments):
        pcs = s.get("pcs") or ""
        names = {n.strip() for n in pcs.split(",") if n.strip()}
        # pcs vide → segment commun à tous les parcours (pas de filtrage).
        if names and heat and heat not in names:
            continue
        adj[s.get("ptg1")].append((s.get("ptg2"), idx, s))

    start, finish = "-999", "999"
    queue: deque[tuple[str, list[tuple[int, str]]]] = deque([(start, [])])
    visited = {start}
    while queue:
        node, path = queue.popleft()
        if node == finish:
            return path
        for nxt, idx, s in adj.get(node, []):
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, path + [(idx, _segment_kind(s))]))
    return []


def _heat_split_map(
    segments: list[ET.Element], heat: str
) -> tuple[dict[str, int], str | None]:
    """(mapping {slot ScrapedResult → index sN}, surcharge event_type | None).

    La discipline est déduite de la séquence des segments du parcours :
      - natation/vélo/CaP (+ T1/T2) → triathlon : slots swim/t1/bike/t2/run,
        pas de surcharge (on conserve l'event_type détecté depuis `p`).
      - CaP/vélo/CaP — course jeune run-bike-run, sans natation : 1re course à
        pied → slot swim, 2e course à pied → slot run, surcharge
        event_type="duathlon" pour que build_splits étiquette course1/bike/course2.
      - tout autre motif → rattachement par nature (best effort), sans surcharge.
    """
    chain = _segment_chain(segments, heat)
    if not chain:
        return {}, None

    discs = [kind for _idx, kind in chain if kind != "transition"]
    trans = [idx for idx, kind in chain if kind == "transition"]

    def _with_transitions(split_map: dict[str, int]) -> dict[str, int]:
        if len(trans) >= 1:
            split_map["t1"] = trans[0]
        if len(trans) >= 2:
            split_map["t2"] = trans[1]
        return split_map

    # Course jeune run-bike-run : pas de natation, deux courses à pied autour du vélo.
    if discs == ["run", "bike", "run"]:
        runs = [idx for idx, kind in chain if kind == "run"]
        bike = next(idx for idx, kind in chain if kind == "bike")
        return _with_transitions({"swim": runs[0], "bike": bike, "run": runs[1]}), "duathlon"

    # Triathlon (et défaut) : un slot par nature, premier segment rencontré.
    split_map: dict[str, int] = {}
    for idx, kind in chain:
        if kind in ("swim", "bike", "run") and kind not in split_map:
            split_map[kind] = idx
    return _with_transitions(split_map), None


def _fill_er_splits(
    result_elem: ET.Element,
    r: ScrapedResult,
    split_idx: dict[str, int],
) -> None:
    """Fill split times on r from a ChronoSmetron R element using split_idx."""
    def get(key: str) -> str:
        n = split_idx.get(key)
        return normalize_time(result_elem.get(f"s{n}", "")) if n is not None else ""

    if split_idx:
        r.swim_time = get("swim")
        r.t1_time   = get("t1")
        r.bike_time = get("bike")
        r.t2_time   = get("t2")
        r.run_time  = get("run")
    else:
        # Fallback when no <Segments> definition found (older events)
        r.swim_time = normalize_time(result_elem.get("s2", ""))
        r.t1_time   = normalize_time(result_elem.get("s3", ""))
        r.bike_time = normalize_time(result_elem.get("s4", ""))
        r.t2_time   = normalize_time(result_elem.get("s5", ""))
        r.run_time  = normalize_time(result_elem.get("s10", ""))


def _heat_label_slug(heat: str) -> str:
    """Slug canonique d'un parcours Wiclax (fan-out #195).

    Contraintes : stable (mémoïsable), ASCII, URL-safe, distinct pour deux
    parcours distincts. Un parcours vide (rare — `.clax` très anciens) rend
    la chaîne vide, à traiter en amont.
    """
    # NFKD + drop combining marks : « S-Open Femmes » → « S-Open Femmes »,
    # « 6-9 Ans » → « 6-9-ans » (compatible avec ASCII de sortie).
    stripped = strip_accents(heat or "")
    # Tout ce qui n'est pas [a-z0-9-] → tiret. Lower ensuite. On collapse les tirets.
    lowered = stripped.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    return slug


def _fully_unquote(value: str) -> str:
    """`unquote` répété jusqu'à stabilité.

    Absorbe un double encodage accidentel (`%2520` → `%20` → « espace ») — un
    lien copié depuis une page déjà encodée re-subit un encodage complet au
    lieu d'être repris tel quel (#786). `unquote` et non `unquote_plus` :
    `parse_qs` a déjà décodé un éventuel `+` en espace une fois, à l'entrée du
    query string — un `+` restant à ce stade est un `+` littéral, encodé
    `%2B` dans l'URL source (nom de fichier `.clax` avec un `+`), pas un
    second espace mal encodé. Le relire comme un espace corromprait
    silencieusement le nom de fichier réutilisé tel quel par `rescrape-db`.
    """
    while True:
        decoded = unquote(value)
        if decoded == value:
            return value
        value = decoded


def _normalize_wiclax_host(netloc: str) -> str:
    """Host insensible à la casse et au préfixe `www.` (#786).

    `chronosmetron.com` et `chronosmetron.wiclax-results.com` restent deux
    hosts distincts (page vitrine Joomla vs moteur G-Live — contenus
    différents, vérifié en prod) : seul le `www.` optionnel d'un **même** host
    est visé ici, pas un rapprochement entre alias.
    """
    netloc = netloc.lower()
    return netloc.removeprefix("www.")


def _sub_source_url(url: str, heat: str) -> str:
    """URL canonique d'un parcours Wiclax — clé de cache TTL et de dédup source_url.

    Convention : URL débarrassée de `B=` (dossard sélecteur), avec un paramètre
    neuf `parcours=<slug>` ajouté. `p=` n'est PAS employé : la source Wiclax
    l'utilise déjà en query sur certains flux, on ne veut pas rentrer en collision.
    Un parcours vide → URL sans qualification (compat rétro `.clax` monoparcours).

    Host et path/query normalisés (casse, `www.`, encodage) pour que deux URLs
    de forme différente mais de même ressource dédupliquent au même `attach()`
    (#786) — sinon la comparaison stricte de `course_source_repository.attach`
    y voit deux sources distinctes.
    """
    parsed = urlparse(_strip_athlete_param(url))
    params = [(k, v) for k, v in parse_qs(parsed.query, keep_blank_values=True).items()]
    # parse_qs rend {clé: [valeurs]} → aplatir en liste de paires pour préserver
    # l'unicité (pas de reconstruction de liste sur des paramètres non répétés).
    flat: list[tuple[str, str]] = []
    for key, values in params:
        for value in values:
            flat.append((key, _fully_unquote(value)))
    slug = _heat_label_slug(heat)
    if slug:
        # Écrase toute valeur `parcours=` préexistante — l'URL entrante ne doit pas
        # trancher à la place du fan-out.
        flat = [(k, v) for k, v in flat if k != "parcours"]
        flat.append(("parcours", slug))
    netloc = _normalize_wiclax_host(parsed.netloc)
    path = quote(_fully_unquote(parsed.path), safe="/")
    return urlunparse(parsed._replace(netloc=netloc, path=path, query=urlencode(flat)))


def _drop_orphans(
    by_heat: dict[str, list[ScrapedResult]], order: list[str], url: str,
) -> None:
    """Écarte les résultats sans attribut `p=` d'un événement multi-parcours.

    Un E sans `p=` (« DOSSARD INCONNU ***** ») créait une `Course` avec
    `source_url` = URL de l'événement, qui matchait au ré-import via
    `cached_result` et court-circuitait tout le fan-out (issue #195 sur
    Vertou 2026 ; symptôme aussi documenté par le bug #79). L'écart n'a lieu
    que sur un événement multi-parcours : un `.clax` mono-parcours où aucun E
    ne porte `p=` (legacy) reste importé entier (rétro-compat).

    Journalisation en WARNING : le cas reste rare et l'exploitant doit pouvoir
    remonter les orphelins à la source.
    """
    if len(by_heat) <= 1 or "" not in by_heat:
        return
    orphans = by_heat.pop("")
    order.remove("")
    logger.warning(
        "Wiclax %s : %d participant(s) orphelin(s) sans parcours écartés",
        url, len(orphans),
    )


def _iter_heat_results(
    root: ET.Element, base_url: str, event_name: str, event_type: str,
    event_date: object, segments: list[ET.Element],
) -> tuple[dict[str, list[ScrapedResult]], list[str]]:
    """Construit les `ScrapedResult` groupés par parcours.

    Retour : `(by_heat, order)` où `by_heat[heat]` liste les
    résultats du parcours et `order` préserve l'ordre d'apparition des parcours
    dans le `.clax` — critique pour reproduire fidèlement le rendu source dans
    le fan-out (index de progression, ordre des `Course` remontées).
    """
    by_heat: dict[str, list[ScrapedResult]] = {}
    order: list[str] = []

    def _add(heat: str, r: ScrapedResult) -> None:
        if heat not in by_heat:
            by_heat[heat] = []
            order.append(heat)
        by_heat[heat].append(r)

    # Format 1: Competitor / Runner / Participant elements
    for tag in ("Competitor", "COMPETITOR", "Runner", "RUNNER", "Participant"):
        found = list(root.iter(tag))
        if found:
            for comp in found:
                bib = comp.get("Bib") or comp.get("bib") or ""
                if not bib:
                    continue
                r = _parse_competitor(comp, base_url, event_name, event_type)
                r.event_date = event_date
                heat = comp.get("p") or comp.get("P") or ""
                _add(heat, r)
            return by_heat, order

    # Format 2: ChronoSmetron E/R elements (E = competitor, R = timing keyed by d=bib)
    split_cache: dict[str, tuple[dict[str, int], str | None]] = {}
    r_by_bib: dict[str, ET.Element] = {
        elem.get("d", ""): elem
        for elem in root.iter("R")
        if elem.get("d")
    }
    ranks_by_d = _compute_er_ranks(root, r_by_bib)
    for comp in root.iter("E"):
        join_key = _get_competitor_bib(comp)
        if not join_key:
            continue
        r = _parse_competitor(comp, base_url, event_name, event_type)
        # Seul `d` relie une équipe à ses équipiers du jumeau Indiv (#1269).
        r.raw_data["d"] = join_key
        heat = comp.get("p") or comp.get("P") or ""
        if heat not in split_cache:
            split_cache[heat] = _heat_split_map(segments, heat)
        split_map, event_type_override = split_cache[heat]
        if event_type_override:
            r.event_type = event_type_override
        result_elem = r_by_bib.get(join_key)
        if result_elem is not None:
            raw_t = result_elem.get("t", "")
            if not r.status:
                r.status = _competitor_status(result_elem) or derive_status_from_label(raw_t)
            if r.status in (STATUS_DNF, STATUS_DNS, STATUS_DSQ):
                r.total_time = ""
            elif not r.total_time:
                r.total_time = normalize_time(raw_t)
                _fill_er_splits(result_elem, r, split_map)
        if r.status in (STATUS_DNF, STATUS_DNS, STATUS_DSQ):
            r.rank_overall = r.rank_category = r.rank_gender = None
        else:
            rg = ranks_by_d.get(join_key)
            if rg is not None:
                r.rank_overall, r.rank_gender, r.rank_category = rg
        r.event_date = event_date
        _add(heat, r)

    _mark_team_heats(by_heat, order)
    return by_heat, order


#: Catégories d'équipe, les mêmes que chez TimePulse : mixte, hommes, femmes.
_TEAM_CATEGORIES = frozenset({"EQX", "EQM", "EQF"})
_INDIV_SUFFIX = re.compile(r"\s*-\s*indiv$")


def _mark_team_heats(by_heat: dict[str, list[ScrapedResult]], order: list[str]) -> None:
    """Type relais un parcours d'équipes que son nom ne désigne pas (#1213).

    Deux marqueurs mesurés, aucun mot d'équipe dans le parcours :
    - un jumeau « <parcours> - Indiv » (Raid de la Loire 2026 : « Tri-Kayak »
      classe les équipes, « Tri-Kayak - Indiv » leurs équipiers un par un) ;
    - une majorité stricte de catégories d'équipe (lac du Bouchet 2026 sur
      altichrono, « SWIMRUN S » tout en EQX, EQF, EQM).
    """
    # « Relais S-Indiv » (Sud Vendée 2026) comme « Tri-Kayak - Indiv » (#1253).
    twins = {_INDIV_SUFFIX.sub(" - indiv", p.lower()): p for p in by_heat}
    for heat, results in list(by_heat.items()):
        if not heat or heat not in by_heat:
            continue
        team_count = sum(1 for r in results if (r.category or "").upper() in _TEAM_CATEGORIES)
        twin = twins.get(f"{heat.lower()} - indiv")
        if twin is not None or team_count * 2 > len(results):
            for r in results:
                r.is_relay = True
        if twin is not None:
            # #1220 : le jumeau n'est pas une épreuve (chaque équipier y figure DNF,
            # sans temps), il nomme les équipiers de chaque équipe.
            _attach_teammates(results, by_heat.pop(twin))
            order.remove(twin)


def _team_key(name: str) -> str:
    """Nom d'équipe comparable, quel que soit l'ordre où le scraper a coupé ses mots."""
    return " ".join(sorted(strip_accents(name).lower().split()))


def _attach_teammates(teams: list[ScrapedResult], members: list[ScrapedResult]) -> None:
    """Rattache à chaque équipe ses équipiers : club d'abord, ceux dont le club
    porte son nom (#1220) ; identifiant interne `d` si aucun ne matche par club,
    ceux dont le `d` est celui de l'équipe suivi d'un chiffre (Sud Vendée 2026 :
    équipe 431, équipiers 4311 à 4313, club vide ou sans rapport, #1262). Pas le
    dossard affiché : au Relais M, équipe d=5431 v=431, équipiers d=54311
    v=51311 (#1269)."""
    by_club: dict[str, list[ScrapedResult]] = {}
    by_ident: dict[str, list[ScrapedResult]] = {}
    for m in members:
        if m.club:
            by_club.setdefault(_team_key(m.club), []).append(m)
        ident = m.raw_data.get("d", "")
        if ident.isdigit() and len(ident) > 1:
            by_ident.setdefault(ident[:-1], []).append(m)
    for team in teams:
        name = " ".join(filter(None, [team.athlete_name, team.athlete_firstname]))
        by_name = by_club.get(_team_key(name))
        teammates = by_name or by_ident.get(team.raw_data.get("d", ""), [])
        # Un équipier jeune laisse sa catégorie à l'équipe : le filtre de l'import
        # (#881) ne juge que la catégorie de la ligne.
        team.category = next(
            (m.category for m in teammates if is_youth("", m.category)), team.category
        )
        # Hors bornes ou sans nom et prénom, l'équipe reste entière, comme un
        # libellé indécoupable (#895).
        if not all(m.athlete_name and m.athlete_firstname for m in teammates):
            continue
        # Un équipier de plusieurs relais figure une fois par relais dans le jumeau
        # (#1283) : il ne compte qu'une fois, à sa première place, sous la clé
        # d'identité de l'import (FR-010).
        distinct: dict[tuple[str | None, str | None], ScrapedResult] = {}
        for m in teammates:
            distinct.setdefault(athlete_identity_keys(m.athlete_name, m.athlete_firstname), m)
        if MIN_RELAY_TEAMMATES <= len(distinct) <= MAX_RELAY_TEAMMATES:
            team.teammates = tuple((m.athlete_name, m.athlete_firstname) for m in distinct.values())
            # Matched by club, that club is the team name: it says nothing of each member.
            if not by_name:
                team.teammate_clubs = tuple(m.club for m in distinct.values())


def scrape_event_all(url: str) -> list[ScrapedResult]:
    """
    Fetch ALL participants from a Wiclax .clax event file.

    Contrat historique conservé (utilisé par les tests unitaires et
    l'échappatoire du `Provider`) : une seule requête sur le `.clax`, tous les
    parcours confondus, aucun découpage `Course.source_url` par parcours.

    Le chemin nominal passe désormais par `scrape_event_fanout` (voir #195).
    """
    root, _, event_name, event_type, event_date = _fetch_clax(url)
    segs_elem = root.find(".//Segments")
    segments = list(segs_elem) if segs_elem is not None else []
    base_url = _strip_athlete_param(url)
    by_heat, order = _iter_heat_results(
        root, base_url, event_name, event_type, event_date, segments,
    )
    results: list[ScrapedResult] = []
    for heat in order:
        results.extend(by_heat[heat])
    return results


def scrape_event_fanout(
    url: str,
    *, cache_probe: Callable[[str], bool] | None = None,
    on_heat_start: Callable[[str, str, int, int], None] | None = None,
) -> tuple[list[ScrapedResult], FanoutTrace]:
    """Fan-out par parcours d'un événement Wiclax (issue #195).

    Le `.clax` XML est **partagé** par tous les parcours de l'événement — une
    seule requête réseau suffit. Le fan-out logique est en aval du fetch, il
    n'économise donc aucun trafic : le gain est l'**intégrité du cache TTL au
    niveau parcours**. Un parcours frais côté cache TTL n'est ni reconstruit ni
    persisté (sa `Course` en base garde son `scraped_at`, son `source_url` et
    ses participations inchangés) ; un parcours disparu d'un ré-import n'est pas
    silencieusement retiré (aucune reconstruction implicite).

    URL canonique d'un parcours : `<url sans B=>&parcours=<slug>`. Le paramètre
    `parcours=` est neuf : Wiclax emploie déjà `p=` en query sur certains flux,
    on n'y rentre pas en collision. `_sub_source_url` est la SEULE définition
    de cette URL — elle sert simultanément de clé au `cache_probe` et de
    `ScrapedResult.source_url` de tous les résultats du parcours (persistée en
    `Course.source_url`).

    `on_heat_start(slug, label, index, total)` est notifié **avant** le
    traitement d'un parcours non caché — jamais pour un parcours sauté
    (cache_probe → True). `total` = nombre de parcours à traiter, pas nombre
    énuméré, sinon la progression sauterait des indices sur un ré-import
    majoritairement caché.

    Retour : `(results, trace)`. `trace.heats_imported` reste à 0 ici — dérivé
    par `import_service` via l'invariant.
    """
    trace = FanoutTrace()
    all_results: list[ScrapedResult] = []

    root, _, event_name, event_type, event_date = _fetch_clax(url)
    segs_elem = root.find(".//Segments")
    segments = list(segs_elem) if segs_elem is not None else []
    base_url = _strip_athlete_param(url)

    by_heat, order = _iter_heat_results(
        root, base_url, event_name, event_type, event_date, segments,
    )
    _drop_orphans(by_heat, order, url)
    trace.heats_enumerated = len(order)

    # Pré-filtre les parcours à traiter — `heats_to_scrape` fixe le total notifié
    # à `on_heat_start`, sans quoi la progression sauterait des indices.
    heats_to_scrape: list[tuple[str, str]] = []
    for heat in order:
        sub_url = _sub_source_url(url, heat)
        if cache_probe is not None and cache_probe(sub_url):
            trace.heats_cached += 1
            trace.cached_urls.append(sub_url)
            continue
        heats_to_scrape.append((heat, sub_url))

    total_to_scrape = len(heats_to_scrape)
    for index, (heat, sub_url) in enumerate(heats_to_scrape, start=1):
        slug = _heat_label_slug(heat)
        label = heat or slug
        if on_heat_start is not None:
            on_heat_start(slug, label, index, total_to_scrape)
        try:
            all_results.extend(_finalize_heat(by_heat, heat, sub_url))
        except Exception as exc:
            logger.warning(
                "Parcours %s de %s en échec : %s", heat or "(sans nom)", url, exc,
            )
            trace.failures.append({"heat_slug": slug, "reason": str(exc)})

    return all_results, trace


def _finalize_heat(
    by_heat: dict[str, list[ScrapedResult]], heat: str, sub_url: str,
) -> list[ScrapedResult]:
    """Finalise les résultats d'un parcours pour le fan-out.

    Fixe leur `source_url` à l'URL canonique du parcours — c'est la clé du
    cache TTL, elle doit se retrouver en `Course.source_url` pour que le
    prochain `cache_probe` la reconnaisse.

    Isolé en helper pour rendre les échecs par parcours testables sans
    fabriquer un `.clax` corrompu (les tests monkeypatchent ce helper).
    """
    results = by_heat[heat]
    for r in results:
        r.source_url = sub_url
    return results


def _strip_athlete_param(url: str) -> str:
    """Remove the B= (athlete selector) parameter from a Wiclax G-Live URL."""
    parsed = urlparse(url)
    params = {k: v[0] for k, v in parse_qs(parsed.query).items() if k.upper() != "B"}
    return urlunparse(parsed._replace(query=urlencode(params)))



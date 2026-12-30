"""
Moteur partagé pour la plateforme Klikego / Breizh Chrono.

Les deux fournisseurs utilisent le même back-office. Leur page de résultats
charge l'intégralité de la liste (finishers + DNF/DNS/DSQ) dans une iframe
`/bc/resultats/course-result.jsp` qui embarque les données dans un
`<script id="data">` encodé base64 + XOR (clé 'K'). C'est la source de vérité,
contrairement à `/v8/evenement/resultats-search.jsp` qui n'expose que les
classés et sous-pagine.

Format d'une ligne (séparateur `|`), 14 champs, dans l'ordre où le JavaScript
de la page les déstructure (mesuré le 23/12/2026, #2024) :
  dossard|diploma|classement|classementCat|nom|cat|sexe|classementSexe|
  club_ou_ville|inter|officiel|reel|endurance|photo
`inter` n'est rempli que sur une requête `inter=<checkpoint>`, qui laisse alors
vides `classementSexe`, `officiel` et `reel`. Un autre nombre de champs lève, sauf
un `|` isolé dans un nom d'équipe (#2231, voir `decode_data_block`).
"""
import base64
import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date as _date
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from app.core.exceptions import ScraperError
from app.core.text import strip_accents

from .base import STATUS_DNF, STATUS_DNS, STATUS_DSQ, ScrapedResult
from .utils import heat_is_relay, is_masked_name, normalize_time

logger = logging.getLogger(__name__)

_XOR_KEY = ord("K")
_PAGE_SIZE = 50
_FIELD_COUNT = 14

#: #760 — concurrence des checkpoints inter (natation/T1/vélo/T2...) de
#: `fetch_inter_splits`. Chacun répète la pagination complète du heat
#: (`fetch_heat_rows`) : en séquentiel, un heat à 4 checkpoints multiplie par
#: 4 le nombre de requêtes déjà fait par `fetch_heat_rows` seul (confirmé :
#: 35 requêtes séquentielles pour un heat à 324 inscrits / 4 checkpoints).
#: Même prudence que `klikego._DETAIL_MAX_WORKERS` envers cette JSP dynamique.
_INTER_MAX_WORKERS = 10

# Les deux fronts terminent le <title> par «  - {code postal} - {ville} » ; ce
# marqueur borne le nom de l'épreuve, qui peut lui-même contenir des « - »
# (« Triathlon d'Angers - Entre Loire et Maine 2026 »).
_TITLE_LOCATION_RE = re.compile(r"\s-\s\d{5}\s-\s")

def course_name(event_name: str, heat_label: str) -> str:
    """Nom de course = « <Épreuve> - <Heat> ».

    Une Course du modèle EST un heat (cf. `models/course.py`), et son identité
    est (nom, date, type, relais). Sans le libellé du heat dans le nom, les heats
    d'une même épreuve partageant un type fusionnent en une seule course : à
    Dinard 2025 (Breizh Chrono), les six swimruns (Court/Medium/Long × Solo/Duo,
    tous classés `swimrun`) n'en formaient qu'une ; à Mesquer 2026 (Klikego), les
    heats poussins et pupilles (tous deux `triathlon`, tous deux non-relais)
    fusionnaient et un dossard réutilisé d'un heat à l'autre réattribuait
    silencieusement un résultat à un autre athlète (#308).

    Partagée par les deux fournisseurs de cette plateforme (Klikego et Breizh
    Chrono) — une seule définition évite qu'une seule des deux implémentations
    soit correcte (cf. #76).

    Les espaces sont compactés : la plateforme en sème des doubles dans ses
    libellés (« Triathlon Découverte  Aésio Mutuelle »).

    Le séparateur est un tiret ASCII (et non un cadratin « — ») : il reste
    tapable au clavier, donc trouvable en CTRL+F comme dans un futur champ de
    recherche.
    """
    parts = [p for p in (event_name, heat_label) if p]
    return " - ".join(" ".join(p.split()) for p in parts)


def parse_page_date(html: str) -> _date | None:
    """Première date d'une page de la plateforme : ISO (YYYY-MM-DD) d'abord,
    plus spécifique, puis le format FR (DD/MM/YYYY) du front live."""
    m = re.search(r'(\d{4}-\d{2}-\d{2})', html)
    if m:
        try:
            return _date.fromisoformat(m.group(1))
        except ValueError:
            pass
    m = re.search(r'(\d{2})/(\d{2})/(\d{4})', html)
    if m:
        try:
            return _date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return None


def norm_heat_label(label: str) -> str:
    """Clé de jointure d'un libellé de heat entre deux pages de la plateforme,
    qui ne diffèrent que par la casse et les espaces multiples."""
    return " ".join(label.lower().split())


def parse_live_index(html: str) -> tuple[str, dict[str, _date]]:
    """Extrait (nom d'épreuve, {libellé de heat normalisé: date}) de live5/index.jsp.

    C'est la SEULE page de la plateforme qui porte une date **par heat**, servie
    à l'identique par `live.breizhchrono.com` et `www.klikego.com` (#972). Chaque
    heat est une carte `<a href="?...&heat-id=…">` : libellé dans `div.h6`, date
    au format FR dans `div.small`. Les heats d'une même épreuve tombent parfois
    des jours différents (Dinard 2025 : trail le 12/09, triathlons les 13 et
    14/09 ; Frenchman 2025 sur quatre jours), d'où une date par heat plutôt
    qu'une date d'événement.

    Le `<title>` porte le vrai nom accentué (« Triathlon SwimRun Dinard Côte
    d'Emeraude »), là où le slug l'aplatit en « Cote Demeraude ».
    """
    soup = BeautifulSoup(html, "lxml")

    event_name = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())
        m = re.match(r"(?i)^live\s*-\s*(.+?)\s*avec\s+breizhchrono$", title)
        event_name = m.group(1) if m else title

    dates: dict[str, _date] = {}
    for link in soup.find_all("a", href=True):
        if "heat-id=" not in link["href"]:
            continue
        label_el = link.select_one("div.h6")
        meta_el = link.select_one("div.small")
        if not label_el or not meta_el:
            continue
        heat_date = parse_page_date(meta_el.get_text(" ", strip=True))
        if heat_date:
            dates[norm_heat_label(label_el.get_text(strip=True))] = heat_date

    return event_name, dates


def decode_data_block(html: str) -> list[list[str]]:
    """Décode le `<script id="data">` d'une page course-result.jsp.

    Retourne une liste de lignes, chaque ligne = liste de ses champs (str).
    `[]` si le bloc est présent et vide, seule fin de pagination mesurée. Un
    bloc absent ou illisible lève `ScraperError` : c'est une page de panne
    servie en 200, qui tronquerait le heat en silence (#1918). Une ligne qui n'a
    pas `_FIELD_COUNT` champs lève aussi : lue par index, elle importerait des
    colonnes décalées (#2024). Seule exception (#2231) : une ligne à un champ de
    trop dont l'index 5 finit par « . » est recollée, si le même bloc contient au
    moins une ligne à `_FIELD_COUNT` champs.
    """
    el = BeautifulSoup(html, "lxml").find(id="data")
    if not el:
        raise ScraperError("Page de résultats sans bloc de données")
    raw_b64 = "".join(el.get_text().split())
    try:
        raw = base64.b64decode(raw_b64, validate=True)
        text = bytes(b ^ _XOR_KEY for b in raw).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ScraperError("Bloc de données de la page de résultats illisible") from exc
    rows = [line.split("|") for line in text.split("\n") if line.strip()]
    # #2231 : un nom coupé est isolé, un changement de format touche toutes les lignes.
    has_intact_row = any(len(row) == _FIELD_COUNT for row in rows)
    for row in rows:
        # Un « | » saisi dans un nom d'équipe coupe le nom en deux, et la suite
        # porte alors le « . » final des noms d'équipe.
        if has_intact_row and len(row) == _FIELD_COUNT + 1 and row[5].endswith(" ."):
            row[4:6] = [f"{row[4]}|{row[5]}"]
        if len(row) != _FIELD_COUNT:
            raise ScraperError(
                f"Format de résultats non reconnu : {len(row)} champs au lieu de {_FIELD_COUNT}, "
                "le fournisseur a changé son format"
            )
    return rows


def _slugify(text: str) -> str:
    """« Triathlon M individuel » → « triathlon-m-individuel » (forme des heats)."""
    plain = strip_accents(text)
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def parse_event_name(html: str, heat: str = "") -> str:
    """Nom de l'épreuve lu dans le `<title>` de la page de résultats.

    C'est la seule source fiable : le slug de l'URL perd les accents, les
    esperluettes et la casse (« Run  Bike De Fay De Bretagne »), et une URL
    `coureur.jsp` n'en porte aucun. Deux gabarits, un par front :

      Klikego : « {épreuve} - {code postal} - {ville} - Résultats | Klikego »
      BC      : « Résultats {libellé du heat} - {épreuve} - {code postal} - {ville} »

    Renvoie `""` si le titre ne situe pas d'épreuve (page générique de
    `coureur.jsp`) : mieux vaut pas de nom qu'un faux nom, l'appelant repliera.
    """
    soup = BeautifulSoup(html, "lxml")
    if not soup.title:
        return ""
    title = re.sub(r"\s+", " ", soup.title.get_text()).strip()

    loc = _TITLE_LOCATION_RE.search(title)
    if not loc:
        # Sans « - {code postal} - », le titre ne parle pas d'une épreuve précise.
        return ""
    name = title[: loc.start()].strip()
    name = re.sub(r"^R[ée]sultats\s+", "", name)

    # BC préfixe le nom par le libellé du heat, dont le slug est le heat lui-même.
    if heat:
        parts = name.split(" - ")
        for i in range(1, len(parts)):
            if _slugify(" - ".join(parts[:i])) == _slugify(heat):
                return " - ".join(parts[i:]).strip()
    return name


_STATUS_BY_TOKEN = {
    "DNF": STATUS_DNF,
    "AB": STATUS_DNF,
    "ABANDON": STATUS_DNF,
    "DNS": STATUS_DNS,
    "NP": STATUS_DNS,
    "DSQ": STATUS_DSQ,
    "DQ": STATUS_DSQ,
    "DISQ": STATUS_DSQ,
}


def _split_name(full: str) -> tuple[str, str]:
    """`"DE FICTIF Axel"` -> ("DE FICTIF", "Axel"). Nom = tokens MAJUSCULES de tête."""
    parts = full.split()
    i = 0
    while i < len(parts) and parts[i].isupper():
        i += 1
    return " ".join(parts[:i]), " ".join(parts[i:])


def _athlete_identity(name: str, bib: str, *, event_id: str, heat: str) -> tuple[str, str]:
    """(nom, prénom) — anonymise les identités masquées par la source (#710).

    Klikego/Breizh Chrono masquent parfois un nom en pur bruit (« XXX XXX »,
    « ??? »...) sans le distinguer d'un autre masqué de la même épreuve ni
    d'un autre événement : laissé tel quel, `_split_name` fait atterrir tous
    les masqués sur la même paire (nom, prénom) et
    `athlete_repository.get_by_identity` (égalité stricte) les fusionne sur
    une fiche unique, tous scrapers et événements confondus.

    Identité synthétique « Anonyme <event_id>-<heat>-<dossard> », même
    mécanisme que `oktime._athlete_identity` mais avec un troisième axe :
    `event_id` évite qu'un même dossard de deux épreuves différentes
    fusionne, `heat` évite qu'un dossard réutilisé d'un heat à l'autre du
    même événement (poussins/pupilles — cf. `course_name`, #308) fusionne
    deux masqués distincts, `bib` évite que tous les masqués d'un même
    heat fusionnent entre eux. Sans dossard, rien de stable à accrocher : on
    laisse passer par `_split_name`, pas pire qu'un nom masqué constant
    (même raisonnement que le régime 3 d'oktime).
    """
    if bib and is_masked_name(name):
        return f"Anonyme {event_id}-{heat}-{bib}", ""
    return _split_name(name)


def _parse_rank(value: str) -> int | None:
    m = re.match(r"\d+", value.strip())
    return int(m.group(0)) if m else None


def parse_data_row(fields: list[str], *, event_id: str, heat: str) -> dict:
    """Transforme une ligne du data block (14 champs) en dict de champs ScrapedResult."""
    # `gender_raw` = champ `sexe` du data block (cf. docstring du module) ; on
    # le normalise en `gender` ("M"/"F"), le nom utilisé côté modèle.
    (
        bib, _diploma, rank, category_rank, name, cat, gender_raw, gender_rank,
        club, _inter, official, net, _endurance, _photo,
    ) = fields

    status = _STATUS_BY_TOKEN.get(rank.strip().upper(), "")
    surname, firstname = _athlete_identity(name.strip(), bib.strip(), event_id=event_id, heat=heat)
    gender = gender_raw.strip().upper()
    if gender == "H":  # alias utilisé par certains systèmes
        gender = "M"

    # #757 — `officiel` (temps canon, décalé par la vague de départ) est le
    # référentiel nominal, mais certaines épreuves (constaté : Dinard 2024,
    # Audencia 2024) le publient vide et ne renseignent que `reel` (chrono
    # net) : sans repli, un finisher bel et bien classé (`rank` numérique)
    # ressortait sans `total_time`, et `services/mapping.derive_status`
    # (`STATUS_FINISHER if total_time else STATUS_DNF`) le reclassait en DNF
    # — d'où le `rank_overall` peuplé sur des participations DNF observé en
    # base, et le `rank_gap` massif qui en découle (`services/quality.py`,
    # ranks des finishers restants non contigus).
    # #1211 — mais le classement publié suit `reel` : sur un départ par vagues
    # (Frenchman L 2025), `officiel` compte depuis le premier départ et s'en
    # écarte jusqu'à 40 min. Le réel prime donc, l'officiel n'étant qu'un repli.
    raw_total_time = net.strip() or official.strip()

    return {
        "bib_number": bib.strip(),
        "athlete_name": surname,
        "athlete_firstname": firstname,
        "category": cat.strip(),
        "gender": gender if gender in ("M", "F") else "",
        "club": club.strip(),
        "rank_overall": None if status else _parse_rank(rank),
        "rank_category": None if status else _parse_rank(category_rank),
        "rank_gender": None if status else _parse_rank(gender_rank),
        "total_time": "" if status == STATUS_DNS else normalize_time(raw_total_time),
        "status": status,
        # Les deux temps publiés, pour pouvoir confronter depuis la base.
        "raw_times": {"officiel": official.strip(), "reel": net.strip()},
    }


def _course_result_url(base: str, event_id: str, heat: str, inter: str, page: int) -> str:
    query = urlencode(
        {
            "ref": event_id,
            "heat": heat,
            "query": "",
            "category": "",
            "sex": "",
            "inter": inter,
            "page": page,
        }
    )
    return f"{base}/bc/resultats/course-result.jsp?{query}"


#: Essais d'une page sur 5xx, et l'attente avant chaque rejeu : rejouée sur
#: le champ, une panne passagère renvoyait le même 503.
_PAGE_ATTEMPTS = 3
_PAGE_RETRY_DELAYS = (0.5, 1.0)
#: Point d'injection des tests, pour que la suite unitaire n'attende pas.
_sleep = time.sleep


def get_page(client: httpx.Client, url: str) -> httpx.Response:
    """GET d'une page de la plateforme ; lève `ScraperError` sur un non-200.

    Un non-200 n'est jamais une fin de données : la fin de pagination mesurée
    est un 200 sans ligne (#943, 25/09/2026). Le prendre pour une fin tronquait
    un heat en silence, et le cache TTL figeait l'import partiel 30 jours.
    Seuls les 5xx sont rejoués, un 4xx dit quelque chose de la requête.
    """
    status = 0
    for attempt in range(1, _PAGE_ATTEMPTS + 1):
        resp = client.get(url)
        if resp.status_code == 200:
            return resp
        status = resp.status_code
        logger.warning("Page %s : HTTP %s à l'essai %s/%s", url, status, attempt, _PAGE_ATTEMPTS)
        if status < 500:
            break
        if attempt < _PAGE_ATTEMPTS:
            _sleep(_PAGE_RETRY_DELAYS[attempt - 1])
    raise ScraperError(f"Page de résultats inaccessible (HTTP {status}) : {url}")


def fetch_heat_rows(
    base: str, event_id: str, heat: str, client: httpx.Client, inter: str = ""
) -> list[list[str]]:
    """Pagine course-result.jsp et retourne toutes les lignes brutes (dédoublonnées)."""
    out: dict[str, list[str]] = {}
    page = 0
    prev_first: str | None = None
    while True:
        url = _course_result_url(base, event_id, heat, inter, page)
        html = get_page(client, url).text
        try:
            rows = decode_data_block(html)
        except ScraperError as exc:
            raise ScraperError(f"{exc.message} : {url}") from exc
        if not rows:
            break
        first_bib = rows[0][0] if rows[0] else ""
        if first_bib and first_bib == prev_first:
            break  # la plateforme répète la dernière page
        prev_first = first_bib
        for r in rows:
            bib = r[0] if r else ""
            if bib and bib not in out:
                out[bib] = r
        if len(rows) < _PAGE_SIZE:
            break
        page += 1
    return list(out.values())


def discover_inter_options(heat_page_html: str) -> list[tuple[str, str]]:
    """Retourne les checkpoints (value, label) du <select name="inter">, sauf 'Arrivée'."""
    inter_select = BeautifulSoup(heat_page_html, "lxml").find("select", {"name": "inter"})
    if not inter_select:
        return []
    out = []
    for opt in inter_select.find_all("option"):
        value = (opt.get("value") or "").strip()
        if value:
            out.append((value, opt.get_text(strip=True)))
    return out


# Mapping label de checkpoint -> slot positionnel ScrapedResult.
# Ordre : motifs spécifiques (numérotés) avant génériques.
_INTER_SLOT_RULES = [
    ("course à pied 1", "swim"),
    ("course a pied 1", "swim"),
    ("cap 1", "swim"),
    ("course à pied 2", "run"),
    ("course a pied 2", "run"),
    ("cap 2", "run"),
    ("natation", "swim"),
    ("nat", "swim"),
    ("t1", "t1"),
    ("vélo", "bike"),
    ("velo", "bike"),
    ("bike", "bike"),
    ("t2", "t2"),
    ("course", "run"),
    ("cap", "run"),
    ("run", "run"),
]


def inter_label_to_slot(label: str) -> str | None:
    """Mappe un label de checkpoint (`"Natation + T1"`, `"Vélo"`…) vers un slot."""
    low = label.lower()
    for key, slot in _INTER_SLOT_RULES:
        if key in low:
            return slot
    return None


def _rows_to_splits(rows: list[list[str]], slot: str) -> list[tuple[str, str, str]]:
    out = []
    for row in rows:
        bib, inter_time = row[0].strip(), normalize_time(row[9].strip())
        if bib and inter_time:
            out.append((bib, slot, inter_time))
    return out


def fetch_inter_splits(
    base: str,
    event_id: str,
    heat: str,
    inter_options: list[tuple[str, str]],
    client: httpx.Client | None = None,
    *,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> dict[str, dict[str, str]]:
    """Collecte les temps de checkpoints pour tous les participants.

    Pour chaque option `inter` mappable sur un slot, pagine le data block et lit
    le champ `inter` (idx 9). Retourne `{bib: {slot: "HH:MM:SS"}}`.
    Les checkpoints dont le label ne mappe sur aucun slot sont ignorés.

    Chaque checkpoint mappé répète la pagination complète du heat
    (`fetch_heat_rows`) — un simple `for` séquentiel multiplie donc le nombre
    de requêtes par le nombre de checkpoints (#760). Quand `client_factory`
    est fourni, les checkpoints sont fetchés **en parallèle**, chacun sur son
    propre client (même patron que `klikego._fetch_and_apply_detail`, #583 :
    un client par tâche, pas de verrou nécessaire au-delà). Sans
    `client_factory` (défaut), comportement séquentiel inchangé sur `client`.
    """
    mapped = [
        (value, slot)
        for value, label in inter_options
        if (slot := inter_label_to_slot(label)) is not None
    ]
    # Un slot par tâche (indexé, pas juste accumulé) : une collision entre deux
    # checkpoints déclarés sur le même slot doit trancher sur l'**ordre
    # déclaré** — dernier gagne, comportement historique du `for` séquentiel —
    # et non sur l'ordre d'achèvement réseau, que `as_completed` rendrait
    # nondéterministe en parallèle.
    results: list[list[tuple[str, str, str]] | None] = [None] * len(mapped)

    if client_factory is not None and len(mapped) > 1:
        with ThreadPoolExecutor(max_workers=min(len(mapped), _INTER_MAX_WORKERS)) as pool:
            def _task(value: str, slot: str) -> list[tuple[str, str, str]]:
                with client_factory() as c:
                    return _rows_to_splits(fetch_heat_rows(base, event_id, heat, c, inter=value), slot)

            futures = {pool.submit(_task, value, slot): i for i, (value, slot) in enumerate(mapped)}
            for future in as_completed(futures):
                results[futures[future]] = future.result()
    elif client is not None:
        for i, (value, slot) in enumerate(mapped):
            results[i] = _rows_to_splits(fetch_heat_rows(base, event_id, heat, client, inter=value), slot)
    else:
        with client_factory() as c:
            for i, (value, slot) in enumerate(mapped):
                results[i] = _rows_to_splits(fetch_heat_rows(base, event_id, heat, c, inter=value), slot)

    out: dict[str, dict[str, str]] = {}
    for rows in results:
        for bib, slot, inter_time in rows or []:
            out.setdefault(bib, {})[slot] = inter_time
    return out


def build_heat_results(
    *,
    base: str,
    provider: str,
    event_id: str,
    heat: str,
    heat_page_html: str,
    event_name: str,
    slug: str,
    event_type: str,
    source_url: str,
    event_date: _date | None,
    client: httpx.Client,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> list[ScrapedResult]:
    """Assemble la liste complète d'un heat (finishers + DNF/DNS/DSQ) avec splits inter.

    `client_factory` (optionnel) accélère la collecte des splits inter en
    parallélisant ses checkpoints (#760) — voir `fetch_inter_splits`.
    """
    rows = fetch_heat_rows(base, event_id, heat, client)
    inter_options = discover_inter_options(heat_page_html)
    splits = (
        fetch_inter_splits(base, event_id, heat, inter_options, client, client_factory=client_factory)
        if inter_options else {}
    )

    # Le nom porté par la page prime sur celui dérivé du slug d'URL (accents,
    # casse, esperluette) ; le slug reste le repli quand la page n'en donne pas.
    event_name = parse_event_name(heat_page_html, heat) or event_name

    # Le drapeau relais est une propriété du heat, propagée à tous ses résultats
    # (cf. `heat_is_relay`). Ici seul le slug est connu ; Breizh Chrono surécrit
    # ensuite la valeur en y ajoutant le libellé (`_detect_relay`), le patron
    # reste correct : la deuxième écriture prime.
    relay_heat = heat_is_relay(heat)

    results: list[ScrapedResult] = []
    for raw in rows:
        d = parse_data_row(raw, event_id=event_id, heat=heat)
        r = ScrapedResult(source_url=source_url, provider=provider)
        r.event_name = event_name
        r.event_type = event_type
        r.event_date = event_date
        r.is_relay = relay_heat
        r.bib_number = d["bib_number"]
        r.athlete_name = d["athlete_name"]
        r.athlete_firstname = d["athlete_firstname"]
        r.category = d["category"]
        r.gender = d["gender"]
        r.club = d["club"]
        r.rank_overall = d["rank_overall"]
        r.rank_category = d["rank_category"]
        r.rank_gender = d["rank_gender"]
        r.total_time = d["total_time"]
        r.status = d["status"]
        r.raw_data["heat_slug"] = heat
        r.raw_data.update(d["raw_times"])
        # #675 — un checkpoint inter peut publier un temps non nul pour un
        # dossard DNS/DNF/DSQ (même incohérence de source que la page détail,
        # cf. `klikego._parse_detail`) : on ignore ces splits plutôt que de
        # ressusciter un participant déjà marqué non-partant/abandon/disqualifié.
        if not d["status"]:
            for slot, t in splits.get(d["bib_number"], {}).items():
                setattr(r, f"{slot}_time", t)
        results.append(r)
    return results

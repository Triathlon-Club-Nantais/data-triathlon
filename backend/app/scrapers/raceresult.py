"""
Moteur RaceResult générique — issue #50.

Couvre trois façades d'un même produit, toutes alimentées par la même API JSON
publique (aucun Playwright, la page RRPublish est un SPA qui n'apporte rien de
plus) :

  - `my*.raceresult.com`      — RaceResult direct, l'eventId est dans le path ;
  - `espace-competition.com`  — front RaceResult, `new RRPublish(el, <id>, …)` ;
  - `chronoconsult.fr`        — même front, mais l'id est servi **entre
    guillemets** (`new RRPublish(el, "392745", …)`).

Chaînage d'appels — cf. `docs/superpowers/specs/2026-07-19-raceresult-api-sondage.md`,
qui fait foi (9 épreuves, 3 façades) :

  1. GET https://my.raceresult.com/{eventId}/results/config?page=results
     → `key`, `contests`, et surtout `TabConfig.Lists` : un tableau plat d'une
       entrée par couple (liste, contest), le contest étant **explicite**.
  2. GET https://my.raceresult.com/{eventId}/results/list
         ?key=…&listname=…&contest=N&page=results
  3. La date d'épreuve n'est dans aucun des deux : elle vit dans le JSON-LD
     schema.org de la page /{eventId}/results.

Deux pièges qui ont coûté une revue de branche entière, et qu'il ne faut pas
réintroduire :

  - La route `/{eventId}/RRPublish/data/…` est un **alias hérité**. Elle répond
    404 sur toute épreuve de la saison en cours. Le 301 qu'elle émettait vers
    `/results/` était l'indice.
  - `my.raceresult.com` (l'apex, **sans chiffre**) sert toutes les épreuves, y
    compris celles que l'interface héberge sur `my2`/`my3`/`my4`. Aucune
    résolution de serveur n'est nécessaire.
"""
import json
import logging
import re
from collections.abc import Callable
from datetime import date as date_t
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from app.core import http
from app.core.exceptions import ScraperError
from app.core.text import strip_accents

from .base import (
    STATUS_DNF,
    STATUS_DNS,
    STATUS_DSQ,
    STATUS_FINISHER,
    MissingResultsError,
    ScrapedResult,
    UnhandledUrlError,
)
from .classify import classify_event_type
from .utils import (
    DEFAULT_HEADERS,
    anonymous_identity,
    derive_status_from_label,
    gender_from_category,
    heat_is_relay,
    normalize_rank,
    normalize_time,
    qualify_event_name,
    split_athlete_name,
)

logger = logging.getLogger(__name__)

HEADERS = {
    **DEFAULT_HEADERS,
    "Accept": "text/html,application/json,*/*",
}

# Racine unique de l'API. Vérifiée sur les 9 épreuves du panel de sondage, dont
# des épreuves servies par l'interface depuis my2/my3/my4 : l'apex les sert
# toutes en 200, sans redirection. Les façades tierces chargent d'ailleurs
# elles-mêmes `//my.raceresult.com/RRPublish/load.js.php`.
_API_BASE = "https://my.raceresult.com"

# `new RRPublish(document.getElementById("divRRPublish"), 411749, "results")` sur
# espace-competition.com, mais `…, "392745", …` sur chronoconsult.fr : les
# guillemets autour de l'identifiant sont **optionnels**. Sans cette tolérance,
# aucune épreuve chronoconsult n'est résolvable.
_RE_RRPUBLISH = re.compile(r"""RRPublish\s*\([^,]+,\s*["']?(\d+)["']?\s*,""")
# Repli : le logo de l'épreuve est servi par l'API et porte le même id.
_RE_LOGO = re.compile(r"raceresult\.com/(\d+)/api/logo")


def _resolve_event_id(url: str, client: httpx.Client) -> str:
    """Identifiant d'épreuve RaceResult désigné par l'URL.

    Sur un host RaceResult, c'est le premier segment numérique du path — zéro
    requête. Sur une façade, une seule page est téléchargée : l'id se lit dans
    l'appel `new RRPublish(...)`, avec repli sur l'URL du logo. Le `comp_uid` des
    URLs `espace-competition.com` est délibérément ignoré : c'est un identifiant
    interne au front, pas la clé de données.
    """
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    if host == "raceresult.com" or host.endswith(".raceresult.com"):
        for segment in parsed.path.strip("/").split("/"):
            if segment.isdigit():
                return segment
        raise UnhandledUrlError(f"Aucun identifiant d'épreuve dans l'URL RaceResult : {url}")

    resp = client.get(url, headers=HEADERS)
    resp.raise_for_status()
    # La façade renvoie vers la liste des épreuves de son chronométreur (#1579) :
    # le nombre de ce path est l'id du chronométreur, pas celui d'une épreuve.
    final_host = resp.url.host.lower()
    if (
        final_host == "raceresult.com" or final_host.endswith(".raceresult.com")
    ) and resp.url.path.startswith("/timers/"):
        raise UnhandledUrlError(
            f"Le site du chronométreur renvoie vers RaceResult ({resp.url}) : "
            "collez l'URL my.raceresult.com/<id>/ de l'épreuve plutôt que "
            f"{url}"
        )
    for pattern in (_RE_RRPUBLISH, _RE_LOGO):
        found = pattern.search(resp.text)
        if found:
            return found.group(1)
    raise UnhandledUrlError(
        f"Identifiant d'épreuve RaceResult introuvable dans la page : {url}"
    )


def target_contest(url: str) -> str:
    """Contest désigné par le `?contest=` d'une sous-URL RaceResult, `""` sinon (#989).

    C'est le sélecteur que `_sub_source_url` pose lui-même en base : sans sa
    lecture, un rescrape de N sous-URLs refaisait N fois l'épreuve entière.
    `contest=0` (« toutes catégories ») ne cible rien. Lu sur les seuls hosts
    RaceResult : la query d'une façade appartient à son front.
    """
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    if not (host == "raceresult.com" or host.endswith(".raceresult.com")):
        return ""
    contest = (parse_qs(parsed.query).get("contest") or [""])[0].strip()
    return "" if _is_contest_zero(contest) else contest


def _json_ld_event(html: str) -> dict:
    """Premier bloc JSON-LD de type Event de la page, `{}` si aucun.

    Le bloc peut être un objet seul, une liste d'objets, ou un `@graph` — on
    balaie les trois formes plutôt que de parier sur une seule.
    """
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            ld_data = json.loads(tag.string or "")
        except (ValueError, TypeError):
            continue
        candidates = ld_data if isinstance(ld_data, list) else [ld_data]
        if isinstance(ld_data, dict) and isinstance(ld_data.get("@graph"), list):
            candidates = ld_data["@graph"]
        for node in candidates:
            if isinstance(node, dict) and node.get("@type") == "Event":
                return node
    return {}


def _fetch_meta(
    event_id: str, client: httpx.Client
) -> tuple[str, date_t | None, str]:
    """(nom d'épreuve, date, ville) depuis le JSON-LD de la page /results.

    C'est la **seule** source de la date : l'API `config` comme l'API `list` n'en
    portent aucune. Confirmé sur les 9 épreuves du panel. Une page sans JSON-LD
    exploitable renvoie des valeurs vides plutôt que de lever : l'épreuve reste
    importable, le nom retombera sur `config["eventname"]` et la date sur `None`.
    """
    try:
        resp = client.get(f"{_API_BASE}/{event_id}/results", headers=HEADERS)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("RaceResult %s : page /results illisible (%s)", event_id, exc)
        return "", None, ""

    node = _json_ld_event(resp.text)
    if not node:
        return "", None, ""

    day = None
    raw = str(node.get("startDate") or "")
    if raw:
        try:
            day = date_t.fromisoformat(raw[:10])
        except ValueError:
            logger.warning("RaceResult %s : startDate illisible (%r)", event_id, raw)

    address = (node.get("location") or {}).get("address") or {}
    city = str(address.get("addressLocality") or "")
    return str(node.get("name") or ""), day, city


def _fetch_config(event_id: str, client: httpx.Client) -> dict:
    """Config publique de l'épreuve : `key`, `contests`, `TabConfig`, `splits`."""
    resp = client.get(
        f"{_API_BASE}/{event_id}/results/config",
        params={"page": "results"},
        headers=HEADERS,
    )
    resp.raise_for_status()
    return resp.json()


def _lists_or_raise(config: dict) -> list[dict]:
    """Entrées bien formées de `TabConfig.Lists`, ou `ValueError`.

    Une `TabConfig.Lists` absente ou de mauvaise forme trahit l'interrogation
    de la route héritée `/{id}/RRPublish/data/…` (cf. en-tête du module). Garde
    partagée par la sélection publiée et la sélection `hidden` (#60).
    """
    lists = (config.get("TabConfig") or {}).get("Lists")
    if not isinstance(lists, list):
        raise ValueError(
            f"TabConfig.Lists de forme inattendue : {type(lists)!r} "
            "(route héritée interrogée par erreur ?)"
        )
    return [item for item in lists if isinstance(item, dict) and item.get("Name")]


def _ordered_dedup(specs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Retire les couples (listname, contest) répétés, en gardant le premier.

    `TabConfig.Lists` répète des couples identiques sur les données réelles —
    mesuré sur le panel côté `hidden` : 411749 porte 4 fois
    `('Classements|Classement général', '0')` et 410891 3 fois. Chaque
    répétition déclencherait un `_fetch_list` au payload **identique** (jusqu'à
    77 Ko pour rien), coûteux sur un `rescrape-db` de masse. Un couple identique
    désigne la même liste sur le même contest : le dédupliquer est sans effet
    fonctionnel (payload identique, fusion et enrichissement idempotents). Les
    listes publiées n'en portent aucun sur le panel ; la garde y est défensive
    et symétrique.
    """
    seen: set[tuple[str, str]] = set()
    ordered: list[tuple[str, str]] = []
    for spec in specs:
        if spec not in seen:
            seen.add(spec)
            ordered.append(spec)
    return ordered


def _iter_list_specs(config: dict) -> list[tuple[str, str]]:
    """Listes publiées : [(listname, contest), …].

    Les listes vivent sous `config["TabConfig"]["Lists"]` : un **tableau plat**,
    une entrée par couple (liste, contest), chacune portant son `Name` complet
    (`"04 - Classements|Classement général"` — le `|` est un séparateur
    d'affichage posé par RaceResult, pas une hiérarchie à reconstruire) et son
    `Contest` **explicite**. `config["lists"]` vaut `null` sur cette route : le
    contest n'a donc rien à résoudre empiriquement, contrairement à ce que
    faisait la première version de ce module.

    Écarte les listes `Mode == "hidden"`. Sur le panel, `Mode != "hidden"`
    couvre les contests de façon quasi exhaustive (13/13 sur Genève, 4/4 sur
    Rumilly).

    `Mode` sépare ce que l'organisateur a choisi de publier, **pas** le
    classement de l'affichage : sur 406211 les deux sont même inversés — les 13
    listes publiées y sont des listes d'affichage LIVE, et le seul vrai
    classement, celui qui porte les splits, est `hidden`.

    Élargir aux listes `hidden` en repli a donc été prototypé, et mesuré sur
    cette épreuve : le classement `hidden` y est en `Contest="0"` et indexe ses
    contests sous d'autres libellés (`'PTS5 Men'`) que les listes publiées
    (`'Finish'`, `'Run - Start'`). La fusion par clé `(libellé, dossard)` n'y
    trouve **aucune** clé commune — 37 doublons s'ajoutent aux 42 participants,
    soit 79 lignes et autant de `Course` fantômes.

    Ce chiffre établit un **préalable** (réconcilier les libellés de contest),
    pas une impossibilité. La sélection n'a pas eu à bouger ici, le trou de
    temps de 406211 se réglant en amont dans `_role` (cf.
    `_RE_FINISH_RESULT_TEXT`) ; une épreuve qui exigerait vraiment les listes
    `hidden` reste à instruire.

    Ne PAS revenir au critère `Live` : il avait été calibré sur une seule
    épreuve, où il coïncidait. Sur l'event 405100 les 10 listes portent `Live=1`,
    y compris les 3 vrais classements — le filtre y vide l'épreuve entière.
    `Format` ne discrimine pas davantage.

    Les couples (Name, Contest) répétés sont dédupliqués (cf. `_ordered_dedup`).
    """
    return _ordered_dedup([
        (str(item.get("Name")), str(item.get("Contest") or "0"))
        for item in _lists_or_raise(config)
        if item.get("Mode") != "hidden"
    ])


def _iter_hidden_list_specs(config: dict) -> list[tuple[str, str]]:
    """Listes `hidden` : [(listname, contest), …], matière de l'enrichissement (#60).

    Symétrique de `_iter_list_specs`. Ces listes n'introduisent ni participant
    ni contest (cf. design #60) : elles ne font qu'enrichir, par dossard, un
    participant déjà établi par une liste publiée. On les prend **toutes**,
    indépendamment du `Name` (banni comme qualifiant, §3) et du `Contest` — le
    tri du grain (splits) et de l'ivraie (inscrits, colonnes vides, classement
    redondant) se fait à l'exécution, par la valeur des cellules. Une liste sans
    apport reste inerte.

    Les couples (Name, Contest) répétés sont dédupliqués (cf. `_ordered_dedup`) :
    RaceResult les répète (411749 : 4× le classement général) et chacun
    déclencherait un fetch redondant du même payload.
    """
    return _ordered_dedup([
        (str(item.get("Name")), str(item.get("Contest") or "0"))
        for item in _lists_or_raise(config)
        if item.get("Mode") == "hidden"
    ])


# Enrobages d'affichage posés par RaceResult autour de l'expression réelle.
# `OrStatus` est le nom anglais de `OuStatut` (#1094).
_RE_WRAPPER = re.compile(
    r"^(ucase|lcase|trim|format|OuStatut|OrStatus|Statut|iif|if|switch)\s*\(", re.IGNORECASE
)
# `choose(index;v1;v2;…)` : le premier terme sélectionne, il n'est pas la valeur
# (`choose([STATUS]+1;[RANK1p];"a.k.";"DNF")`, #968).
_RE_CHOOSE = re.compile(r"^choose\s*\(", re.IGNORECASE)
# Terme purement littéral (`"#"` dans `"#"&[BIB]`) : décoration, pas la valeur.
_RE_LITERAL = re.compile(r'^"[^"]*"$')
# Expression réduite à un token simple : `Natation`, `[Vélo]`, `Transition1`.
# Un point, une parenthèse ou un espace signalent une expression qualifiée
# (`Natation.OVERALL.p`) ou calculée, jamais un segment de course.
_RE_SIMPLE_TOKEN = re.compile(r"^[a-z0-9_]+$")
# Une durée : `19:46`, `1:05:07`, `20:27:34.12`. Sert à qualifier les **valeurs**
# d'une colonne candidate au rôle de segment. `normalize_time` est permissif et
# laisse passer `107` (un nombre de tours) ou `447.795` (des kilomètres) : sans
# ce filtre, une colonne « Tours » ou « Distance » atterrissait dans `splits`.
_RE_DURATION = re.compile(r"^\d{1,3}:\d{2}(:\d{2})?([.,]\d+)?$")
# Forme canonique rendue par `normalize_time` quand elle **reconnaît** une durée
# (`HH:MM:SS`, heures sur 2 chiffres ou plus) ; elle rend son entrée inchangée
# sinon. Tester la sortie contre ce motif est donc « `normalize_time` a reconnu
# la valeur » — garde plus large que `_RE_DURATION`, qui rejette `1h23'45` alors
# que `normalize_time` le lit. C'est la garde du rôle `temps` (issue #62), dont
# une cellule peut porter un statut (`OuStatut([Temps])`) et non une durée.
_RE_NORMALIZED_DURATION = re.compile(r"^\d{2,}:\d{2}:\d{2}$")
# `TIMEn` est un résultat quelconque (`TIME2` « Natation », `TIME19` « Tours ») :
# il n'est le temps d'arrivée que si son libellé le dit (`TIME1` « Temps », 363395).
_RE_TIME_N = re.compile(r"^time\d+$")
_FINISH_TIME_LABELS = frozenset({"temps", "temps total", "temps final", "time"})
# Catégorie d'équipe des listes relais, portée par un champ générique `ATFn` que
# seule son étiquette nomme (386706, sondé le 2026-09-28, #1117).
_TEAM_CATEGORY_LABELS = frozenset({"cat equipe", "cat équipe", "catégorie équipe"})
# Décorations de cellule : `[img:https://…]` en préfixe, `#` de `"#" & [BIB]`.
_RE_IMG = re.compile(r"\[img:[^\]]*\]")
# Un terme qui compare n'est pas la valeur affichée mais la condition qui la
# choisit : `[STATUS]<>2`, `[SEX]="f"`, `[Relais]=1`.
_RE_COMPARISON = re.compile(r"(<>|>=|<=|=|<|>)")


def _split_top_level(s: str, sep: str) -> list[str]:
    """Découpe `s` sur `sep`, en ignorant les séparateurs entre parenthèses.

    `if([Relais]=1;switch(a;b);[AfficherNom])` doit se couper en trois termes,
    pas en cinq : le `;` interne au `switch(...)` appartient à ce dernier. Une
    découpe naïve tronquait l'expression et faisait perdre la colonne.
    """
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for char in s:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == sep and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


# Borne de sécurité pour la boucle de point fixe de `_peel` : sur les formules
# réellement observées (jusqu'à 3 imbrications), le point fixe est atteint en
# 2-3 tours. Cette borne n'est là que pour garantir la terminaison si une
# formule inédite oscillait — elle ne doit jamais être atteinte en pratique.
_PEEL_MAX_ITERATIONS = 10


def _peel(expr: str) -> str:
    """Expression RaceResult ramenée à sa forme comparable.

    Trois formes se superposent en production, et doivent être défaites dans cet
    ordre à **chaque tour** :

    1. **La concaténation** `X & iif(…)` colle un rang au libellé
       (`"M (1.)"`, `"M0M (1.)"`). Seul le premier terme porte la valeur. Elle
       se traite en premier : `ucase([SEX]) & iif(…)` commence par un enrobage
       *et* se termine par `)`, si bien qu'un dépelage préalable avalerait toute
       l'expression et la corromprait.
    2. **Les enrobages d'affichage** (`ucase(…)`, `OuStatut(…)`, `if(…)`,
       `switch(…)`, `trim(…)`).
    3. **Les conditionnelles** `if(cond;valeur)` : l'enveloppe
       `if([STATUS]<>2;[X])` est omniprésente sur les épreuves récentes. Le
       terme utile n'est pas le plus long — c'est celui qui **ne compare pas**.
       Retenir le plus long tout court sélectionnait `[STATUS]<>2` et faisait
       perdre tous les segments de Genève et Besançon.

    Cet ordre reste le bon *au sein d'un tour*, mais une seule passe ne suffit
    pas : une concaténation peut être **imbriquée dans** un `if(…)`
    (`if([STATUS]<>2;[Vélo] & " (" & [Vélo.OVERALL.P] & ")")`), auquel cas
    l'étape 1 ne la voit pas (profondeur > 0 au premier tour) et ne serait
    jamais rejouée après l'étape 3 qui vient de l'exposer. `_peel` boucle donc
    sur les trois étapes jusqu'à un **point fixe** (la chaîne cesse de changer),
    borné par `_PEEL_MAX_ITERATIONS` pour garantir la terminaison même sur une
    formule inédite qui ne convergerait pas.

    `ucase([CLUB])` et `[Club]` convergent ainsi vers `club`, ce qui permet une
    table de motifs courte au lieu d'une énumération de variantes.
    """
    s = (expr or "").strip()

    for _ in range(_PEEL_MAX_ITERATIONS):
        before = s

        # 1. Concaténation : la valeur est portée par le premier terme non
        # littéral. `"#"&[BIB]` commence par une décoration ; retenir `"#"`
        # produisait une expression vide qui finissait classée en segment sous
        # son étiquette « N° ».
        terms = [t.strip() for t in _split_top_level(s, "&")]
        if len(terms) > 1:
            useful = [t for t in terms if t and not _RE_LITERAL.match(t)]
            s = (useful or terms)[0].strip()

        # 2. Enrobages d'affichage, en pelures successives.
        while True:
            found = _RE_WRAPPER.match(s)
            if not found or not s.endswith(")"):
                break
            s = s[found.end():-1].strip()

        found = _RE_CHOOSE.match(s)
        if found and s.endswith(")"):
            choices = [t.strip() for t in _split_top_level(s[found.end():-1], ";")[1:]]
            useful = [t for t in choices if t and not _RE_LITERAL.match(t)]
            if useful:
                s = useful[0]

        # 3. Conditionnelle : on écarte les termes qui comparent.
        terms = [t.strip() for t in _split_top_level(s, ";") if t.strip()]
        if len(terms) > 1:
            values = [t for t in terms if not _RE_COMPARISON.search(t)] or terms
            s = max(values, key=len).strip()

        if s == before:
            break
    else:
        # Point fixe non atteint en `_PEEL_MAX_ITERATIONS` tours : jamais vu en
        # production (cf. note de robustesse ci-dessus), mais si une formule
        # inédite oscillait un jour, la chaîne partiellement pelée retournée
        # ici serait sinon corrompue sans aucune trace pour le diagnostiquer.
        logger.debug(
            "RaceResult : _peel n'a pas convergé en %d tours, arrêt sur %r",
            _PEEL_MAX_ITERATIONS, s,
        )

    s = s.replace("#", "").replace("[", "").replace("]", "")
    return strip_accents(s).lower().strip()


# Enrobage i18n complet, **sans accolade interne** : `{DE:Startnr|EN:Bib}`.
# Le `[^{}]*` (plutôt qu'un `.*` gourmand) est ce qui empêche `"{A:1} et {B:2}"`
# d'être vu comme un seul enrobage et amputé en `"1} et {B:2"`.
_RE_LABEL_I18N = re.compile(r"^\{([^{}]*)\}$")
# Une variante, et le format d'une **clé de langue** : exactement deux lettres.
# Cette ancre est la garde utile, car `_label_i18n` sert aussi aux cellules
# (cf. `_clean_cell`), donc à du texte libre saisi par les organisateurs, où un
# deux-points est banal. Sans elle, `"{Team: Bleu}"` devenait `" Bleu"` et
# `"{ATTENTION: dossard 12}"` devenait `" dossard 12"` : la partie gauche,
# pourtant porteuse de sens, était prise pour un code de langue et jetée.
#
# **Deux lettres, ni plus ni moins** — et non « 2 à 3 », ni une énumération
# fermée `FR|EN|DE|…`. Les trois options ont été pesées sur la mesure : les 266
# clés relevées sur le panel sont toutes de longueur 2 (`EN` 103, `FR` 103,
# `DE` 60), ce qui est aussi la forme d'ISO 639-1.
#
#   - « 2 à 3 » laissait passer `"{Nom:Dupont}"` → `"Dupont"` et
#     `"{Cat:S4M}"` → `"S4M"` : des cellules légitimes amputées en silence.
#     Les deux contre-exemples sont de longueur 3, donc fermés ici.
#   - Une énumération fermée fermerait le même axe, mais coûterait cher en
#     portée **à cause de la règle « toutes les parties bien formées »** : une
#     seule langue non listée (`{DE:…|EN:…|CS:…}`) désarmerait l'enrobage
#     entier et rendrait la valeur brute. Or RaceResult est un produit allemand
#     à diffusion européenne, et le panel contient déjà des épreuves
#     internationales (Tour of Hellas, World Triathlon Para Cup) où une langue
#     hors liste est plausible.
#
# La longueur fixe ferme les deux contre-exemples connus sans fermer aucune
# langue : elle domine les deux autres options sur les faits relevés. Le risque
# résiduel — une clé de langue à 3 lettres (ISO 639-2, `"{GER:…}"`) qui ne
# serait pas dépelée — est une erreur **bruyante et réversible** (valeur brute
# visible en UI), pas une amputation muette.
_RE_I18N_VARIANT = re.compile(r"^([A-Za-z]{2}):(.*)$", re.DOTALL)


def _label_i18n(label: str) -> str:
    """Étiquette débarrassée de son enrobage i18n `{DE:…|EN:…|FR:…}`.

    Les épreuves internationales encodent leurs libellés dans les trois langues
    (`{DE:Startnr|EN:Bib|FR:Dos.}`) : sans normalisation, ce brut atterrit tel
    quel comme clé JSON de `segments` / `raw_data`. Priorité à `FR:`, repli sur
    `EN:`, puis sur la première variante non vide ; une étiquette sans cet
    enrobage traverse inchangée.

    Sert aussi bien aux **libellés de colonne** qu'aux **cellules** (cf.
    `_clean_cell`) : RaceResult emploie le même encodage des deux côtés. C'est
    ce second usage qui impose la sévérité de la reconnaissance — un libellé de
    colonne est écrit par l'outil, une cellule est saisie par un organisateur.
    Trois refus explicites, chacun contre une corruption constatée :

    1. **Toutes** les parties doivent être des variantes bien formées. Une seule
       qui ne l'est pas désarme la reconnaissance et rend la valeur intacte : la
       forme `{…|…}` où une partie est du texte libre n'est pas un enrobage
       i18n, et en extraire une variante reviendrait à jeter le reste.
    2. La clé doit avoir la forme d'un code de langue — **exactement deux
       lettres**, comme les 266 clés relevées sur le panel et comme ISO 639-1 —
       sans quoi `"{Team: Bleu}"` perd son `Team` et `"{Cat:S4M}"` son `Cat`.
    3. Si **toutes** les variantes sont vides (`"{FR:}"`), la valeur est rendue
       intacte plutôt que réduite à `""` : vider une cellule en silence est le
       plus coûteux des résultats, puisque rien en aval ne peut le rattraper.
    """
    found = _RE_LABEL_I18N.match(label)
    if not found:
        return label

    variants: dict[str, str] = {}
    for part in found.group(1).split("|"):
        variant = _RE_I18N_VARIANT.match(part)
        if not variant:
            return label
        variants[variant.group(1).upper()] = variant.group(2)

    for lang in ("FR", "EN"):
        if variants.get(lang):
            return variants[lang]
    return next((v for v in variants.values() if v), label)


def _clean_cell(raw) -> str:
    """Cellule débarrassée de ses décorations d'affichage.

    L'enrobage i18n `{EN:…|FR:…}` ne décore pas que les libellés de colonne : il
    voyage aussi dans les **valeurs**. Mesuré sur l'event 401699, dont les 33
    cellules de catégorie relais entraient en base telles quelles
    (`category = '{EN:Men|FR:Masculin}'`) — illisible en UI et non regroupable.
    `_label_i18n` est donc appliqué ici, sur le chemin de toutes les cellules,
    plutôt que dupliqué rôle par rôle.

    C'est un chemin exigeant : une cellule est du **texte libre** saisi par un
    organisateur, là où un libellé de colonne est écrit par l'outil. La
    reconnaissance de l'enrobage est donc volontairement sévère — enrobage
    complet, sans accolade interne, dont *toutes* les parties sont des variantes
    à clé de langue et dont au moins une est non vide (cf. `_label_i18n`, qui
    détaille les trois refus et la corruption que chacun évite).

    Mesuré sur les 176 691 cellules des 17 épreuves capturées : 33 cellules
    transformées (toutes sur 401699, toutes de la forme i18n attendue), et une
    seule autre cellule contenant `{`, `}` ou `|` — `'ROBERT Julie}'`, une
    accolade parasite dans un nom — laissée intacte. Le resserrement de la
    reconnaissance ne déplace aucune de ces 33 cellules ni aucun libellé du
    panel : il ne protège que des formes non observées, ce qui est précisément
    son objet.
    """
    if raw is None:
        return ""
    return _label_i18n(_RE_IMG.sub("", str(raw)).strip().lstrip("#").strip())


# `"1.S4M"` — le rang colle le libellé, forme `#[Classement.p][AGEGROUP…]`.
_RE_RANK_PREFIX = re.compile(r"^(\d+)\.\s*(.*)$")
# `"M0M (1.)"` — le rang suit entre parenthèses, forme `X & iif(…)`. Le point
# final est facultatif ici : `sexe`/`categorie` sont des vocabulaires fermés
# (`"M"`, `"S4M"`) où un suffixe `(44)` sans point ne peut pas survenir.
_RE_RANK_SUFFIX = re.compile(r"^(.*?)\s*\(\s*(\d+)\.?\s*\)$")
# Même forme, mais point final EXIGÉ : `nom`/`club`/`temps` sont du texte
# libre saisi par les organisateurs, où une parenthèse finale sans point est
# un contenu légitime (code départemental `"TRIATHLON CLUB NANTAIS (44)"`,
# numéro d'équipe de relais `"TCN (1)"`) et non un rang collé. Seul le point,
# marqueur de rang effectif de RaceResult (présent dans toutes les captures
# réelles : `(1.)`, `(10.)`, `(5.)`), distingue les deux sans ambiguïté.
_RE_STRICT_RANK_SUFFIX = re.compile(r"^(.*?)\s*\(\s*(\d+)\.\s*\)$")

# Variante des catégories : un non-finisher y publie un rang vide ou négatif
# (`"SEM ()"`, `"M4M (-1)"`, #991), décollé comme les autres.
_RE_CATEGORY_RANK_SUFFIX = re.compile(r"^(.*?)\s*\(\s*(-?\d*)\.?\s*\)$")


def _split_rank_category(cell: str) -> tuple[int | None, str]:
    """Sépare une cellule « libellé + rang » en (rang, libellé).

    Deux formes coexistent selon la façon dont l'épreuve compose sa colonne :
    `#[ClassementCatégorie.p][AGEGROUP.NAMESHORT]` produit `"1.S4M"`, tandis que
    `[AGEGROUP1.NAMESHORT] & iif(…;" (" & [RANK3p] & ")")` produit `"M0M (1.)"`.
    Une cellule sans rang est un libellé nu (cas des non-finishers).
    """
    cell = _clean_cell(cell)
    # Un entier nu est un rang, jamais un libellé : `ClassementCategorieRelais`
    # des listes relais vaut `1`, sans point (#1117).
    if cell.isdigit():
        return int(cell) or None, ""
    found = _RE_RANK_PREFIX.match(cell)
    if found:
        return int(found.group(1)), found.group(2).strip()
    found = _RE_CATEGORY_RANK_SUFFIX.match(cell)
    if found:
        rank = int(found.group(2)) if found.group(2).isdigit() else None
        return rank or None, found.group(1).strip()
    return None, cell


def _strip_rank(value: str, pattern: re.Pattern[str]) -> str:
    """Retire le rang parenthésé reconnu par `pattern`, ou rend `value` intacte."""
    found = pattern.match(value)
    return found.group(1).strip() if found else value


def _strip_rank_suffix(value: str) -> str:
    """Décolle un rang suffixé (`"2:08:00 (1.)"` → `"2:08:00"`) d'une cellule.

    Toute colonne issue d'une concaténation `[X] & " (" & [X.OVERALL.P] & ")"`
    porte son rang collé de cette façon — un segment de course, mais aussi
    bien `nom`, `club` ou `temps` : le point fixe de `_peel` (C2) fait
    désormais converger vers ces rôles des expressions composées qui
    restaient opaques avant, sans garantie que leur valeur soit épargnée par
    le même motif de concaténation que les segments. Pour un segment,
    `_RE_DURATION` rejette la cellule polluée et le split est perdu ; pour
    `total_time`, `normalize_time` est permissif et laisserait passer
    `"3:18:21 (5.)"` tel quel — d'où ce décollage systématique plutôt qu'un
    relâchement de `normalize_time` ou de `_RE_DURATION`, tous deux proscrits.

    Utilise `_RE_STRICT_RANK_SUFFIX` (point final exigé), pas
    `_RE_RANK_SUFFIX` : `nom` et `club` sont du texte libre où une parenthèse
    finale sans point est un contenu légitime (code départemental, numéro
    d'équipe de relais), à la différence de `sexe`/`categorie` (vocabulaire
    fermé, traités par `_split_rank_category`) où l'ambiguïté n'existe pas.
    Les cellules de segment relèvent, elles, de `_strip_rank_suffix_segment`.
    """
    return _strip_rank(value, _RE_STRICT_RANK_SUFFIX)


def _strip_rank_suffix_segment(value: str) -> str:
    """Variante permissive (point facultatif) pour les cellules de SEGMENT.

    RaceResult suffixe le rang intermédiaire aux seuls finishers et **sans
    point** (`iif([STATUS]=0 …;" (" & [InterSemi.OVERALL] & ")")`). La variante
    stricte laisse alors passer `"2:05:29 (2)"`, que `_RE_DURATION` rejette
    ensuite : le split du finisher est perdu, tandis qu'un non-finisher (durée
    nue) fuit — incohérence documentée en verrou C (issue #84, §4.2 du sondage).

    Le permissif est sûr *ici seulement* parce que le pipeline segment garde la
    valeur décollée par `_RE_DURATION`. L'ambiguïté qui interdit le permissif sur
    `nom`/`club`/`temps` (§12.2 : `"TCN (1)"` fusionnerait deux équipes)
    n'existe pas pour une durée — `"TCN (1)"` décollé donne `"TCN"`, que
    `_RE_DURATION` rejette. Aucune durée légitime ne finit par une parenthèse qui
    ne soit pas un rang : stricte pour le texte libre, permissive pour les
    durées gardées.
    """
    return _strip_rank(value, _RE_RANK_SUFFIX)


# Vocabulaire temps franco-anglais (C4) : un préfixe d'arrivée
# (`temps`/`arrivee`/`finish`) suivi d'un suffixe qui distingue chip/gun/texte.
# Une table d'égalités exactes échoue en silence hors relevé : les 9 épreuves
# du panel n'exposaient que les variantes françaises et `Finish` nu, et
# l'épreuve 380823 (Bike & Run de Pontcharra), qui ne publie que `Finish.GUN`,
# y perdait ses 58 temps (`raw_data` contenait pourtant `'Finish.GUN':
# '31:27'`). La règle de forme généralise sans élargir à l'aveugle : préfixe et
# suffixe restent deux alternations **fermées**, ancrées `^…$` — `finisher.chip`
# et `tempsintermediaire.gun` ne passent pas. `temps` nu reste géré à part,
# dans la table d'égalités exactes de `_role`.
#
# Priorité entre les trois suffixes (cf. `_role` puis le repli de
# `_map_columns`) : **chip > gun > texte**. Chip et gun sont deux temps
# officiels réellement observés (`Arrivée.*`, 411749/410891) ; `.text` ne l'a
# jamais été sous ces trois racines. Le rôle distinct `temps_texte` existe pour
# qu'un `.TEXT` énuméré **avant** un `.CHIP` dans `Fields` ne squatte pas la
# place du chip (`_map_columns` retient le premier champ qui revendique un rôle).
_RE_TIME_SUFFIX = re.compile(r"^(temps|arrivee|finish)\.(gun|chip|text)$")

# `FinishResult.TEXT` (C1) — racine distincte, appariée à son **seul** suffixe.
#
# Mesuré sur 406211 (World Triathlon Para Cup, Besançon) : ses 13 listes
# publiées exposent leur chrono sous
# `switch([{Selector.Splits}.NAME]=[Finish.NAME];[FinishResult.TEXT];…)`, que
# `_peel` réduit à `finishresult.text`. Sans cette entrée, ses 42 participants
# sortent sans `total_time` alors que la valeur est dans la ligne, et
# `services/cache.is_fresh` classe la course « en cours » (TTL 10 min au lieu
# de 30 j) — d'où un re-scraping perpétuel.
#
# Constante à part, et non quatrième racine de l'alternation ci-dessus, dont le
# suffixe est mutualisé : `finishresult.gun`/`.chip` y deviendraient reconnus,
# donc de priorité **haute**, alors qu'aucun n'a jamais été observé. L'appariement
# rend vraie **par construction** la propriété qui fait la sûreté de C1 —
# `finishresult` ne peut obtenir que `temps_texte`, le rôle le plus faible. Une
# épreuve qui publierait un jour `FinishResult.GUN` verrait sa valeur partir en
# `raw_data` : visible et récupérable, plutôt que promue en silence.
_RE_FINISH_RESULT_TEXT = re.compile(r"^finishresult\.text$")

# `<split>.AGEGROUP.P` / `.OVERALL.P` / `.GENDER.P` : rang d'un segment (#984).
_RE_QUALIFIED_SPLIT_RANK = re.compile(r"^[a-z0-9_]+\.(agegroup|overall|gender)\.p$")


def _role(peeled: str) -> str:
    """Rôle sémantique d'une expression pelée, "" si non reconnu.

    Vocabulaire relevé sur les 9 épreuves du panel (§6 du sondage) : le jeu
    initial, calibré sur une seule épreuve, laissait 506 lignes sur 507 sans nom
    ni temps sur une autre.

    Ordre des tests significatif. Les rangs nommés passent **avant** la règle du
    suffixe `.p`, car `OuStatut([AUTORANK.p])` est le rang général et non un rang
    de split : traité par la règle générique, il était écarté et l'épreuve
    perdait son classement. La règle du suffixe reste indispensable pour tout le
    reste — une expression suffixée `.p` / `.overall.p` est **toujours** un rang,
    jamais un temps, sans quoi `[Natation.OVERALL.P]` (« 2. ») passerait pour le
    temps de natation, qui vit dans la colonne suivante. La casse du suffixe
    varie (`.P` et `.p` coexistent) : le pelage ayant tout mis en minuscules, la
    comparaison est de fait insensible à la casse.
    """
    # Le dossard vient de `DataFields.index("BIB")`, jamais d'une colonne
    # d'affichage : sans cette écartement explicite, `"#"&[BIB]` (étiqueté
    # « N° ») se faisait passer pour un segment de course.
    if peeled in ("bib", "displaybib", "dossard", "dossardbis"):
        return "dossard_affiche"  # colonne à écarter
    # `[Natation.AGEGROUP.P]` est le rang de catégorie d'un split : testé avant
    # la règle `agegroup`, qui en faisait la catégorie si la colonne précédait
    # la vraie (`_map_columns` retient le premier champ, #984).
    if _RE_QUALIFIED_SPLIT_RANK.match(peeled):
        return "rang_de_split"
    # `RANK1` seul, pas `RANKn` : sur 342814 et 386706, `RANK2`/`RANK3` sont
    # les rangs de sexe et de catégorie collés à leur cellule. Mesuré sur
    # 386706 : `RANK1` court de 1 à N sur le contest, sexes mêlés (#984).
    if (
        "classementgeneral" in peeled
        or "autorank" in peeled
        or peeled in ("rank1", "rank1p", "rank1.p", "classementgen")
    ):
        return "rang"
    # Rang de sexe seul (404650, listes « Scratch » par sexe ; `ClassementMFJ`
    # des listes enfants de 386706, groupées par sexe). La forme collée au
    # sexe, `classementmf.psexemf`, reste à la règle `sexemf` (#984).
    if peeled in ("classementmf", "classementmf.p", "classementmfj"):
        return "rang_sexe"
    if "classementcategorie" in peeled or "agegroup" in peeled:
        return "rang_categorie"
    if "categorie" in peeled or "category" in peeled:
        return "categorie"
    # `#[ClassementMF.p][SexeMF]` colle le rang de sexe au sexe : reconnu ici,
    # avant la règle du suffixe, car la cellule porte les deux.
    if "sexemf" in peeled:
        return "sexe"
    if peeled.endswith(".p"):
        return "rang_de_split"  # colonne à écarter
    if any(
        pattern in peeled
        for pattern in ("affichernom", "nomrelais", "nomequipe", "lfname", "displayname")
    ):
        return "nom"
    # Champs natifs du participant (342814, #897). Égalité stricte : `NomFamille2`
    # et `Prenom2` sont ceux du second équipier d'un duo.
    if peeled == "lastname":
        return "nom_famille"
    if peeled == "firstname":
        return "prenom"
    if "club" in peeled:
        return "club"
    if peeled in ("sex", "sexe", "gender"):
        return "sexe"
    if peeled in (
        "time", "temps", "tempstotal", "tempsfinal", "tempsfinal.decimal",
        "tempscorrige", "tempsoustatut", "finish", "arrivee",
    ):
        return "temps"
    # Priorité chip > gun > texte : cf. le commentaire de `_RE_TIME_SUFFIX`.
    # `_map_columns` résout le repli pistolet, `_build_result` le repli texte.
    found = _RE_TIME_SUFFIX.match(peeled)
    if found:
        suffix = found.group(2)
        if suffix == "gun":
            return "temps_pistolet"
        if suffix == "text":
            return "temps_texte"
        return "temps"
    if _RE_FINISH_RESULT_TEXT.match(peeled):
        return "temps_texte"
    return ""


# Colonnes d'agrément (drapeau, photo, écart au leader) que le §6 du sondage
# demande d'exclure **explicitement** de la candidature au rôle de segment.
#
# L'exclusion porte sur l'**expression de colonne** pelée, jamais sur le libellé
# affiché : sur l'event 406211, `CustomFlag` est étiqueté `{FR:Nat.|EN:Team}`,
# soit « Nat. » une fois l'i18n retiré (I1) — indiscernable de « Natation ».
# Seule l'expression distingue les deux sans ambiguïté.
#
# Ce que la mesure établit, entrée par entrée, sur les 17 épreuves capturées :
#
#   - `customflag` (27 listes) est **la seule qui porte réellement** : elle pèle
#     en un token simple, est étiquetée sur 3 épreuves, et entrait donc bien
#     dans `segments`. Ses 766 cellules n'étaient neutralisées que parce que
#     leur valeur `[img:…]` est effacée par `_clean_cell` et devient falsy —
#     par accident, pas par conception. Une épreuve qui servirait son drapeau
#     autrement (code pays en texte) rouvrirait le faux positif.
#   - `lienphotos` pèle aussi en token simple (13 listes, 3 graphies), mais
#     n'apparaît que dans `DataFields`, jamais dans `list.Fields` : elle n'est
#     aujourd'hui candidate à rien. Entrée **défensive**.
#   - `nation.iocname`, `icone("photos")` et `gaptimetop(…)` sont déjà écartées
#     par la forme (`_RE_SIMPLE_TOKEN` refuse le point et la parenthèse).
#     Entrées **défensives** elles aussi : elles nomment l'intention plutôt que
#     de dépendre d'une propriété de `_RE_SIMPLE_TOKEN` qui pourrait bouger.
#
# Deux colonnes de même nature observées hors de cette liste —
# `ChampionOrTeamJersey` et `TeamJersey`, des maillots en `[img:…]` sur 392745 —
# restent candidates et neutralisées par leur seule valeur. Elles ne figurent
# pas au §6 ; les ajouter ici serait un élargissement non instruit.
_EXACT_EXCLUSIONS = frozenset({"customflag", "lienphotos", "nation.iocname"})
_PREFIX_EXCLUSIONS = ("icone(", "gaptimetop(")


# Une pénalité a la forme d'une durée mais n'est pas une portion du parcours :
# stockée en split, elle devenait le seul « découpage » d'un athlète (Embrunman
# 350635, `{EN:Pen.|…}`, #1118). Reconnue sur l'expression **ou** le libellé.
_RE_PENALTY = re.compile(r"penal|^pen\.?$")


def _is_penalty(peeled: str, label: str) -> bool:
    return any(_RE_PENALTY.search(strip_accents(text).lower()) for text in (peeled, label))


def _is_excluded_column(peeled: str) -> bool:
    """Vrai si l'expression pelée désigne une colonne d'agrément, jamais un segment.

    **Portée exacte** : cette garde n'est consultée que sur la branche « segment
    candidat » de `_map_columns`. Elle n'écarte donc pas une colonne qui
    obtiendrait d'abord un **rôle** via `_role` — celui-ci est testé avant. La
    distinction est inerte aujourd'hui (aucune des cinq entrées ne matche
    `_role`) mais elle n'est pas garantie par construction : ce n'est pas une
    exclusion générale de la colonne, seulement de sa candidature au rôle de
    segment.

    Angle mort consigné : la comparaison des enrobages est faite sur la
    parenthèse **collée** au nom. `Icone ("photos")`, avec une espace, ne serait
    pas exclu. Variante jamais observée sur le panel (13 listes, toutes en
    `Icone("photos")`), et `_peel` ne normalise pas les espaces — à traiter si
    une épreuve la produit un jour, plutôt qu'à deviner ici.
    """
    return peeled in _EXACT_EXCLUSIONS or peeled.startswith(_PREFIX_EXCLUSIONS)


def _map_columns(
    payload: dict,
) -> tuple[dict[str, int], list[tuple[str, int]], dict[str, int]]:
    """(rôles, segments, extras) — l'index de chaque colonne du payload.

    Étage 1, l'index : `col = DataFields.index(Field.Expression)`, l'algorithme
    exact de `RRPublish.js`. `DataFields` est à la **racine du payload**
    (`payload["list"]["DataFields"]` vaut `null`) et préfixe toujours `BIB` et
    `ID`, qui n'ont pas d'entrée dans `Fields`. Cette indirection reste
    indispensable : `DataFields` compte régulièrement plus d'entrées que
    `Fields` (20 contre 18 sur Rumilly, 22 contre 19 sur Genève), donc lire les
    colonnes positionnellement les décalerait toutes. Le dossard, lui, vient de
    `DataFields.index("BIB")` et ne passe par aucune heuristique.

    Étage 2, le rôle : cf. `_role`. Un champ dont l'expression est un token nu
    entre crochets (`[Natation]`) et sans suffixe de rang est un **segment**,
    étiqueté par son `Label` (passé par `_label_i18n`), sauf si son expression
    figure dans la liste d'exclusion des colonnes d'agrément
    (cf. `_is_excluded_column`). Tout le reste part en extras → `raw_data`, sous son
    expression. Un segment candidat dont la cellule n'est pas une durée y rejoint
    aussi `raw_data`, mais sous son libellé (`_build_result`, #978).

    `Fields` vit sous `payload["list"]`.
    """
    data_fields = [str(e) for e in payload.get("DataFields") or []]
    index_by_expr = {expr: i for i, expr in enumerate(data_fields)}

    roles: dict[str, int] = {}
    segments: list[tuple[str, int]] = []
    extras: dict[str, int] = {}

    if "BIB" in index_by_expr:
        roles["bib"] = index_by_expr["BIB"]

    list_fields = (payload.get("list") or {}).get("Fields")
    for field in list_fields or []:
        expr = str(field.get("Expression") or "")
        col = index_by_expr.get(expr)
        if col is None:
            logger.debug("RaceResult : champ sans colonne de données (%r)", expr)
            continue
        peeled = _peel(expr)
        label = _label_i18n(str(field.get("Label") or "").strip())
        role = _role(peeled)
        if not role and label.lower() in _TEAM_CATEGORY_LABELS:
            role = "categorie"
        # Nom d'équipe porté par un attribut libre (`ATF5` « Nom Equipe »,
        # 342814) : l'expression ne dit rien, seul le libellé le nomme (#897).
        if not role and label.lower() in _TEAM_NAME_LABELS:
            role = "nom_equipe"
        if (
            not role
            and _RE_TIME_N.match(peeled)
            and label.lower() in _FINISH_TIME_LABELS
        ):
            role = "temps"
        if role in ("rang_de_split", "dossard_affiche"):
            continue
        if role and role not in roles:
            roles[role] = col
            continue
        # Segment candidat : expression réduite à un token simple, étiquetée.
        # Les crochets ne sont PAS exigés — certaines épreuves écrivent
        # `Natation` là où d'autres écrivent `[Natation]`, et l'exigence les
        # privait de tous leurs splits. La qualification finale se fait sur la
        # forme des valeurs, ligne à ligne (cf. `_RE_DURATION`).
        if (
            not role
            and label
            and not _is_excluded_column(peeled)
            and not _is_penalty(peeled, label)
            and _RE_SIMPLE_TOKEN.match(peeled)
        ):
            segments.append((label, col))
        else:
            # Un rôle déjà pris ne doit pas faire disparaître la colonne : elle
            # part en extras plutôt que d'être perdue silencieusement. Cas réel :
            # une liste relais expose `ucase([NomRelais])` (nom d'équipe) puis
            # `AfficherNoms` (les équipiers) — les deux pèlent vers « nom ».
            extras[expr] = col

    # La catégorie partage la colonne du rang de catégorie (cellule « 1.S4M »),
    # sauf si une colonne de catégorie distincte a déjà été reconnue.
    if "rang_categorie" in roles:
        roles.setdefault("categorie", roles["rang_categorie"])
    # Temps au pistolet en repli quand l'épreuve n'expose pas de temps réel.
    # Le gun est un champ d'horloge : sa valeur est une durée ou rien, il peut
    # donc être promu ici, sans regarder les lignes.
    if "temps_pistolet" in roles:
        roles.setdefault("temps", roles.pop("temps_pistolet"))
    # `temps_texte` n'est **pas** promu ici, à la différence du pistolet : une
    # colonne `.text` porte le *texte affiché*, qui vaut le chrono sur une
    # ligne terminée mais un libellé de statut (`"DNF"`, `"DSQ"`) sur les
    # autres. La promotion est donc ligne à ligne, sous condition de durée,
    # dans `_build_result` — cf. le commentaire de `total_time` qui s'y trouve.
    return roles, segments, extras


_RE_GROUP_PREFIX = re.compile(r"^#\d+_")


def _strip_group_prefix(group_key: str) -> str:
    """Retire le préfixe d'ordonnancement d'une clé de groupe (`#1_Distance M`).

    Le numéro n'est qu'un rang d'affichage : il ne code ni le contest ni le
    statut. `#2_Abandons` et `#3_Non Partants` sur une épreuve, `#2_Non Partants`
    sur une autre — s'y fier ferait passer des non-partants pour des abandons.
    """
    return _RE_GROUP_PREFIX.sub("", str(group_key)).strip()


def _iter_groups(
    data,
    *,
    contest: str = "",
    status: str = "",
    gender: str = "",
    depth: int = 0,
    known_contests: frozenset[str] = frozenset(),
) -> list[tuple[str, str, str, list]]:
    """[(libellé contest, libellé statut, libellé sexe, lignes), …] depuis `data`.

    La profondeur de `data` **varie** — tableau plat, un niveau, ou deux — et
    parfois au sein d'une même épreuve. On descend donc récursivement jusqu'aux
    feuilles au lieu de présumer une forme fixe.

    Le niveau 0 nomme le **contest** (`#1_Distance M`, qui recoupe exactement
    `config["contests"]`) — **sauf** s'il est en réalité un statut. Un groupe de
    niveau 0 `#2_Abandons` produisait `contest="Abandons", status=""`, perdant le
    statut des abandons (issue #64). Un libellé de niveau 0 n'est donc reclassé
    en statut que s'il est reconnu par la table **fermée** de
    `derive_status_from_label` **et** absent de `known_contests` : ce croisement
    lève le risque symétrique — un contest légitimement nommé d'après un jeton de
    statut figure dans `contests`, il reste un contest.

    Les niveaux suivants nomment le statut — mais pas toujours : sur l'event
    406212 ils portent `#1_Masculin` / `#1_Féminin`, un groupement par **sexe**.
    Le libellé n'est donc retenu comme statut que s'il est reconnu par la même
    table ; tout libellé inconnu est un groupement neutre qui laisse le statut
    hérité intact. Traiter l'inconnu comme un abandon marquerait DNF les 175
    finishers de ce contest. Un libellé de sexe (`_group_gender`) est, lui,
    transmis à part : sans colonne sexe, c'est la seule trace du genre (#990).
    """
    if isinstance(data, list):
        return [(contest, status, gender, data)] if data else []
    if not isinstance(data, dict):
        if data is not None:
            logger.warning(
                "RaceResult : nœud de données ignoré, ni dict ni liste (%r)", type(data)
            )
        return []

    groups: list[tuple[str, str, str, list]] = []
    for group_key, content in data.items():
        label = _strip_group_prefix(group_key)
        recognized_status = derive_status_from_label(label)
        if depth == 0:
            # À la racine, un libellé reconnu comme statut et absent des contests
            # est un groupe de statut (`Abandons`), pas un contest : il porte le
            # statut et laisse le contest hérité (vide) intact.
            if recognized_status and label.strip().lower() not in known_contests:
                # On propage le libellé **brut** (comme à la profondeur ≥ 1) :
                # `_build_result` re-dérive la constante STATUS_* en aval.
                groups += _iter_groups(
                    content, contest=contest, status=label, gender=gender,
                    depth=1, known_contests=known_contests,
                )
            else:
                groups += _iter_groups(
                    content, contest=label, status=status, gender=gender,
                    depth=1, known_contests=known_contests,
                )
        else:
            inherited_status = label if recognized_status else status
            inherited_gender = label if not recognized_status and _group_gender(label) else gender
            groups += _iter_groups(
                content, contest=contest, status=inherited_status, gender=inherited_gender,
                depth=depth + 1, known_contests=known_contests,
            )
    return groups


_NON_FINISHERS = (STATUS_DNF, STATUS_DNS, STATUS_DSQ)

_MALE_GROUPS = frozenset({"masculin", "masculins", "homme", "hommes", "men"})
_FEMALE_GROUPS = frozenset({"feminin", "feminins", "femme", "femmes", "women", "dames"})
# Relais, duo, équipe : un sexe de groupe ou de catégorie y décrit l'équipe.
_RE_TEAM_EVENT = re.compile(r"\b(relais?|relay|[eé]quipes?|duo|team)\b", re.IGNORECASE)


def _group_gender(label: str) -> str:
    """`"M"`, `"F"` ou `""` pour un libellé de groupe (`Féminin`, `Hommes`, `Cadets H`)."""
    folded = strip_accents(label.strip().lower())
    if folded in _MALE_GROUPS:
        return "M"
    if folded in _FEMALE_GROUPS:
        return "F"
    return gender_from_category(label)


# ── Noms d'équipe : ne pas les découper en (nom, prénom) (issue #63) ─────────
#
# `split_athlete_name` (partagé, `scrapers/utils.py`) est calibré pour un nom de
# personne. Sur un nom d'équipe (« GUILLAUME & ANTHONY », « Les Inconnus
# Associés »), il mutile l'identité. On ne le corrige pas là — d'autres scrapers
# en dépendent, et des noms de personne portent `/` ou `-` — mais on garde son
# appel dans `_build_result`, à partir de deux signaux propres à RaceResult.
_TEAM_NAME_FIELDS = ("nomrelais", "nomequipe", "affichernoms")
#: Libellés d'une colonne d'attribut libre qui porte le nom d'équipe (#897).
_TEAM_NAME_LABELS = frozenset({"nom equipe", "nom équipe"})


def _is_team_name(name_col_expr: str, value: str) -> bool:
    """Vrai si la cellule « nom » porte un nom d'équipe, à ne pas découper.

    Deux gardes :

    1. **Par valeur** : `&` sépare deux personnes (« GUILLAUME & ANTHONY »). Il
       n'apparaît jamais dans un nom de personne, contrairement à `/` ou `-`
       (que `split_athlete_name` doit continuer de couper) : garde sûre, valable
       même sur une colonne mixte. La virgule est écartée — `LFNAME` rend
       « NOM, Prénom » pour un individu.
    2. **Par colonne** : `NomRelais` / `NomEquipe` / `AfficherNoms` (pluriel :
       les équipiers) sert une colonne **entièrement** d'équipe. La
       conditionnelle `if([Relais]=1;[NomRelais];[AfficherNom])` en est exclue :
       elle mêle équipes et individus ligne à ligne, et `_peel` la réduit à
       `nomrelais` — traiter alors toute la colonne en équipe cesserait de
       découper ses individus. Ses lignes d'équipe retombent sur la garde 1.
    """
    if "&" in value:
        return True
    if ";" in name_col_expr or _RE_COMPARISON.search(name_col_expr):
        return False
    return _peel(name_col_expr) in _TEAM_NAME_FIELDS


def _is_conditional_team_name_column(name_col_expr: str) -> bool:
    """Colonne « nom » conditionnelle capable de rendre une équipe (angle mort #63).

    Une conditionnelle `if([Relais]=1;ucase([NomRelais]);[AfficherNom])` mêle
    équipes et individus : un nom d'équipe **sans `&`** y échappe aux deux gardes
    de `_is_team_name`. On ne peut pas le détecter ligne à ligne (le champ
    `[Relais]` par ligne n'est pas exposé de façon fiable), mais on repère la
    colonne — conditionnelle **et** pelant vers un champ d'équipe — pour la
    signaler. `if([STATUS]<>2;[AfficherNom])` pèle vers `affichernom` → False.
    """
    if ";" not in name_col_expr and not _RE_COMPARISON.search(name_col_expr):
        return False
    return _peel(name_col_expr) in _TEAM_NAME_FIELDS


def _name_expression(payload: dict, roles: dict[str, int]) -> str:
    """Expression source de la colonne ayant gagné le rôle « nom » (issue #63).

    `_map_columns` ne retient que l'index de colonne ; on re-dérive l'expression
    depuis `DataFields` pour que les gardes ci-dessus puissent juger la colonne.
    `""` si l'épreuve n'expose pas de colonne « nom ».
    """
    col = roles.get("nom")
    if col is None:
        return ""
    data_fields = [str(e) for e in payload.get("DataFields") or []]
    return data_fields[col] if col < len(data_fields) else ""


def _build_result(
    row: list,
    roles: dict[str, int],
    segments: list[tuple[str, int]],
    extras: dict[str, int],
    *,
    source_url: str,
    event_name: str,
    event_date,
    contest_label: str,
    status_label: str,
    name_col_expr: str = "",
    gender_label: str = "",
    infer_gender: bool = True,
) -> ScrapedResult:
    """Construit un `ScrapedResult` depuis une ligne de données RaceResult."""

    def cell(role: str) -> str:
        col = roles.get(role)
        if col is None or col >= len(row):
            return ""
        return _clean_cell(row[col])

    # Le libellé de contest porte le même enrobage i18n que les colonnes
    # (`{EN:Quart|FR:Quart}`, #1088).
    contest_label = _label_i18n(contest_label)
    qualified_name = qualify_event_name(event_name, contest_label)
    r = ScrapedResult(
        source_url=source_url,
        provider="raceresult",
        bib_number=cell("bib"),
        event_name=qualified_name,
        event_date=event_date,
        event_type=classify_event_type(contest_label, context=event_name),
    )

    # `nom`/`club`/`temps` peuvent désormais provenir d'une expression composée
    # que C2 a fait converger vers ce rôle (`[TIME] & " (" & [TIME.OVERALL.P] &
    # ")"`, imbriquée ou non dans un `if(…)`) : leur valeur porte alors le même
    # rang collé qu'un segment, et `_strip_rank_suffix` les protège pareil —
    # avec la variante stricte de la regex (point exigé), car ce sont des
    # champs de texte libre où une parenthèse finale peut être légitime.
    # `sexe`/`categorie` passent par `_split_rank_category`, qui fait de même
    # avec la regex permissive (vocabulaire fermé, pas d'ambiguïté possible).
    # Nom d'équipe (issue #63) : `split_athlete_name` le mutilerait
    # (« GUILLAUME & ANTHONY » → nom='GUILLAUME', prenom='& ANTHONY'). On garde
    # alors la cellule entière comme `nom`, `prenom` vide. Cf. `_is_team_name`.
    name_cell = _strip_rank_suffix(cell("nom"))
    team_cell = _strip_rank_suffix(cell("nom_equipe"))
    is_team = _is_team_name(name_col_expr, name_cell)
    if is_team:
        name, firstname = name_cell, ""
    elif name_cell:
        name, firstname = split_athlete_name(name_cell)
    elif team_cell:
        # Sans colonne « nom » d'affichage (#897) : l'équipe d'un duo est son
        # identité, comme `NomEquipe` ; `LASTNAME`/`FIRSTNAME` n'y nomment que
        # le premier équipier.
        name, firstname = team_cell, ""
    else:
        name, firstname = cell("nom_famille"), cell("prenom")
    r.athlete_name, r.athlete_firstname = name, firstname
    r.club = _strip_rank_suffix(cell("club"))
    # `ucase([SEX]) & iif(…)` sérialise « M (1.) » : le rang de sexe voyage dans
    # la même cellule que le sexe et doit en être détaché.
    r.rank_gender, r.gender = _split_rank_category(cell("sexe"))
    gender_rank_cell = cell("rang_sexe")
    r.rank_gender = r.rank_gender or normalize_rank(gender_rank_cell)
    r.rank_category, r.category = _split_rank_category(cell("categorie"))
    if roles.get("rang_categorie") != roles.get("categorie"):
        r.rank_category = r.rank_category or _split_rank_category(cell("rang_categorie"))[0]
    # Sans colonne sexe, la catégorie (`S1M`) puis le groupe (`#1_Féminin`)
    # portent le genre (#990) ; jamais pour une équipe. Une ligne `hidden` ne
    # connaît pas son contest (relais ou non) : elle ne déduit rien.
    if (
        infer_gender
        and not r.gender
        and not is_team
        and not _RE_TEAM_EVENT.search(contest_label)
    ):
        r.gender = gender_from_category(r.category) or _group_gender(gender_label)
    # `total_time` n'a aucun garde-fou de forme en aval : `normalize_time`
    # renvoie son entrée **telle quelle** quand elle ne la reconnaît pas, si
    # bien qu'un libellé partirait en base comme chrono.
    #
    # La colonne du rôle `temps` est **gardée par la reconnaissance de
    # `normalize_time`**, non par `_RE_DURATION` : ce dernier est plus étroit (il
    # rejette `1h23'45`, que `normalize_time` sait lire), donc l'employer ici
    # perdrait des formats légitimes rendus par une horloge `.chip`/`.gun`. Le
    # rôle `temps` est en effet plus large que ces horloges : la table
    # d'égalités exactes de `_role` y range `tempsoustatut`, et `OuStatut(…)`
    # étant un enrobage pelé, `OuStatut([Temps])` obtient ce rôle et peut donc
    # rendre un statut. Sans cette garde, un libellé (`"DNF"`, `"Abandon"`)
    # partait en `total_time` comme un chrono, puis la ligne était marquée
    # `finisher` par la clôture ci-dessous (trou pré-existant à C1, mesuré
    # latent — aucune valeur non-durée sur les 12 épreuves du panel ; issue #62).
    #
    # La colonne `.text`, elle, rend le *texte affiché* : le chrono sur une
    # ligne terminée, mais `"DNF"`/`"DSQ"` sur un non-finisher. Elle n'est donc
    # retenue en repli que si sa valeur **est** une durée — même qualification
    # `_RE_DURATION` que les segments plus bas, et pour la même raison : un
    # segment non reconnu et un temps d'arrivée non reconnu sont le même
    # signal. Sans cette garde, un `"DNF"` deviendrait un `total_time` et la
    # ligne serait ensuite marquée `finisher` par la clôture ci-dessous.
    #
    # Ce repli étant évalué **ligne à ligne**, il couvre trois cas et non un
    # seul : l'épreuve qui ne publie aucun chip ni gun (406211), la ligne où une
    # colonne d'horloge existe et rend une cellule vide — que la résolution en
    # amont, dans `_map_columns`, abandonnait définitivement au profit d'une
    # colonne muette — et, depuis #62, la ligne dont la colonne `temps` rend un
    # statut plutôt qu'une durée. Le repli restant borné par `_RE_DURATION`, il ne
    # peut injecter qu'une vraie durée, jamais un statut. Élargissement latéral
    # assumé, et inerte sur le panel : aucune épreuve n'y gagne ni n'y perd de temps.
    finish_time = _strip_rank_suffix(cell("temps"))
    time_masked = "_" in finish_time
    if not _RE_NORMALIZED_DURATION.match(normalize_time(finish_time)):
        finish_time = ""
    if not finish_time:
        candidate = _strip_rank_suffix(cell("temps_texte"))
        if _RE_DURATION.match(candidate):
            finish_time = candidate
    r.total_time = normalize_time(finish_time)
    r.is_relay = heat_is_relay(contest_label)

    # La cellule de rang porte le rang **ou** le statut (`OuStatut(…)`).
    rank_cell = cell("rang")
    r.rank_overall = normalize_rank(rank_cell)

    # Deux signaux concordants, le groupe primant sur la cellule : un groupe
    # « Abandons » qualifie toute la tranche, la cellule ne renseigne que les
    # payloads sans sous-groupe de statut.
    r.status = (
        derive_status_from_label(status_label)
        or derive_status_from_label(rank_cell)
        or derive_status_from_label(gender_rank_cell)
        or ""
    )

    # Une colonne candidate ne devient un segment que si sa valeur est bien une
    # durée : c'est ce qui écarte les colonnes « Tours » ou « Distance », dont
    # l'expression est un token simple indiscernable de celle d'un split. Le
    # rang suffixé est décollé AVANT cette qualification (`_RE_DURATION` le
    # rejetterait tel quel et ferait perdre le split entier), avec la variante
    # PERMISSIVE (`_strip_rank_suffix_segment`, point facultatif) : RaceResult
    # suffixe l'intermédiaire des finishers sans point (`"2:05:29 (2)"`) et
    # laisse la durée nue aux non-finishers — sans le permissif, seul le
    # non-finisher fuyait (verrou C, #84). Le permissif est sûr ici, car
    # `_RE_DURATION` en aval rejette tout ce qui n'est pas une durée.
    r.segments = [
        (label, normalize_time(value))
        for label, col in segments
        if col < len(row)
        and (raw_cell := _clean_cell(row[col]))
        and (value := _strip_rank_suffix_segment(raw_cell))
        and _RE_DURATION.match(value)
    ] or None

    r.raw_data = {
        expr: _clean_cell(row[col]) for expr, col in extras.items() if col < len(row)
    }
    # Un segment candidat dont la cellule n'est pas une durée n'est pas un split :
    # sa valeur se garde sous son libellé, faute de quoi elle disparaissait sans
    # trace (#978).
    for label, col in segments:
        raw_cell = _clean_cell(row[col]) if col < len(row) else ""
        if raw_cell and not _RE_DURATION.match(_strip_rank_suffix_segment(raw_cell)):
            r.raw_data.setdefault(label, raw_cell)

    # Nettoyage systématique de la maison (cf. wiclax.py) : un non-finisher n'a
    # ni temps total ni rang, quoi qu'annonce le payload.
    if r.status in _NON_FINISHERS:
        r.total_time = ""
        r.rank_overall = r.rank_category = r.rank_gender = None
    elif r.total_time or (r.rank_overall and time_masked):
        # Un rang sans statut est un classé quand son temps est masqué par `_`
        # (`'_2:30:14'`) : l'import en faisait un DNF classé (#1238). Le temps
        # est reconstruit en fin de pipeline (`_merge_masked`).
        r.status = r.status or "finisher"

    return r


def _time_cell(row: list, roles: dict[str, int]) -> str:
    """Cellule brute du temps d'arrivée, rang suffixé décollé."""
    col = roles.get("temps")
    if col is None or col >= len(row):
        return ""
    return _strip_rank_suffix(_clean_cell(row[col]))


def _name_cell(row: list, roles: dict[str, int]) -> tuple[str, str]:
    """(rôle, cellule brute) du nom ou, à défaut, de l'équipe."""
    for role in ("nom", "nom_equipe"):
        col = roles.get(role)
        if col is not None and col < len(row):
            if value := _strip_rank_suffix(_clean_cell(row[col])):
                return role, value
    return "", ""


def _club_cell(row: list, roles: dict[str, int]) -> str:
    col = roles.get("club")
    if col is None or col >= len(row):
        return ""
    return _strip_rank_suffix(_clean_cell(row[col]))


def _identity_from_cell(cell: str, role: str, name_col_expr: str) -> tuple[str, str]:
    """(nom, prénom) d'une cellule de nom, découpée comme dans `_build_result`."""
    if role == "nom_equipe" or _is_team_name(name_col_expr, cell):
        return cell, ""
    return split_athlete_name(cell)


def _masked_names_compatible(a: str, b: str) -> bool:
    """Deux cellules de nom masquées par `_` désignent la même personne (#1238) :
    même longueur, et accord sur chaque caractère connu des deux côtés, casse et
    accents neutralisés. Une mise en forme différente (« NOM, Prénom » contre
    « Prénom NOM ») échoue : la cellule est alors écartée, par prudence."""
    a, b = strip_accents(a).lower(), strip_accents(b).lower()
    return bool(a) and len(a) == len(b) and all(
        x == y or "_" in (x, y) for x, y in zip(a, b, strict=True)
    )


def _merge_masked(candidates: list[str]) -> str:
    """Cellule reconstruite en croisant celles d'un même enregistrement (temps,
    nom ou club), `_` valant inconnu (#1238, #1239) ; `""` si un caractère reste
    inconnu, si deux cellules se contredisent ou n'ont pas la même longueur.
    L'accord se juge casse et accents neutralisés, comme
    `_masked_names_compatible` ; le caractère retenu est celui de la première
    cellule qui le connaît, la publiée passant en tête, et prend la casse du
    reste de son mot dans la publiée (`DU_ONT` + `Dupont` → `DUPONT`)."""
    if len({len(c) for c in candidates}) != 1:
        return ""
    merged = []
    for chars in zip(*candidates, strict=True):
        known = [c for c in chars if c != "_"]
        if not known or len({strip_accents(c).lower() for c in known}) != 1:
            return ""
        merged.append(known[0])
    published = candidates[0]
    for word in re.finditer(r"[^\s,]+", published):
        rest = [c for c in word.group()[1:] if c.isalpha()]
        for i in range(word.start() + 1, word.end()):
            if published[i] == "_" and rest and all(c.isupper() for c in rest):
                merged[i] = merged[i].upper()
            elif published[i] == "_" and rest and all(c.islower() for c in rest):
                merged[i] = merged[i].lower()
    return "".join(merged)


def _fetch_list(
    event_id: str,
    key: str,
    listname: str,
    contest: str,
    client: httpx.Client,
) -> dict | None:
    """Payload d'une liste pour un contest donné, `None` si indisponible.

    Un 404 (liste annoncée mais non servie) est journalisé en `debug` et renvoie
    `None` — le balayage continue. Les autres erreurs HTTP remontent : une
    épreuve à moitié importée dont toutes les lignes portent un temps bascule en
    « terminée » pour `services/cache.is_fresh`, ce qui gèle le cache 30 jours
    sur une perte évitable, alors qu'un échec dur remonte en `BatchFailure` et
    sera re-tenté. Si de la robustesse est voulue ici, la réponse est un retry
    avec backoff, pas une dégradation silencieuse.
    """
    resp = client.get(
        f"{_API_BASE}/{event_id}/results/list",
        params={
            "key": key,
            "listname": listname,
            "contest": contest,
            "page": "results",
        },
        headers=HEADERS,
    )
    if resp.status_code == 404:
        logger.debug(
            "RaceResult %s : liste %r absente pour contest=%s", event_id, listname, contest
        )
        return None
    resp.raise_for_status()
    try:
        payload = resp.json()
    except ValueError:
        logger.debug("RaceResult %s : liste %r non JSON", event_id, listname)
        return None
    if not isinstance(payload, dict) or not payload.get("data"):
        return None
    return payload


def _richness(r: ScrapedResult) -> int:
    """Nombre de champs **renseignés** — arbitre les doublons entre listes.

    Compte les données, pas les colonnes : une liste large mais vide ne doit pas
    l'emporter sur une liste étroite et renseignée, sous peine d'effacer le club,
    qui est le critère d'attribution au club (TCN).
    """
    fields = (
        r.athlete_name, r.athlete_firstname, r.club, r.category, r.gender, r.total_time
    )
    return (
        sum(1 for c in fields if c)
        + len(r.segments or [])
        + sum(1 for v in r.raw_data.values() if v)
    )


def _normalized_contests(contests: dict) -> frozenset[str]:
    """Valeurs de `contests` normalisées (`strip().lower()`) pour comparaison.

    Une seule normalisation partagée entre le croisement de niveau 0 de
    `_iter_groups` (issue #64) et `_zero_groups_reliable`, qui comparent tous
    deux un libellé de groupe aux contests déclarés.
    """
    return frozenset(
        str(v).strip().lower() for v in (contests or {}).values() if str(v).strip()
    )


def _zero_groups_reliable(labels: set[str], contests: dict) -> bool:
    """Les libellés de groupe des listes `Contest="0"` recoupent-ils `contests` ?

    `Contest="0"` signifie « toutes catégories » : la liste ne dit pas à quel
    contest ses lignes appartiennent, et le libellé de groupe de niveau 0 est le
    seul indice disponible. Mais ce libellé n'est **pas** toujours un contest —
    mesuré, pas supposé :

    - 380823 (Bike & Run de Pontcharra) : une seule liste, groupes `10 Km` /
      `20 Km`, tous deux présents dans `contests`, dossards **disjoints**. Le
      groupement mirroite fidèlement les contests : s'en priver fusionnerait deux
      courses de distances différentes en une.
    - 409130 (24H Rollers du Mans) : trois listes, groupes `24h DECOUVERTE`
      (une **catégorie** — la liste s'appelle « Classement par catégories »),
      `14H`, et un groupe vide. Les dossards se **recouvrent massivement** : les
      72 de `24h DECOUVERTE` sont tous dans les 456 de `14H`, et 297 des 370 de
      la liste Qualifs aussi. Qualifier par ces libellés fabrique 3 `Course` et
      302 dossards présents dans plusieurs d'entre elles.

    D'où le critère **tout ou rien à l'échelle de l'épreuve** : on ne fait
    confiance au groupement de niveau 0 que si **chacun** de ses libellés est une
    valeur de `contests`. Un seul libellé étranger (catégorie, sélecteur de
    split, statut) suffit à disqualifier le groupement entier, car il révèle un
    axe d'affichage et non la partition en contests. Sur une épreuve publiée
    entièrement en `Contest="0"`, les lignes retombent alors sur le nom
    d'épreuve nu : une seule `Course`, où la fusion par dossard dédoublonne au
    lieu de dupliquer. Sur une épreuve **mixte**, ce repli créait au contraire
    une `Course` fantôme doublant les contests explicites (363395, 342814) :
    chaque ligne y rejoint son contest par `CONTEST.NAME`, ou est ignorée (#977).

    Noter que sur 409130 `14H` est bien une valeur de `contests` : une
    corroboration **par libellé** ne suffisait pas, elle laissait les 72 dossards
    de la catégorie dans une `Course` distincte de `14H` tout en les y laissant
    aussi. C'est le caractère global du critère qui ferme le défaut.
    """
    if not labels:
        return False
    known = _normalized_contests(contests)
    return bool(known) and all(lab.strip().lower() in known for lab in labels)


def _contest_column(payload: dict) -> int | None:
    """Index de la colonne `CONTEST.NAME` dans `DataFields`, `None` si absente (#977)."""
    for i, expr in enumerate(payload.get("DataFields") or []):
        if _peel(str(expr)) == "contest.name":
            return i
    return None


def _has_ranking(payload: dict) -> bool:
    """Vrai si la liste expose un temps d'arrivée ou un rang général (#977).

    Écarte d'une épreuve mixte les listes `Contest="0"` d'un autre ordre, comme
    les classements de segment Strava de 363395 : leurs lignes sortaient DNF,
    le temps du segment pour seul split.
    """
    roles, _segments, _extras = _map_columns(payload)
    return bool({"temps", "temps_texte", "rang"} & roles.keys())


def _prefer(candidate: ScrapedResult, previous: ScrapedResult) -> bool:
    """Vrai si `candidate` doit remplacer `previous` dans la fusion par clé.

    Une même épreuve expose couramment plusieurs listes sur un même contest
    (6 listes sur le contest 1 de l'event 392745, 3 en `Contest="0"` sur 409130) :
    la même personne y apparaît plusieurs fois, avec des colonnes différentes.

    Un statut non-finisher (DNF/DNS/DSQ) est un signal fort qui ne doit pas être
    écrasé par une ligne simplement plus riche mais muette sur le statut. Mais ce
    signal ne joue que face à une ligne concurrente sans **aucun temps d'arrivée
    réel** : un chrono est un signal plus fort qu'un statut annoncé. Sans cette
    seconde garde, une liste « Non Partants » figée à la veille (dossard
    réattribué, engagé finalement présent) écrasait temps, rang et club corrects.

    Au-delà des non-finishers, un temps d'arrivée réel prime aussi sur la seule
    richesse : une liste peut être plus large que le vrai classement (drapeau,
    écart au leader, colonnes non reconnues) tout en étant muette sur le temps.
    """
    if candidate.status in _NON_FINISHERS and not previous.total_time:
        return True
    if previous.status in _NON_FINISHERS and not candidate.total_time:
        return False
    if bool(candidate.total_time) != bool(previous.total_time):
        return bool(candidate.total_time)
    return _richness(candidate) > _richness(previous)


def _fill_missing_ranks(kept: ScrapedResult, other: ScrapedResult) -> None:
    """Comble les rangs vides de la ligne retenue par la fusion avec ceux de
    l'autre liste du même contest (#984).

    404650 publie rang général (« Scratch ») et rang de sexe (« MF ») dans deux
    listes distinctes : `_prefer` garde une ligne entière, l'un des deux rangs
    était perdu. Rien n'est comblé pour un non-finisher, ni entre deux
    identités distinctes.
    """
    if kept.status in _NON_FINISHERS or other.status in _NON_FINISHERS:
        return
    if _identities_conflict(kept, other):
        return
    for field in ("rank_overall", "rank_gender", "rank_category"):
        if getattr(kept, field) is None and getattr(other, field) is not None:
            setattr(kept, field, getattr(other, field))


# Champs scalaires qu'une ligne `hidden` peut combler côté publié (#60). Le
# publié fait autorité : l'enrichissement ne remplit qu'un trou, jamais n'écrase.
# Volontairement restreint — nom/prénom, rangs, statut et dossard n'y figurent
# pas : ils sont l'identité et le classement établis par le publié.
_ENRICHABLE_SCALAR_FIELDS = ("total_time", "club", "category", "gender")


def _enrich(existing: ScrapedResult, contribution: ScrapedResult) -> None:
    """Complète `existing` (ligne publiée) avec une ligne `hidden` appariée par
    dossard (#60). Mute `existing` en place ; comble les trous, n'écrase rien.

    - **Splits** : pris seulement si `existing` n'en avait **aucun**. On ne
      fusionne pas deux listes partielles de segments (cas non observé au panel ;
      inférence évitée) — cf. §7 du design.
    - **Scalaires** (`_ENRICHABLE_SCALAR_FIELDS`) : remplis s'ils sont
      vides côté publié.
    - **Rien d'autre** : identité, rangs, dossard et event_* restent ceux du
      publié. Un enrichissement ne peut pas dégrader ce qui est déjà établi.
    - **Exception, le statut** (#813) : quand le publié ne porte ni statut ni
      `total_time` (Embrunman — seul le `hidden` publie le chrono), la clôture
      de `_build_result` (`total_time` présent ⇒ `finisher`) ne s'est jamais
      déclenchée côté publié faute de matière. Combler `total_time` sans
      reproduire cette promotion laisse `status=""`. Depuis #940,
      `_renumber_duplicate_ranks` lit le statut effectif et n'en dépend plus ;
      la promotion garde le statut explicite côté scraper. Un `status` déjà établi
      (finisher ou non-finisher) côté publié n'est jamais reconsidéré : seul le
      cas « rien à établir » l'est.
    - **Pas de `total_time` pour un non-finisher** (#970) : le `hidden` porte
      alors le cumul au point d'abandon, pas un temps d'arrivée.
    """
    if not existing.segments and contribution.segments:
        existing.segments = contribution.segments
    for field in _ENRICHABLE_SCALAR_FIELDS:
        if field == "total_time" and existing.status in _NON_FINISHERS:
            continue
        if not getattr(existing, field) and getattr(contribution, field):
            setattr(existing, field, getattr(contribution, field))
    if not existing.status and existing.total_time:
        existing.status = STATUS_FINISHER
    # La catégorie apportée par le `hidden` porte le genre (405215, #990) : la
    # déduction se fait ici, où l'on sait si la ligne publiée est une équipe.
    if (
        not existing.gender
        and not existing.is_relay
        and not _RE_TEAM_EVENT.search(existing.event_name)
    ):
        existing.gender = gender_from_category(existing.category)


def _folded_identity(r: ScrapedResult) -> tuple[str, str]:
    """(nom, prénom) plié en minuscules et accents neutralisés, pour comparaison.

    Réutilise `strip_accents` afin qu'une divergence de seule casse ou de seul
    accent (« José » / « JOSE ») ne compte pas comme deux identités.
    """
    def fold(s: str) -> str:
        return strip_accents(s or "").strip().lower()

    return fold(r.athlete_name), fold(r.athlete_firstname)


def _identities_conflict(a: ScrapedResult, b: ScrapedResult) -> bool:
    """Vrai si `a` et `b` nomment deux athlètes **distincts**.

    Sert de garde à l'instrumentation de la collision de dossard du repli
    `Contest="0"` (issue #65, §13.19 du sondage) : sur une même clé de fusion,
    deux identités renseignées et différentes signalent que `_prefer` s'apprête
    à écraser une personne au profit d'une autre — le « signal à guetter » que le
    sondage réclame. « Renseignée » vaut dès qu'un champ (nom **ou** prénom) est
    présent : un patronyme seul (« JP ROUX » → prénom vide, cf.
    `split_athlete_name`) reste comparé, à dessein (voir la garde stricte infra).

    Rend **False** dès qu'un côté est anonyme (nom et prénom vides) : c'est le cas
    nominal d'une fusion d'enrichissement, où une liste sans patronyme complète
    une liste qui en porte un. Alerter là serait du bruit. La comparaison est
    tolérante à la casse et aux accents (cf. `_folded_identity`).

    Au-delà de la casse et des accents, une divergence de **tokenisation** entre
    deux listes (« Jean-Pierre » vs « Jean Pierre », ordre nom/prénom permuté par
    une expression `AfficherNom` différente) déclencherait l'alerte. Non observé
    sur le panel — les deux listes partagent la même cellule « nom » et le même
    `split_athlete_name` — et sans conséquence (on ne fait que loguer), une telle
    divergence mérite d'ailleurs d'être signalée. Garde volontairement stricte.
    """
    ida, idb = _folded_identity(a), _folded_identity(b)
    if not any(ida) or not any(idb):
        return False
    return ida != idb


# ── Fan-out par contest (issue #217) ─────────────────────────────────────────
#
# Sous-unité = **contest** de `config["contests"]`, indexé par contest_id
# numérique. Un contest peut être couvert par plusieurs listes RaceResult
# (fusion `(contest_label, bib)` déjà en place ci-dessous). Les listes `hidden`
# restent liées à leur contest et suivent son cache.
#
# `Contest="0"` (« toutes catégories ») est un cas particulier : il croise les
# contests et n'est **pas** cache-able en propre. Il est explicitement écarté du
# fan-out — les listes qui l'utilisent sont scrapées comme avant, sans clé de
# cache dédiée (une URL de contest "0" n'a pas de sens de « sous-unité »).

# `FanoutTrace` vient de `base` : contrat unique côté `import_service`
# (`import_dispatch.fanout_counters`, `import_dispatch.merge_cached_courses`).
from app.scrapers.base import FanoutTrace  # noqa: E402 — patron partagé #195


def _sub_source_url(event_id: str, contest_id: str) -> str:
    """URL canonique d'une sous-unité RaceResult (issue #217).

    Employée **simultanément** comme clé de cache TTL (`cache_probe` la reçoit
    telle quelle) et comme valeur de `ScrapedResult.source_url` — donc de
    `Course.source_url` en base. Utiliser deux formes distinctes ferait diverger
    la clé de cache de l'identité de la course scrapée.
    """
    return f"{_API_BASE}/{event_id}/results?contest={contest_id}"


def _is_contest_zero(contest_id: str) -> bool:
    """`Contest="0"` désigne « toutes catégories » — pas une sous-unité cache-able.

    Réservé : jamais énuméré comme heat, jamais soumis à `cache_probe`. Toute
    liste qui l'emploie est scrapée dans le pot commun de l'événement.
    """
    return str(contest_id).strip() == "0"


def scrape_event_all(url: str) -> list[ScrapedResult]:
    """Importe tous les participants d'une épreuve RaceResult.

    Balaie les listes publiées annoncées par la config et les **fusionne** : une
    liste « Individuel » et une liste « Relais » se complètent au lieu de
    s'écraser, et plusieurs listes couvrant un même contest convergent vers la
    même clé.

    Borne réseau : exactement `len(specs)` requêtes `list`, plus une `config` et
    une `results` — le contest étant explicite, il n'y a plus de balayage à
    l'aveugle. Mesuré : 4 requêtes `list` sur Rumilly (contre 15, dont 11 en 404,
    dans la version qui interrogeait la route héritée).

    Aucun fan-out, aucun cache par contest : c'est l'échappatoire CLI
    `--single-heat`. Chaque ligne porte néanmoins la sous-URL de son contest
    (#989), et une sous-URL `?contest=N` ne scrape que ce contest. Le fan-out
    par contest (issue #217) vit dans `scrape_event_fanout`. Ce chemin ne rend pas
    de trace : un contest en échec y fait échouer l'import (#1909).
    """
    results, trace = _run_pipeline(url, cache_probe=None, on_heat_start=None)
    if trace.failures:
        failed = ", ".join(f"{f['heat_slug']} ({f['reason']})" for f in trace.failures)
        raise ScraperError(f"Contests RaceResult en échec : {failed}")
    return results


def scrape_event_fanout(
    url: str,
    *,
    cache_probe: Callable[[str], bool] | None = None,
    on_heat_start: Callable[[str, str, int, int], None] | None = None,
) -> tuple[list[ScrapedResult], FanoutTrace]:
    """Scrape une épreuve RaceResult contest par contest — patron fan-out (#217).

    Chaque contest annoncé dans `config["contests"]` devient une sous-unité de
    cache. `cache_probe(sub_url)` est invoqué **avant** toute requête réseau
    pour ce contest : True → sous-unité sautée (comptée dans
    `trace.cached_urls`, pas de `on_heat_start`).

    `Contest="0"` (« toutes catégories ») est **exclu** du fan-out : ses listes
    sont scrapées sans clé de cache dédiée. Elles restent conservées dans la
    même fusion que les listes explicites (comportement historique de la voie
    de repli `_zero_groups_reliable`).

    Retour : `(results, trace)`. `trace.heats_imported` reste à 0 —
    `import_dispatch.fanout_counters` le dérive.
    """
    return _run_pipeline(url, cache_probe=cache_probe, on_heat_start=on_heat_start)


def _run_pipeline(
    url: str,
    *,
    cache_probe: Callable[[str], bool] | None,
    on_heat_start: Callable[[str, str, int, int], None] | None,
) -> tuple[list[ScrapedResult], FanoutTrace]:
    """Pipeline commun aux deux entrées `scrape_event_all` / `scrape_event_fanout`.

    Fait tout le travail « historique » (fetch config, fetch meta, fetch listes,
    fusion, enrichissement `hidden`) et en profite pour appliquer le fan-out par
    contest quand `cache_probe`/`on_heat_start` sont fournis.
    """
    trace = FanoutTrace()

    with http.client(timeout=30, headers=HEADERS) as client:
        event_id = _resolve_event_id(url, client)
        config = _fetch_config(event_id, client)
        key = str(config.get("key") or "")
        contests = config.get("contests") or {}
        known_contests = _normalized_contests(contests)
        meta_name, day, _city = _fetch_meta(event_id, client)
        event_name = meta_name or str(config.get("eventname") or "")

        specs = _iter_list_specs(config)

        # Fan-out par contest — énumération des sous-unités (issue #217).
        # `Contest="0"` est réservé : il traverse le pipeline mais ne compte
        # ni comme sous-unité énumérée ni comme cible de `cache_probe`.
        contests_specs: dict[str, list[tuple[str, str]]] = {}
        for listname, contest in specs:
            contests_specs.setdefault(contest, []).append((listname, contest))

        # Contests cache-ables (hors "0"), dans l'ordre d'apparition dans specs.
        ordered_contests: list[str] = []
        seen_contests: set[str] = set()
        for _n, c in specs:
            if not _is_contest_zero(c) and c not in seen_contests:
                seen_contests.add(c)
                ordered_contests.append(c)

        explicit_contests = set(ordered_contests)
        target = target_contest(url)
        if target:
            if target not in explicit_contests:
                raise MissingResultsError(
                    f"Épreuve RaceResult {event_id} : contest {target} absent des "
                    "listes publiées."
                )
            ordered_contests = [target]

        trace.heats_enumerated = len(ordered_contests)

        # Pré-filtre par cache_probe pour figer `total` à la seule liste des
        # contests réellement à scraper (miroir de klikego : la progression
        # notifiée ne saute pas d'indice sur un ré-import majoritairement caché).
        contests_to_scrape: list[str] = []
        cached_contests: set[str] = set()
        for contest in ordered_contests:
            sub_url = _sub_source_url(event_id, contest)
            if cache_probe is not None and cache_probe(sub_url):
                trace.heats_cached += 1
                trace.cached_urls.append(sub_url)
                cached_contests.add(contest)
                continue
            contests_to_scrape.append(contest)

        # Clé de fusion (libellé de contest, dossard) : deux contests peuvent
        # porter le même dossard — c'est précisément le cas que la qualification
        # par contest règle (issue #21).
        merged: dict[tuple[str, str], ScrapedResult] = {}
        # Cellules brutes (temps, nom, club) par clé, matière de
        # `_merge_masked` ; `name_by_key` retient la cellule de nom (rôle,
        # expression) d'une ligne publiée masquée par `_` (#1238, #1239).
        cells_by_key: dict[tuple[str, str], dict[str, list[str]]] = {}
        name_by_key: dict[tuple[str, str], tuple[str, str, str]] = {}

        def _collect(merge_key: tuple[str, str], row: list, roles: dict[str, int]) -> bool:
            """Range les cellules masquables de `row` ; vrai si l'une porte `_`."""
            cells = {
                "temps": _time_cell(row, roles),
                "nom": _name_cell(row, roles)[1],
                "club": _club_cell(row, roles),
            }
            by_field = cells_by_key.setdefault(merge_key, {c: [] for c in cells})
            for field, value in cells.items():
                if value:
                    by_field[field].append(value)
            return any("_" in v for v in cells.values())

        # Phase 1 : tout récupérer (mêmes requêtes, même ordre qu'avant) avant de
        # décider des libellés. La fiabilité du groupement `Contest="0"` est une
        # propriété de l'épreuve entière (cf. `_zero_groups_reliable`) : elle ne
        # peut pas être tranchée liste par liste.
        #
        # Fan-out (#217) — les listes d'un contest jugé frais par `cache_probe`
        # sont sautées ici : elles ne participent ni à la fusion ni au repli
        # `Contest="0"`. Les listes en `Contest="0"` traversent inchangées (pas
        # de clé de cache par sous-unité, cas réservé).
        #
        # Chaque contest à scraper est encapsulé dans un try/except : un contest
        # en échec (5xx isolé, payload corrompu…) alimente `trace.failures` et
        # n'emporte pas les autres. Contest="0" reste hors du filet — c'est le
        # cas historique, à ne pas rendre isolé pour ne pas transformer une perte
        # d'événement entier en fan-out silencieux.
        fetched: list[tuple[str, dict, list]] = []
        zero_labels: set[str] = set()

        # Regroupe les listes publiées par contest, ordre d'apparition préservé.
        listnames_by_contest: dict[str, list[str]] = {}
        for listname, contest in specs:
            listnames_by_contest.setdefault(contest, []).append(listname)

        # Notification `on_heat_start` : total = nombre de sous-unités à scraper
        # (pas d'énumérées). Sur un ré-import majoritairement caché, la
        # progression ne saute pas d'indice.
        total_to_scrape = len(contests_to_scrape)

        def _process_contest(contest: str) -> None:
            """Fetch des listes d'un contest, versées dans `fetched` toutes ou aucune (#1909)."""
            contest_lists: list[tuple[str, dict, list]] = []
            for listname in listnames_by_contest.get(contest, []):
                payload = _fetch_list(event_id, key, listname, contest, client)
                if payload is None:
                    continue
                if (
                    _is_contest_zero(contest)
                    and explicit_contests
                    and not _has_ranking(payload)
                ):
                    logger.info(
                        "RaceResult %s : liste Contest=0 %r écartée, ni temps "
                        "d'arrivée ni rang général (#977)",
                        event_id, listname,
                    )
                    continue
                groups = _iter_groups(
                    payload.get("data"), known_contests=known_contests
                )
                contest_lists.append((contest, payload, groups))
                if contest == "0":
                    zero_labels.update(cl for cl, _st, _sx, _lg in groups)
            fetched.extend(contest_lists)

        # Un contest incomplet n'enregistre rien (#1909) : ses lignes chronométrées
        # le diraient terminé, et `cache_probe` le sauterait 30 jours.
        failed_contests: set[str] = set()

        # 1a — Contests explicites à scraper, sous-unité par sous-unité.
        for index, contest in enumerate(contests_to_scrape, start=1):
            if on_heat_start is not None:
                notify_label = str(contests.get(contest) or "") or f"Contest {contest}"
                on_heat_start(contest, notify_label, index, total_to_scrape)
            try:
                _process_contest(contest)
            except Exception as exc:  # noqa: BLE001 — isolation par sous-unité
                logger.warning(
                    "RaceResult %s : contest %s en échec — %s",
                    event_id, contest, exc,
                )
                trace.failures.append({"heat_slug": contest, "reason": str(exc)})
                failed_contests.add(contest)

        # 1b — Contest="0" : hors fan-out, traversé sans isolation ni cache_probe.
        if "0" in listnames_by_contest:
            _process_contest("0")

        zero_reliable = _zero_groups_reliable(zero_labels, contests)
        id_by_label: dict[str, str] = {}
        for cid, contest_name in contests.items():
            id_by_label.setdefault(str(contest_name).strip().lower(), str(cid))

        # Phase 2 : qualifier et fusionner.
        for contest, payload, groups in fetched:
            roles, segments, extras = _map_columns(payload)
            name_col_expr = _name_expression(payload, roles)
            if _is_conditional_team_name_column(name_col_expr):
                logger.warning(
                    "RaceResult %s : colonne nom conditionnelle (%r) mêlant "
                    "équipes et individus — un nom d'équipe sans '&' peut être "
                    "découpé sans trace (angle mort #63)",
                    event_id, name_col_expr,
                )
            col_contest = _contest_column(payload)
            rows_without_contest = 0
            for contest_label, status_label, gender_label, rows in groups:
                # Le contest est **explicite** dans `TabConfig.Lists` (§3 du
                # sondage) : quand il est renseigné, il fait autorité et le
                # libellé de groupe n'est pas consulté. Ce libellé n'est en effet
                # pas fiable — mesuré sur 406211, où les clés de niveau 0 sont
                # `Finish` et `Run - Start`, des **sélecteurs de point de chrono**
                # qui écrasaient les 13 contests publiés en 2 `Course`.
                #
                # `Contest="0"` (« toutes catégories ») est le seul cas où le
                # contest n'est pas donné ; le groupement n'y est consulté que
                # s'il recoupe entièrement `contests`.
                #
                # On ne retombe **jamais** sur `listname` : c'est un nom interne
                # à pipe (`"03-Qualifs|Classement Qualifs"`), un séparateur
                # d'affichage et non une hiérarchie. Servant à la fois de
                # qualifiant de `Course` et de clé de fusion, il fabriquait une
                # `Course` fantôme *et* y dupliquait des participants déjà
                # importés sous leur vrai contest (issue #21 par la porte du
                # repli).
                #
                # Épreuve mixte (#977) : hors groupement corroboré, une ligne
                # `Contest="0"` rejoint son contest par sa cellule `CONTEST.NAME`.
                # Le repli sur le qualifiant vide n'y dédoublonnait rien : il
                # créait une `Course` au nom d'épreuve nu où chaque participant
                # d'un contest explicite était importé une seconde fois.
                if contest != "0":
                    group_contest: str | None = contest
                elif zero_reliable:
                    group_contest = id_by_label.get(contest_label.strip().lower(), "")
                elif explicit_contests:
                    group_contest = None
                else:
                    group_contest = ""
                for row in rows:
                    row_contest = group_contest
                    if row_contest is None:
                        value = (
                            _clean_cell(row[col_contest])
                            if col_contest is not None and col_contest < len(row)
                            else ""
                        )
                        row_contest = id_by_label.get(value.strip().lower(), "")
                        if not row_contest:
                            rows_without_contest += 1
                            continue
                    # Une ligne `Contest="0"` rattachée à un contest ciblé
                    # ailleurs ou jugé frais n'a rien à faire ici (#989).
                    if target and row_contest != target:
                        continue
                    if row_contest in cached_contests or row_contest in failed_contests:
                        continue
                    label = (
                        str(contests.get(row_contest) or "") or f"Contest {row_contest}"
                        if row_contest else ""
                    )
                    # Sous-URL du contest de la ligne, fan-out ou non : clé de
                    # cache TTL (#217) et `Course.source_url`. L'URL soumise,
                    # posée sur tous les contests, devenait la source passive de
                    # chacun (#989). Un contest sans liste explicite reste sur
                    # l'URL d'événement : il n'a pas de sous-unité propre.
                    if row_contest in explicit_contests:
                        row_source_url = _sub_source_url(event_id, row_contest)
                    else:
                        row_source_url = url
                    r = _build_result(
                        row, roles, segments, extras,
                        source_url=row_source_url,
                        event_name=event_name,
                        event_date=day,
                        contest_label=label,
                        status_label=status_label,
                        name_col_expr=name_col_expr,
                        gender_label=gender_label,
                    )
                    if not r.bib_number:
                        continue
                    merge_key = (label, r.bib_number)
                    if _collect(merge_key, row, roles):
                        role, raw_name = _name_cell(row, roles)
                        name_by_key[merge_key] = (raw_name, role, name_col_expr)
                    previous = merged.get(merge_key)
                    # §13.19 (issue #65) : sur le repli `Contest="0"` non
                    # corroboré, toutes les lignes partagent le qualifiant vide.
                    # Deux personnes distinctes au même dossard s'y écrasent alors
                    # sans trace via `_prefer`. On ne change pas l'arbitrage — le
                    # sondage établit que le compromis est le bon — mais on rend
                    # la collision **bruyante** : muette sur tout le panel réel,
                    # elle ne se déclenche que sur une forme non observée.
                    if previous is not None and _identities_conflict(r, previous):
                        logger.warning(
                            "RaceResult %s : dossard %s en collision sous le "
                            "qualifiant %r — deux identités distinctes "
                            "(%s %s / %s %s), une sera écrasée sans trace "
                            "(cf. #65 §13.19)",
                            event_id, r.bib_number, label or "(aucun)",
                            previous.athlete_name, previous.athlete_firstname,
                            r.athlete_name, r.athlete_firstname,
                        )
                    if previous is None:
                        merged[merge_key] = r
                    else:
                        kept, other = (r, previous) if _prefer(r, previous) else (previous, r)
                        _fill_missing_ranks(kept, other)
                        merged[merge_key] = kept
            if rows_without_contest:
                logger.warning(
                    "RaceResult %s : %d ligne(s) Contest=0 sans contest connu "
                    "ignorée(s), épreuve à contests explicites (#977)",
                    event_id, rows_without_contest,
                )

        # Phase 3 : enrichissement par les listes `hidden` (#60).
        # Les listes publiées font autorité pour `dossard → contest` : on indexe
        # les clés de fusion par dossard, puis on rattache chaque ligne `hidden`
        # par ce dossard. Le **libellé de contest** du groupe `hidden` n'est
        # jamais consulté — la jointure passe par le dossard, pas par lui, d'où
        # `contest_label=""`. Le **statut** de groupe (`Abandons`…), lui, est
        # transmis (§4.2 du design) : il qualifie la ligne dans `_build_result`,
        # ce qui vide le `total_time` d'un non-finisher. Sans cela, une durée
        # intermédiaire nue (verrou C : RaceResult n'appose son suffixe de rang
        # qu'aux finishers) serait promue `finisher` puis propagée à `_enrich`
        # comme un faux temps d'arrivée sur le publié.
        keys_by_bib: dict[str, list[tuple[str, str]]] = {}
        for merge_key in merged:
            keys_by_bib.setdefault(merge_key[1], []).append(merge_key)

        for listname, contest in _iter_hidden_list_specs(config):
            # Fan-out (#217) — les listes `hidden` restent liées à leur contest
            # et suivent son cache : un contest sauté par `cache_probe` voit
            # ses listes `hidden` sautées aussi. Cette symétrie est indispensable
            # à la cohérence de l'enrichissement : les `hidden` n'apportent que
            # si les publiées ont peuplé la fusion pour le même contest.
            if contest in cached_contests or contest in failed_contests:
                continue
            if target and contest != target and not _is_contest_zero(contest):
                continue
            try:
                payload = _fetch_list(event_id, key, listname, contest, client)
            except Exception as exc:  # noqa: BLE001 — même filet fan-out
                if not _is_contest_zero(contest):
                    logger.warning(
                        "RaceResult %s : liste hidden %r (contest %s) en échec — %s",
                        event_id, listname, contest, exc,
                    )
                    trace.failures.append({"heat_slug": contest, "reason": str(exc)})
                    failed_contests.add(contest)
                    continue
                raise
            if payload is None:
                continue
            roles, segments, extras = _map_columns(payload)
            name_col_expr = _name_expression(payload, roles)
            for _contest_label, status_label, _gender_label, rows in _iter_groups(
                payload.get("data"), known_contests=known_contests
            ):
                for row in rows:
                    # `source_url` d'un apport n'est jamais recopiée (`_enrich`).
                    contribution = _build_result(
                        row, roles, segments, extras,
                        source_url=url,
                        event_name=event_name,
                        event_date=day,
                        contest_label="",
                        status_label=status_label,
                        name_col_expr=name_col_expr,
                        infer_gender=False,
                    )
                    if not contribution.bib_number:
                        continue
                    merge_keys = keys_by_bib.get(contribution.bib_number)
                    if not merge_keys:
                        logger.debug(
                            "RaceResult %s : dossard hidden %s absent des listes "
                            "publiées, ignoré (jamais de participant fantôme, #60)",
                            event_id, contribution.bib_number,
                        )
                        continue
                    if len(merge_keys) > 1:
                        logger.warning(
                            "RaceResult %s : dossard %s ambigu (contests %s) — "
                            "enrichissement hidden ignoré, jointure non résoluble "
                            "(verrou #21, #60)",
                            event_id, contribution.bib_number, [c[0] for c in merge_keys],
                        )
                        continue
                    published = merged[merge_keys[0]]
                    # Le masque frappe aussi le nom, que la garde d'identité
                    # rejetterait : pour un enregistrement déjà masqué au publié,
                    # elle cède à une comparaison des noms bruts, `_` valant
                    # joker, et la ligne alimente le croisement des cellules.
                    mask_compatible = merge_keys[0] in name_by_key and _masked_names_compatible(
                        name_by_key[merge_keys[0]][0], _name_cell(row, roles)[1]
                    )
                    if mask_compatible:
                        _collect(merge_keys[0], row, roles)
                    elif _identities_conflict(contribution, published):
                        logger.warning(
                            "RaceResult %s : dossard %s — identité divergente "
                            "entre le hidden (%s %s) et le publié (%s %s) : "
                            "dossard réutilisé entre contests dont un seul est "
                            "publié, la garde d'ambiguïté ne le voit pas — "
                            "enrichissement refusé faute de jointure fiable "
                            "(cf. #60, symétrie avec la garde #65)",
                            event_id, contribution.bib_number,
                            contribution.athlete_name, contribution.athlete_firstname,
                            published.athlete_name, published.athlete_firstname,
                        )
                        continue
                    _enrich(published, contribution)

        for merge_key, cells in cells_by_key.items():
            r = merged[merge_key]
            time_cells = cells["temps"]
            if (
                not r.total_time
                and r.status == STATUS_FINISHER
                and any("_" in t for t in time_cells)
            ):
                finish_time = normalize_time(_merge_masked(time_cells))
                if _RE_NORMALIZED_DURATION.match(finish_time):
                    r.total_time = finish_time
            # Un nom masqué irréductible est vidé : `_anonymise_identities` lui
            # pose une identité synthétique plutôt qu'une fausse fiche (#1239).
            if "_" in r.athlete_name + r.athlete_firstname:
                name = _merge_masked(cells["nom"])
                _raw_name, role, name_col_expr = name_by_key.get(merge_key, ("", "", ""))
                r.athlete_name, r.athlete_firstname = (
                    _identity_from_cell(name, role, name_col_expr)
                    if name and role else ("", "")
                )
            # Un club identique dans plusieurs listes porte un vrai `_` : le
            # masque change de positions d'une liste à l'autre.
            clubs = cells["club"]
            if "_" in r.club and not (len(clubs) > 1 and len(set(clubs)) == 1):
                r.club = _merge_masked(clubs)

    # Fan-out : un événement dont **tous** les contests sont cachés (ou dont le
    # seul contenu à scraper l'est) renvoie légitimement une fusion vide — la
    # trace y témoigne du travail sauté. On n'échoue que si **rien** n'a été ni
    # scrapé ni caché : c'est l'ancien contrat de `scrape_event_all`.
    if not merged and not trace.cached_urls and not trace.failures:
        tried = ", ".join(name for name, _ in specs) or "aucune liste publiée"
        raise MissingResultsError(
            f"Épreuve RaceResult {event_id} : aucune liste exploitable "
            f"(listes essayées : {tried})."
        )
    results = [
        r for r in merged.values() if target_contest(r.source_url) not in failed_contests
    ]
    # Une ligne gardée sous l'URL d'événement mettrait l'événement entier en cache :
    # le contest en échec ne serait plus relu pendant 30 jours (#1909).
    if failed_contests and any(not target_contest(r.source_url) for r in results):
        reasons = "; ".join(f"{f['heat_slug']} : {f['reason']}" for f in trace.failures)
        raise ScraperError(f"Contests RaceResult en échec : {reasons}")
    _anonymise_identities(results, event_id=event_id)
    return results, trace


def _anonymise_identities(results: list[ScrapedResult], *, event_id: str) -> None:
    """Identité synthétique « Anonyme <événement>-<contest>-<dossard> » pour une
    ligne sans nom ou au nom masqué (patron #725, étendu par #897).

    Le contest entre dans la clé : deux contests peuvent porter le même dossard
    (#21). Il se lit sur la sous-URL que porte chaque ligne (#989). Appliquée
    après la fusion et l'enrichissement `hidden`, qui apparient sur le nom publié.
    """
    for r in results:
        scope = f"{event_id}-{target_contest(r.source_url) or '0'}"
        r.athlete_name, r.athlete_firstname = anonymous_identity(
            r.athlete_name, r.athlete_firstname, bib=r.bib_number, scope=scope
        )

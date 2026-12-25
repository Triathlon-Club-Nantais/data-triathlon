"""
Registre des providers de chronométrage.

Chaque provider est une instance implémentant `ScraperProtocol`. La détection se
fait en parcourant la liste `PROVIDERS` (plus de chaîne de `if/else`). Ajouter un
provider = créer son adapter et l'ajouter à la liste, à un seul endroit.

Provider inconnu → `get_provider` rend `None`, et `scrape_event_all` lève. Il n'y
a **pas** de sentinelle attrape-tout : elle n'existait que pour qu'une fonction
rende toujours un objet, et son slug `playwright` mentait — la dépendance a été
supprimée en #102. Un futur fallback générique se **valide en amont sur une liste
blanche de hosts** ; il ne s'accroche pas à ce point d'entrée, sans quoi il
rouvrirait le SSRF de #49 en captant précisément les hosts non reconnus
(verrouillé par `test_host_non_reconnu_ne_declenche_aucune_requete`).

La détection se fait sur le **host** de l'URL, jamais sur une sous-chaîne de
l'URL entière : un jeton en query suffisait à router n'importe quelle URL vers
un scraper, qui la requêtait telle quelle (SSRF, issue #49). La règle est dans
`_host_match`, appliquée par défaut via `HostMatchedProvider`.

NOTE — La classification du type d'épreuve est centralisée dans
`scrapers/classify.py` (seule source de vérité) ; les scrapers l'appellent
directement. Le mapping des splits, lui, reste propre à chaque provider.
"""
import logging
import re
from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse

from app.scrapers import (
    breizhchrono,
    chronoplace,
    chronoweb,
    competitor,
    klikego,
    nextrun,
    oktime,
    prolivesport,
    raceresult,
    runnerbreizh,
    sporthive,
    sportinnovation,
    t2area,
    timepulse,
    wiclax,
)
from app.scrapers.base import FanoutTrace, ScrapedResult, UnhandledUrlError

logger = logging.getLogger(__name__)


def _url_host(url: str) -> str:
    """Host de `url` en minuscules, chaîne vide si `urlparse` échoue.

    `hostname` et non `netloc` : sans lui, un port explicite
    (`my.raceresult.com:443`) ou des credentials feraient rater le match — et
    `hostname` est déjà en minuscules, il isole aussi le host réel d'une URL
    du type `https://timepulse.fr@169.254.169.254/`.

    Extraction seule — aucune règle de comparaison ici, elle reste dans
    `_host_match`. `urlparse` lève `ValueError` sur un host IPv6 malformé (ex.
    `https://[oops/x`) : **tout** accès au host passe par ce helper, y compris
    celui d'un provider dont la règle ne se réduit pas à `_host_match`
    (`T2AreaProvider`, égalité stricte). Une garde posée provider par provider
    laisse le maillon suivant lever, et `detect_provider` les parcourt tous.
    """
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _uses_breizhchrono_live_engine(url: str) -> bool:
    """Façade live, sauf la fiche coureur `coureur.jsp?ref=` qu'elle publie aussi
    et que seul le moteur classique sait lire (#1089)."""
    return _url_host(url) == breizhchrono.LIVE_HOST and "coureur.jsp" not in urlparse(url).path


def _host_match(url: str, hosts: tuple[str, ...]) -> bool:
    """Vrai si le host de `url` est l'un de `hosts`, ou un vrai sous-domaine.

    Le point compte : `endswith("timepulse.fr")` nu suivrait aussi
    `evil-timepulse.fr`. Ne **jamais** revenir à un test de sous-chaîne sur
    l'URL entière — c'était le SSRF de l'issue #49, le jeton suffisait en query.

    Une entrée dégradée reste un non-match, jamais une exception : c'est
    `_url_host` qui le garantit.
    """
    host = _url_host(url)
    return any(host == h or host.endswith(f".{h}") for h in hosts)


def _url_path(url: str) -> str:
    """Path de `url`, chaîne vide si `urlparse` échoue.

    Pendant de `_url_host` : un provider qui a besoin du path en plus du host
    (`WiclaxProvider`) passe par ce helper plutôt que par un `urlparse` direct,
    pour rester total lui aussi.
    """
    try:
        return urlparse(url).path or ""
    except ValueError:
        return ""


class ScraperProtocol(Protocol):
    """Contrat que tout provider doit respecter."""

    name: str
    #: Vrai si la source publie son rang **par groupe d'affichage** (le genre,
    #: souvent) et non pour l'épreuve entière. Opt-in, mesuré fournisseur par
    #: fournisseur : seuls ceux-là voient leurs doublons de rang renumérotés
    #: par temps (`import_passes._renumber_duplicate_ranks`, #785, #940).
    ranks_per_group: bool

    def matches(self, url: str) -> bool:
        """Vrai si ce provider sait traiter l'URL."""

    def scrape_event_all(self, url: str) -> list[ScrapedResult]:
        """Scrape tous les participants de l'épreuve (peut lever ValueError si non supporté).

        Un `FanoutProvider` rend en plus sa `FanoutTrace` : `(results, trace)`.
        """


class HostMatchedProvider:
    """Détection par host, comportement par défaut de tout provider.

    Un provider n'a plus qu'à déclarer `_HOSTS` : il n'y a pas de `matches` à
    écrire, donc pas de `in url` à réintroduire au prochain fournisseur ajouté.
    Un provider dont la condition ne se réduit pas à une liste de hosts
    (cf. `WiclaxProvider`) surcharge `matches` et compose sur `_host_match` —
    jamais sur une copie de la règle.
    """

    #: Hosts servis par ce provider. Allowlist explicite : détecter le moteur
    #: par le contenu obligerait à télécharger la page de toute URL inconnue
    #: avant de savoir la traiter.
    _HOSTS: tuple[str, ...] = ()

    ranks_per_group = False

    def matches(self, url: str) -> bool:
        return _host_match(url, self._HOSTS)


class FanoutProvider(HostMatchedProvider):
    """Provider à fan-out : détection par host, sous-unités scrapées une à une.

    Le patron #156/#195, écrit une fois. Un provider n'a plus qu'à déclarer son
    `_module` — qui expose `scrape_event_fanout` pour le chemin nominal et
    `scrape_event_all` pour l'échappatoire — et ses `_HOSTS`. Ce qui lui est
    propre se surcharge, comme avant : la règle de match composée de Wiclax, le
    parsing d'URL de Klikego, la sémantique `single_heat` de ChronoWeb.

    `scrape_event_all` rend `(results, trace)` : la trace peuple les 5
    compteurs de FR-008. Elle voyage par la **valeur de retour**, jamais par un
    attribut : les providers sont des singletons de process, et deux imports
    concurrents sur le même fournisseur se lisaient l'un l'autre la trace d'un
    `last_trace` partagé (#1016). C'est aussi ce type qui décide du dispatch :
    `isinstance(provider, FanoutProvider)` a remplacé un tuple de sept classes
    tenu à la main, qu'un huitième provider aurait pu ne jamais rejoindre.
    """

    #: Module du scraper (`scrape_event_fanout` + `scrape_event_all`).
    _module: Any = None

    def targets_single_heat(self, url: str) -> bool:
        """Vrai si l'URL cible déjà une sous-unité précise (#698).

        Défaut `False` : ces providers fan-out n'ont aucun sélecteur de
        sous-unité dans l'URL (Wiclax, OkTime, Sporthive, ChronoWeb,
        Chronoplace). Leur `single_heat=True` vaut « pas de
        fan-out », jamais « cibler cette sous-unité précise » : il rend
        **exactement le même volume** de participants que le fan-out, en
        perdant au passage la `source_url` par sous-unité, le cache TTL par
        sous-unité et la vraie `FanoutTrace` (gardée par Chronoplace, #1911). Le défaut est donc bien `False`
        pour eux — pré-cocher « import unique » y serait strictement moins bon
        pour zéro contrepartie (revue finale #698).

        Quatre la surchargent, parce que leur URL porte réellement le sélecteur
        que `single_heat=True` honore : Klikego (`?heat=`), BreizhChrono
        (segment de chemin ou `?heat=` côté live), ProLiveSport (`race=`) et
        RaceResult (`?contest=` des sous-URLs qu'il pose lui-même, #989).
        `GET /scrape/detect` s'en sert pour ne proposer « import unique » par
        défaut que sur une URL où ce chemin cible vraiment quelque chose.
        """
        return False

    def scrape_event_all(
        self, url: str,
        *,
        cache_probe: Callable[[str], bool] | None = None,
        on_heat_start: Callable[[str, str, int, int], None] | None = None,
        single_heat: bool = False,
    ) -> tuple[list[ScrapedResult], FanoutTrace]:
        """Fan-out par défaut ; `single_heat=True` court-circuite sans cache_probe."""
        if single_heat:
            # Échappatoire `--single-heat` : aucun fan-out, mais une trace
            # synthétique 1-heat pour maintenir l'invariant
            # `enumerated = imported + cached + len(failures)`.
            return self._module.scrape_event_all(url), FanoutTrace(heats_enumerated=1)
        return self._module.scrape_event_fanout(
            url, cache_probe=cache_probe, on_heat_start=on_heat_start,
        )


class ModuleProvider(HostMatchedProvider):
    """Provider sans particularité : détection par host, délégation au module.

    Cinq classes se réduisaient à ce squelette — `name`, `_HOSTS`, et un
    `scrape_event_all` qui appelle `<module>.scrape_event_all(url)`. Ajouter un
    chronométreur sans fan-out est désormais une ligne de `PROVIDERS`, pas une
    sixième recopie. Ce qui **n'entre pas** dans cette table reste une classe :
    le fan-out et sa trace, la double façade de Breizh Chrono, la règle de
    match composée de Wiclax, l'égalité stricte de T2Area.
    """

    def __init__(self, name: str, hosts: tuple[str, ...], module) -> None:
        self.name = name
        self._HOSTS = hosts
        self._module = module

    def scrape_event_all(self, url: str) -> list[ScrapedResult]:
        return self._module.scrape_event_all(url)


class KlikegoProvider(FanoutProvider):
    """Klikego — URL d'événement = tous les heats (fan-out, issue #156).

    Le paramètre `?heat=X` **éventuellement présent** dans l'URL est **ignoré**
    sur le chemin nominal. L'échappatoire pour cibler un heat unique est
    l'option CLI `rescrape-db --single-heat` (chemin `single_heat=True`).

    Le fan-out rend sa progression avec ses résultats (compteurs
    `heats_enumerated`, `heats_cached`, `heats_imported`, `failures`), que
    `import_service` verse au SSE `done`.
    """
    name = "klikego"
    _HOSTS = ("klikego.com",)

    _module = klikego

    def platform_identity(self, url: str) -> tuple[str, str]:
        """`(identifiant de plateforme, heat)` de l'URL, lu par la règle R (#289, #1047)."""
        event_id, heat, _slug, _name = self._parse_url(url)
        return event_id, heat

    @staticmethod
    def _parse_url(url: str) -> tuple[str, str, str, str]:
        """(event_id, heat_query, slug, event_name) — `heat_query` = ?heat= éventuel."""
        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        path_parts = [p for p in parsed.path.strip("/").split("/") if p]
        event_id = path_parts[-1] if path_parts else ""
        heat = params.get("heat", [""])[0]
        slug = path_parts[-2] if len(path_parts) >= 2 else ""
        event_name = slug.replace("-", " ").title() if slug else ""
        return event_id, heat, slug, event_name

    def canonical_url(self, url: str, *, single_heat: bool) -> str:
        """L'URL du heat demandé, sinon celle de l'événement, sans rien de la query saisie."""
        event_id, heat, slug, _name = self._parse_url(url)
        # Un heat est un identifiant : du texte libre partirait dans le journal public.
        if not re.fullmatch(r"[A-Za-z0-9._-]+", heat):
            heat = ""
        heat_url = klikego._heat_source_url(event_id, slug, heat)
        return heat_url if single_heat and heat else heat_url.partition("?")[0]

    def targets_single_heat(self, url: str) -> bool:
        """Vrai si l'URL porte déjà un `?heat=` non vide (#698)."""
        _, heat_query, _, _ = self._parse_url(url)
        return bool(heat_query)

    def scrape_event_all(
        self, url: str,
        *,
        cache_probe: Callable[[str], bool] | None = None,
        on_heat_start: Callable[[str, str, int, int], None] | None = None,
        on_detail_progress: Callable[[str, str, int, int, int, int], None] | None = None,
        single_heat: bool = False,
        max_participants: int | None = None,
    ) -> tuple[list[ScrapedResult], FanoutTrace]:
        """Fan-out par défaut ; `single_heat=True` cible le `?heat=X` de l'URL.

        `on_detail_progress` (#583) : seul Klikego a une phase C coûteuse par
        participant — c'est pourquoi ce paramètre n'existe que sur ce provider,
        et pas sur `FanoutProvider.scrape_event_all`. Il vaut sur **les deux**
        chemins depuis la revue finale de #698 : un heat unique de 250
        finishers est justement le cas où le flux SSE resterait muet le plus
        longtemps. Le heat visé étant seul, il est notifié en `1/1`, avec son
        jeton d'URL pour libellé — Klikego ne publie le libellé d'un heat que
        dans la page d'événement, que le chemin mono-heat ne charge pas.
        """
        event_id, heat_query, slug, event_name = self._parse_url(url)

        if single_heat:
            # Chemin échappatoire (--single-heat) : nécessite ?heat=X dans l'URL.
            # La validation CLI (validators) doit refuser une URL nue avant d'arriver ici.
            detail_progress = None
            if on_detail_progress is not None:
                def detail_progress(done: int, total: int) -> None:
                    on_detail_progress(heat_query, heat_query, 1, 1, done, total)
            results = klikego.scrape_event_all(
                event_id, heat_query, event_name, slug,
                on_detail_progress=detail_progress,
                max_participants=max_participants,
            )
            return results, FanoutTrace(heats_enumerated=1)

        # Chemin nominal (fan-out) : ?heat=X ignoré, on énumère tous les heats.
        return klikego.scrape_event_fanout(
            event_id, event_name, slug,
            cache_probe=cache_probe, on_heat_start=on_heat_start,
            on_detail_progress=on_detail_progress,
            max_participants=max_participants,
        )


class BreizhChronoProvider(FanoutProvider):
    """Breizh Chrono — mêmes deux façades que `HostMatchedProvider`, mais fan-out
    par heat (issue #707) : le moteur enchaîne autant de heats que Klikego (même
    back-office), sans jamais exposer de progression par heat ni de cache TTL par
    sous-unité. Le fan-out rend sa progression avec ses résultats, comme
    Klikego, que `import_service` verse au SSE `done`.

    Chaque façade a son propre couple contrat historique / fan-out instrumenté
    (`scrape_event_all`/`scrape_event_fanout`, `scrape_live_event_all`/
    `scrape_live_event_fanout`) : une URL qui **fixe déjà un heat** (chemin
    `/…/{heat}`, ou `?heat=` côté live/`coureur.jsp`) retombe sur le contrat
    historique — une seule sous-unité, pas de fan-out à instrumenter — avec une
    trace synthétique 1-heat, même patron que l'échappatoire `single_heat` des
    autres providers.
    """
    name = "breizhchrono"
    _HOSTS = ("breizhchrono.com",)

    def platform_identity(self, url: str) -> tuple[str, str]:
        """`(identifiant de plateforme, heat)` de l'URL, selon sa façade.

        Le **seul** dispatch de façade Breizh Chrono, partagé par le scraper et la
        règle R (#289) : trois copies avaient déjà divergé une fois (#432, #1047).
        """
        from app.scrapers.breizhchrono import _parse_bc_url, _parse_live_url

        if _uses_breizhchrono_live_engine(url):
            return _parse_live_url(url)
        event_id, heat, _slug = _parse_bc_url(url)
        return event_id, heat

    def targets_single_heat(self, url: str) -> bool:
        """Vrai si l'URL fixe déjà un heat — chemin classique ou `?heat=` live
        (#698). Même détection que `scrape_event_all`, sans effet de bord."""
        _, heat = self.platform_identity(url)
        return bool(heat)

    def scrape_event_all(
        self, url: str,
        *,
        cache_probe: Callable[[str], bool] | None = None,
        on_heat_start: Callable[[str, str, int, int], None] | None = None,
        single_heat: bool = False,
    ) -> tuple[list[ScrapedResult], FanoutTrace]:
        from app.scrapers.breizhchrono import (
            _parse_bc_url,
            scrape_event_fanout,
            scrape_live_event_all,
            scrape_live_event_fanout,
        )

        # live.breizhchrono.com = même plateforme Klikego (cf. #34), façade
        # différente : on route vers le moteur live plutôt que de rejeter.
        # Égalité stricte sur le host (`_url_host`), pas d'appartenance : un `in`
        # routait aussi `live.breizhchrono.com.attaquant.tld` (#432).
        if _uses_breizhchrono_live_engine(url):
            reference, heat = self.platform_identity(url)
            if not reference:
                raise UnhandledUrlError(
                    "URL live.breizhchrono.com sans paramètre 'reference' exploitable."
                )
            if heat or single_heat:
                return scrape_live_event_all(reference, heat), FanoutTrace(heats_enumerated=1)
            return scrape_live_event_fanout(
                reference, cache_probe=cache_probe, on_heat_start=on_heat_start,
            )

        event_id, heat, slug = _parse_bc_url(url)
        event_name = slug.replace("-", " ").title() if slug else ""
        if heat or single_heat:
            results = breizhchrono.scrape_event_all(event_id, heat, event_name, slug)
            return results, FanoutTrace(heats_enumerated=1)
        return scrape_event_fanout(
            event_id, event_name, slug, cache_probe=cache_probe, on_heat_start=on_heat_start,
        )


class WiclaxProvider(FanoutProvider):
    """Wiclax/G-Live — URL d'événement = tous les parcours (fan-out, issue #195).

    Sous-unité = **parcours** (attribut `p` du XML `.clax`). Le `.clax` étant
    partagé par tous les parcours, un seul GET couvre l'événement entier ;
    `cache_probe` ne peut donc pas économiser la requête, il économise la
    construction et la persistance des `ScrapedResult` du parcours frais.

    Le fan-out rend sa progression avec ses résultats (5 compteurs), que
    `import_service` verse au SSE `done` et dont il déduit `heats_imported`.

    `single_heat=True` renvoie ici l'**événement entier**, sans découpage par
    parcours : Wiclax n'expose pas de sélecteur d'URL ciblant un parcours
    particulier, l'échappatoire vaut donc « ne pas fan-outer » plutôt que
    « scraper un unique parcours ».
    """

    name = "wiclax"

    # Hosts servant un moteur G-Live. `chronowest.fr` et `altichrono.fr` (#1208) : WordPress + iframe
    # G-Live (issue #35).
    _HOSTS = ("wiclax-results.com", "chronosmetron.com", "chronowest.fr", "altichrono.fr")

    _module = wiclax

    def matches(self, url: str) -> bool:
        # `wiclax.com` est le site vitrine de l'éditeur : il n'est pas dans
        # `_HOSTS`, seuls ses chemins G-Live sont des pages de résultats. D'où
        # la composition sur `_host_match` — surtout pas une copie de la règle.
        # `_url_path` (et non un `urlparse` direct) : un host IPv6 malformé ne
        # doit pas faire lever `matches`, seulement produire un non-match.
        return super().matches(url) or (
            _host_match(url, ("wiclax.com",)) and "G-Live" in _url_path(url)
        )


class RaceResultProvider(FanoutProvider):
    """RaceResult — URL d'événement = tous les contests (fan-out, issue #217).

    Sous-unité = **contest** de `config["contests"]`. Le fan-out rend sa
    progression avec ses résultats (compteurs `heats_enumerated`,
    `heats_cached`, `heats_imported`, `failures`, `cached_urls`), que
    `import_service` verse au SSE `done`.

    `Contest="0"` (« toutes catégories ») est réservé et exclu du fan-out :
    ses listes sont scrapées comme dans le contrat historique. L'échappatoire
    `--single-heat` (chemin `single_heat=True`) court-circuite le fan-out et
    n'appelle **aucun** `cache_probe`. Une sous-URL `?contest=N` restreint l'un
    comme l'autre chemin à ce contest (#989).
    """

    name = "raceresult"

    # Trois façades d'un même produit RaceResult (issue #50), toutes servies
    # par la même API JSON publique.
    _HOSTS = ("raceresult.com", "espace-competition.com", "chronoconsult.fr")

    _module = raceresult
    #: `AUTORANK` publié par genre sur certaines épreuves (Embrunman, #785).
    ranks_per_group = True

    def targets_single_heat(self, url: str) -> bool:
        """Vrai sur une sous-URL `?contest=N` (N ≠ 0) : fan-out comme import
        unique n'y scrapent que ce contest (#989)."""
        return bool(raceresult.target_contest(url))


class SportinnovationProvider(FanoutProvider):
    """Sportinnovation — une URL d'événement rend toutes ses courses, chacune isolée (#1910)."""

    name = "sportinnovation"
    _HOSTS = ("sportinnovation.fr",)

    _module = sportinnovation

    def targets_single_heat(self, url: str) -> bool:
        """La forme de l'URL dit déjà la portée : aucun choix à proposer."""
        return True

    def scrape_event_all(
        self, url: str,
        *,
        cache_probe: Callable[[str], bool] | None = None,
        on_heat_start: Callable[[str, str, int, int], None] | None = None,
        single_heat: bool = False,
    ) -> tuple[list[ScrapedResult], FanoutTrace]:
        """`single_heat` est sans effet : la trace doit toujours dire les échecs."""
        return sportinnovation.scrape_event_fanout(url)


class ChronoplaceProvider(FanoutProvider):
    """Chronoplace — fan-out par épreuve (cache TTL par sous-unité, épique #195).

    Une URL pointe une épreuve, mais la page liste ses sœurs (onglets) : chaque
    onglet est une sous-unité, avec sa propre `source_url` canonique. Le
    fan-out rend sa progression avec ses résultats.
    """
    name = "chronoplace"
    _HOSTS = ("chronoplace.fr",)

    _module = chronoplace

    def scrape_event_all(
        self, url: str,
        *,
        cache_probe: Callable[[str], bool] | None = None,
        on_heat_start: Callable[[str, str, int, int], None] | None = None,
        single_heat: bool = False,
    ) -> tuple[list[ScrapedResult], FanoutTrace]:
        """Fan-out par défaut ; `single_heat=True` (#698) retombe sur le scrape
        historique, qui rend **toutes** les épreuves de l'événement, sans
        `cache_probe` ni `on_heat_start`. La trace est gardée : une épreuve en
        échec y figure (#1911). Chronoplace n'a pas de sélecteur de sous-unité dans l'URL : `targets_single_heat` reste le défaut
        `False` de `FanoutProvider`, comme Wiclax, RaceResult, OkTime,
        Sporthive et ChronoWeb — les 5 autres providers fan-out sans sélecteur
        d'URL (les noms plutôt qu'un compte : un compte se périme en silence au
        prochain provider, comme constaté en revue finale de #698).
        """
        if single_heat:
            return chronoplace.scrape_event_fanout(url)
        return chronoplace.scrape_event_fanout(
            url, cache_probe=cache_probe, on_heat_start=on_heat_start,
        )


class OkTimeProvider(FanoutProvider):
    """ok-time — un GET rend l'événement entier ; fan-out par **course** (#221).

    Un seul appel API rapporte toutes les courses de l'événement (comme
    Chronoweb) : le gain n'est pas la requête économisée, mais l'intégrité du
    cache TTL — chaque course reçoit sa propre `source_url` canonique
    `classement.ok-time.fr/<id>/race/<epreuveId>`, donc son propre TTL.

    Le fan-out rend sa progression avec ses résultats (compteurs
    `heats_enumerated`, `heats_cached`, `heats_imported`, `failures`), que
    `import_service` verse au SSE `done`.

    `single_heat=True` conserve l'entrée mono-course : il sert d'échappatoire
    (`rescrape-db --single-heat`) et aux tests unitaires du chemin historique.
    """

    name = "oktime"

    # `ok-time.fr` et ses sous-domaines : `classement.ok-time.fr` (la SPA de
    # classement) et l'apex (le site éditorial, qui sert l'API JSON). Allowlist
    # explicite, comme Wiclax et RaceResult. `_HOSTS` seul : `_host_match`
    # compare sur `hostname` — un port explicite ou des credentials ne font pas
    # rater le match — et exige un point avant le suffixe, sans quoi un host
    # sosie du type `evilok-time.fr` suivrait.
    _HOSTS = ("ok-time.fr",)

    _module = oktime


class SporthiveProvider(FanoutProvider):
    """Sporthive — URL d'événement = toutes les races (fan-out, issue #216).

    Une race est identifiée par son `race.id` snowflake (pas l'ordinal du path,
    trap n°1 du sondage). Le fan-out rend sa progression avec ses résultats
    (compteurs `heats_enumerated`, `heats_cached`, `heats_imported`,
    `failures`), que `import_service` verse au SSE `done`. `single_heat=True` n'a pas d'échappatoire par-race documentée
    ici : Sporthive n'a pas de `?heat=` dans l'URL, on retombe sur le contrat
    historique event-scoped de `scrape_event_all`.
    """
    name = "sporthive"

    # `sporthive.com` seul (issue #53) : `_host_match` accepte l'hôte exact
    # **et** tout vrai sous-domaine, donc cette entrée couvre à la fois
    # `results.sporthive.com` (la forme du Sheet) et l'apex, cible de la
    # redirection 307 — donc la forme qu'un membre copie depuis son navigateur.
    # L'hôte de l'API, `eventresults-api.speedhive.com`, n'est délibérément
    # **pas** listé : c'est celui que le scraper appelle, pas une page de
    # résultats à reconnaître.
    _HOSTS = ("sporthive.com",)

    _module = sporthive


class ChronoWebProvider(FanoutProvider):
    """Chronoweb — une URL désigne un événement, fan-out par race (issue #220).

    Une seule requête HTML rend l'événement entier ; l'énumération des races
    se fait en mémoire. Le gain du fan-out n'est **pas** la requête économisée
    mais l'intégrité du cache TTL, par race — voir `base.FanoutTrace`.

    L'échappatoire `--single-heat` n'a pas de sens ici (impossible de cibler
    une race à la source, la vue publie l'événement entier). Le mode nominal
    délègue à `scrape_event_fanout` ; sans `cache_probe` c'est équivalent à
    l'ancien `scrape_event_all`, sauf que `source_url` porte désormais le
    `&race=<race_id>` de la sous-unité.
    """

    name = "chronoweb"
    _HOSTS = ("chronoweb.com",)

    _module = chronoweb

    def scrape_event_all(
        self, url: str,
        *,
        cache_probe: Callable[[str], bool] | None = None,
        on_heat_start: Callable[[str, str, int, int], None] | None = None,
        single_heat: bool = False,
    ) -> tuple[list[ScrapedResult], FanoutTrace]:
        """Fan-out par race — l'échappatoire `single_heat` retombe sur le fan-out."""
        if single_heat:
            # Pas de vraie sémantique --single-heat côté source : on rend le
            # chemin non-fanout historique (multi-race, source_url par race).
            return chronoweb.scrape_event_all(url), FanoutTrace()
        return chronoweb.scrape_event_fanout(
            url, cache_probe=cache_probe, on_heat_start=on_heat_start,
        )


class ProLiveSportProvider(FanoutProvider):
    """ProLiveSport — URL d'événement = toutes ses courses (fan-out, issue #269).

    Le `&race=` de l'URL est **ignoré** sur le chemin nominal : le fan-out énumère
    `result/raceList/`. Chaque course reçoit sa `source_url` canonique, donc son
    propre TTL et sa propre `Course`.

    Le gain n'est pas d'abord les 17 courses jamais importées : c'est
    l'**intégrité**. `result/indiv/{eventId}/{race}/` ignore son filtre sur une
    partie des événements et rend l'événement entier, que le scraper mono-course
    versait tel quel dans une `Course` unique — ~4 000 participations aux rangs,
    temps et types d'épreuve faux, et l'événement stocké autant de fois qu'il
    avait de lignes dans le Sheet. Sans regroupement côté client, le fan-out
    **multiplierait** ce défaut au lieu de le corriger.

    `single_heat=True` retombe sur `scrape_event_all`, qui cible la course de
    l'URL — et la filtre, elle aussi.
    """

    name = "prolivesport"
    _HOSTS = ("prolivesport.fr",)

    _module = prolivesport

    def targets_single_heat(self, url: str) -> bool:
        """Vrai si l'URL porte déjà un jeton `race` non vide (#698).

        C'est exactement ce que lit `scrape_event_all` : `_parse_url` rend le
        `?race=` de la query ou le second segment de `/result/{eventId}/{race}`,
        puis `_resolve_race` le résout en code de course et le scrape **filtre**
        les lignes dessus. Jeton vide, `_resolve_race` retombe sur la première
        course de l'événement — un défaut, pas une cible choisie par l'utilisateur.

        `_parse_url` **lève** sur une URL de série (aucun `eventId` à en tirer).
        On rend `False` plutôt que de laisser `GET /scrape/detect` répondre 500 :
        la détection n'a pas à trancher ici ce que le scrape refusera de toute
        façon, avec son message à lui.
        """
        try:
            _, race = prolivesport._parse_url(url)
        except ValueError:
            return False
        return bool(race)


class T2AreaProvider:
    name = "t2area"
    ranks_per_group = False

    def matches(self, url: str) -> bool:
        # Allowlist **explicite** du seul host FFTRI : T2Area sert d'autres
        # fédérations sur d'autres sous-domaines, hors périmètre de #51. D'où
        # l'égalité stricte, et non `_host_match`, qui accepterait aussi les
        # sous-domaines de `fftri.t2area.com`.
        # `_url_host` (et non un `urlparse` direct) : dernier provider avant le
        # fallback, celui-ci est traversé par toute URL non reconnue — un host
        # IPv6 malformé y ferait lever `detect_provider`.
        return _url_host(url) == "fftri.t2area.com"

    def scrape_event_all(self, url: str) -> list[ScrapedResult]:
        return t2area.scrape_event_all(url)


# Ordre important : breizhchrono et wiclax avant klikego (conditions plus spécifiques).
PROVIDERS: list[ScraperProtocol] = [
    BreizhChronoProvider(),
    WiclaxProvider(),
    KlikegoProvider(),
    ModuleProvider("timepulse", ("timepulse.fr",), timepulse),
    ProLiveSportProvider(),
    SportinnovationProvider(),
    RaceResultProvider(),
    ChronoplaceProvider(),
    OkTimeProvider(),
    # `ironman.com` n'est qu'une vitrine : le moteur est Competitor/WTC, d'où le
    # nom du provider (issue #54). `competitor.com` couvre par sous-domaine la
    # façade réelle `labs-v2.competitor.com`, et les suivantes s'il y en a.
    ModuleProvider("competitor", ("ironman.com", "competitor.com"), competitor),
    ModuleProvider("runnerbreizh", ("runnerbreizh.fr",), runnerbreizh),
    SporthiveProvider(),
    ChronoWebProvider(),
    ModuleProvider("nextrun", ("nextrun.fr",), nextrun),
    T2AreaProvider(),
]

def provider_names() -> list[str]:
    """Noms des providers **ciblables**, dans l'ordre de détection.

    Source de vérité unique pour valider un `--provider` / `--only-provider` :
    dérivée de `PROVIDERS`, elle ne peut pas se désynchroniser au prochain
    provider ajouté.
    """
    return [provider.name for provider in PROVIDERS]


def detect_provider(url: str) -> str:
    """Slug du provider qui reconnaît l'URL, **chaîne vide** si aucun ne la
    reconnaît. Rendait `"playwright"` avant #102 — un slug qui désignait une
    dépendance disparue et un scraper qui n'a jamais existé."""
    provider = get_provider(url)
    return provider.name if provider else ""


def provider_named(name: str) -> ScraperProtocol | None:
    """L'instance de provider de ce nom, ou None."""
    return next((provider for provider in PROVIDERS if provider.name == name), None)


def ranks_per_group(name: str) -> bool:
    """Vrai si le provider de ce nom publie un rang par groupe (#940)."""
    provider = provider_named(name)
    return provider is not None and provider.ranks_per_group


def get_provider(url: str) -> ScraperProtocol | None:
    """Retourne l'instance de provider qui reconnaît l'URL, ou None.

    Distinct de `detect_provider` (qui rend le slug) : cette fonction expose
    l'instance elle-même, nécessaire à `import_service` pour choisir le chemin
    fan-out (`isinstance(provider, FanoutProvider)`).
    Une URL non reconnue → None.
    """
    for provider in PROVIDERS:
        if provider.matches(url):
            return provider
    return None


def is_supported(url: str) -> bool:
    """Vrai si un provider du registre reconnaît l'URL.

    Source de vérité unique du « supporté ou non », partagée par l'import de
    masse (`bulk_import_service`) et par l'API `/scrape/detect` — donc par le
    badge du front. Ce dernier portait sa propre liste, figée à six providers :
    toute URL Competitor, RaceResult ou Chronoplace s'affichait « Non supporté »
    alors que l'import fonctionnait (même piège de définition dupliquée que #76).
    """
    return get_provider(url) is not None


def scrape_event_all(url: str, **kwargs) -> tuple[list[ScrapedResult], FanoutTrace]:
    """Dispatch vers le provider matché : `(results, trace)` (#1016).

    `**kwargs` propage les options optionnelles (`cache_probe`, `on_heat_start`,
    `single_heat`) aux providers qui les acceptent — les autres, qui ne les
    connaissent pas dans leur signature, sont appelés sans kwargs, et reçoivent
    une trace synthétique 1-heat qui maintient l'invariant
    `enumerated = imported + cached + len(failures)`.
    """
    provider = get_provider(url)
    if provider is None:
        raise ValueError(f"Aucun provider ne reconnaît cette URL : {url}")
    logger.info("Import épreuve via %s : %s", provider.name, url)
    if isinstance(provider, FanoutProvider):
        return provider.scrape_event_all(url, **kwargs)
    return provider.scrape_event_all(url), FanoutTrace(heats_enumerated=1)

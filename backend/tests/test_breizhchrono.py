"""
Tests unitaires pour scrapers/breizhchrono.py (sans réseau).

Couvre le parsing d'URL (deux formats), l'extraction de la date d'épreuve
et l'import d'un heat via le moteur data block partagé (klikego_platform).
"""
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import ScraperError
from app.models.course import Course
from app.repositories import course_source_repository, user_repository
from app.scrapers import breizhchrono
from app.scrapers.breizhchrono import (
    _parse_bc_url,
    _parse_live_heats,
    _parse_live_slug,
    _parse_live_url,
)
from app.scrapers.klikego_platform import course_name, parse_live_index, parse_page_date
from app.services import admin_actions, course_rescrape_service, import_service

_EMPTY_PAGE = (Path(__file__).parent / "fixtures" / "klikego_datablock_last_page.html").read_text()


def test_parse_bc_url_standard():
    """Format /resultats-courses/{slug}-{event-id}/{heat}."""
    url = (
        "https://resultats.breizhchrono.com/resultats-courses/"
        "triathlon-de-la-cote-de-granit-rose-tregastel-2026-1295405190290-19/triathlon-m"
    )
    event_id, heat, slug = _parse_bc_url(url)
    assert event_id == "1295405190290-19"
    assert heat == "triathlon-m"
    assert slug == "triathlon-de-la-cote-de-granit-rose-tregastel-2026"


def test_parse_bc_url_no_heat():
    """Sans heat dans le chemin → heat vide."""
    url = (
        "https://resultats.breizhchrono.com/resultats-courses/"
        "triathlon-de-vannes-2025-1234567890123-7"
    )
    event_id, heat, slug = _parse_bc_url(url)
    assert event_id == "1234567890123-7"
    assert heat == ""
    assert slug == "triathlon-de-vannes-2025"


def test_parse_bc_url_coureur_jsp():
    """Format direct-bib coureur.jsp?ref=&heat=&dossard=."""
    url = (
        "https://resultats.breizhchrono.com/bc/resultats/coureur.jsp"
        "?ref=1295405190290-19&heat=triathlon-s&dossard=42"
    )
    event_id, heat, slug = _parse_bc_url(url)
    assert event_id == "1295405190290-19"
    assert heat == "triathlon-s"
    assert slug == ""


def test_parse_bc_date_iso():
    html = '<div><span class="tag">2026-06-07</span></div>'
    assert parse_page_date(html) == date(2026, 6, 7)


def test_parse_bc_date_absent():
    assert parse_page_date("<div>pas de date ici</div>") is None


def test_parse_bc_date_fr_format():
    """Le front live affiche la date au format FR (DD/MM/YYYY)."""
    assert parse_page_date('<span class="event-date">12/09/2025</span>') == date(2025, 9, 12)


def test_parse_bc_date_iso_prime_sur_fr():
    """Si les deux formats sont présents, l'ISO (plus spécifique) l'emporte."""
    html = "<span>2025-09-12</span><span>01/01/2000</span>"
    assert parse_page_date(html) == date(2025, 9, 12)


def test_breizhchrono_delegates_to_klikego_platform():
    """Breizh Chrono ne duplique pas la logique de liste :
    _import_one_heat délègue au moteur partagé klikego_platform.build_heat_results.
    Garantit que les statuts DNF/DNS/DSQ sont couverts via le data block.
    """
    import inspect

    from app.scrapers import klikego_platform

    src = inspect.getsource(breizhchrono._import_one_heat)
    assert "build_heat_results" in src
    assert callable(klikego_platform.build_heat_results)


def test_bc_import_one_heat_returns_dnf(monkeypatch):
    """_import_one_heat retourne les DNF/DNS via le data block (moteur partagé)."""
    from pathlib import Path
    page0 = (Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html").read_text()

    class FakeResp:
        def __init__(self, t, code=200): self.text, self.status_code = t, code

    class FakeClient:
        def get(self, url):
            if "course-result.jsp" in url and "inter=&page=0" in url:
                return FakeResp(page0)
            return FakeResp(_EMPTY_PAGE)

    results = breizhchrono._import_one_heat(
        "1488071608761-572", "triathlon-s-light", "Triathlon S LIGHT",
        "Triathlon Audencia La Baule 2024", "triathlon-audencia-la-baule-2024",
        date(2024, 9, 28), FakeClient(),
    )
    assert len(results) == 50
    assert any(r.status == "DNF" for r in results)
    assert all(r.provider == "breizhchrono" for r in results)
    assert all(r.is_relay is False for r in results)  # heat non-relais


def test_bc_import_one_heat_raises_when_heat_page_fails():
    """#943 : une page heat en 503 persistant lève, au lieu de rendre un heat
    sans aucun split inter."""
    class FakeResp:
        def __init__(self, t, code=200): self.text, self.status_code = t, code

    class FakeClient:
        def get(self, url):
            return FakeResp("", 503)

    with pytest.raises(ScraperError):
        breizhchrono._import_one_heat(
            "1488071608761-572", "triathlon-s-light", "Triathlon S LIGHT",
            "Triathlon Audencia La Baule 2024", "triathlon-audencia-la-baule-2024",
            date(2024, 9, 28), FakeClient(),
        )


def test_fetch_all_heats_suit_la_redirection_302():
    """La racine d'événement répond 302 vers un heat (#296).

    `_fetch_all_heats` ne doit pas se contenter du suivi implicite
    (`follow_redirects=True` du client par défaut) : elle lit le 302
    explicitement, refait un GET sur sa cible (`location`), et découvre les
    heats dans le corps de CETTE page — qui embarque la même nav inter-heats
    que la racine aurait portée. Reproduit la mesure faite sur Mesquer 2026.
    """
    heat_page = """
    <html><body>
      <a href="/resultats-courses/tri-mesquer-42/swim-run-m-duo">Swim Run M Duo</a>
      <a href="/resultats-courses/tri-mesquer-42/swim-run-s-indiv">Swim Run S Indiv</a>
      <a href="/resultats-courses/tri-mesquer-42/swim-run-s-duo">Swim Run S Duo</a>
      <a href="/resultats-courses/tri-mesquer-42/swim-run-m-duo/export">export</a>
    </body></html>
    """

    class _RedirectResp:
        status_code = 302
        is_redirect = True
        headers = {"location": "/resultats-courses/tri-mesquer-42/swim-run-m-duo"}
        text = ""

    class _HeatResp:
        status_code = 200
        is_redirect = False
        headers: dict = {}
        text = heat_page

    demandes: list[tuple[str, bool]] = []

    class _Client:
        def get(self, url, follow_redirects=True):
            demandes.append((url, follow_redirects))
            if follow_redirects is False:
                return _RedirectResp()
            return _HeatResp()

    heats = breizhchrono._fetch_all_heats("tri-mesquer-42", _Client())

    assert demandes[0] == (
        "https://resultats.breizhchrono.com/resultats-courses/tri-mesquer-42",
        False,
    )
    assert demandes[1][0] == (
        "https://resultats.breizhchrono.com/resultats-courses/"
        "tri-mesquer-42/swim-run-m-duo"
    )
    assert heats == [
        ("swim-run-m-duo", "Swim Run M Duo"),
        ("swim-run-s-indiv", "Swim Run S Indiv"),
        ("swim-run-s-duo", "Swim Run S Duo"),
    ]


def test_fetch_all_heats_redirection_vers_ip_interne_refusee(monkeypatch):
    """Le suivi explicite du 302 ne doit pas contourner le garde SSRF (#101).

    Traiter la redirection comme un signal plutôt que la suivre en silence ne
    doit pas rouvrir la voie fermée par #101 : la cible reste vérifiée par le
    même garde que n'importe quel autre appel — un client réel (transport
    `MockTransport`), pas un FakeClient, pour engager le vrai `_GuardTransport`.
    """
    from app.core import http
    from app.core.exceptions import BlockedTargetError

    monkeypatch.setattr(http, "_resolve", lambda host, port: ["93.184.216.34"])

    vues: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        vues.append(str(request.url))
        if request.url.path == "/resultats-courses/evt-1":
            return httpx.Response(
                302, headers={"Location": "http://169.254.169.254/interne"}
            )
        return httpx.Response(200, text="ne doit jamais être atteint")

    with http.client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(BlockedTargetError):
            breizhchrono._fetch_all_heats("evt-1", client)

    # La cible interne n'a jamais été jointe : le refus part AVANT la requête.
    assert vues == ["https://resultats.breizhchrono.com/resultats-courses/evt-1"]


def test_fetch_all_heats_sans_redirection_reste_couvert():
    """Repli : si la racine répond 200 directement, le parsing d'origine tient."""

    class _Resp:
        status_code = 200
        is_redirect = False
        headers: dict = {}
        text = (
            '<a href="/resultats-courses/evt-1/triathlon-m">Triathlon M</a>'
        )

    class _Client:
        def get(self, url, follow_redirects=True):
            return _Resp()

    heats = breizhchrono._fetch_all_heats("evt-1", _Client())
    assert heats == [("triathlon-m", "Triathlon M")]


class _DownRootClient:
    """`failure` sur `down_url` (statut HTTP ou exception), page vide ailleurs."""

    def __init__(self, down_url, failure):
        self.down_url, self.failure = down_url, failure

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, follow_redirects=True):
        request = httpx.Request("GET", url)
        if url != self.down_url:
            return httpx.Response(200, text=_EMPTY_PAGE, request=request)
        if isinstance(self.failure, Exception):
            raise self.failure
        return httpx.Response(self.failure, request=request)


_ROOT_FAILURES = pytest.mark.parametrize(
    ("failure", "expected"),
    [(503, ScraperError), (404, ScraperError), (httpx.ConnectError("down"), httpx.ConnectError)],
    ids=["503", "404", "network"],
)


@_ROOT_FAILURES
@pytest.mark.parametrize("scrape", [
    lambda: breizhchrono.scrape_event_fanout("42", "Tri", "tri"),
    lambda: breizhchrono.scrape_event_all("42", "", "Tri", "tri"),
], ids=["fanout", "all"])
def test_an_unavailable_event_root_fails_the_import(monkeypatch, scrape, failure, expected):
    """#1920 : le repli sur un heat vide rendait une épreuve partielle en succès."""
    root = f"{breizhchrono.BASE}/resultats-courses/tri-42"
    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: _DownRootClient(root, failure))

    with pytest.raises(expected):
        scrape()


@_ROOT_FAILURES
@pytest.mark.parametrize("scrape", [
    lambda: breizhchrono.scrape_live_event_fanout("42"),
    lambda: breizhchrono.scrape_live_event_all("42", "heat-a"),
], ids=["fanout", "single-heat"])
def test_an_unavailable_live_heat_list_fails_the_import(monkeypatch, scrape, failure, expected):
    root = f"{breizhchrono.LIVE_BASE}/external/live5/classements.jsp?reference=42"
    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: _DownRootClient(root, failure))

    with pytest.raises(expected):
        scrape()


def test_fetch_all_heats_retries_a_transient_root_error():
    class _Client:
        calls = 0

        def get(self, url, follow_redirects=True):
            self.calls += 1
            request = httpx.Request("GET", url)
            if self.calls == 1:
                return httpx.Response(503, request=request)
            return httpx.Response(
                200, text='<a href="/resultats-courses/evt-1/triathlon-m">Triathlon M</a>', request=request,
            )

    assert breizhchrono._fetch_all_heats("evt-1", _Client()) == [("triathlon-m", "Triathlon M")]


def test_fetch_all_heats_exclut_le_classement_durable():
    """Un heat `classement-durable---...` reclasse le MÊME peloton par empreinte
    carbone : ce n'est pas un heat sportif distinct (#703). Non filtré, il
    s'importait comme une épreuve à part entière avec des « finishers »
    fantômes — double comptage des athlètes de la vraie épreuve triathlon
    (mesuré à Trégastel 2026 : 352 finishers fantômes, épreuve id 840).
    """

    class _Resp:
        status_code = 200
        is_redirect = False
        headers: dict = {}
        text = (
            '<a href="/resultats-courses/evt-1/triathlon-m">Triathlon M</a>'
            '<a href="/resultats-courses/evt-1/classement-durable---triathlon">'
            "Classement durable - Triathlon</a>"
        )

    class _Client:
        def get(self, url, follow_redirects=True):
            return _Resp()

    heats = breizhchrono._fetch_all_heats("evt-1", _Client())
    assert heats == [("triathlon-m", "Triathlon M")]


def test_fetch_all_heats_exclut_les_classements_generaux_et_challenges():
    """Autres heats non-sportifs connus sur cette plateforme : le classement
    général toutes épreuves confondues, et les challenges par équipe/club.
    Mêmes pelotons re-classés selon un autre critère, jamais un heat sportif.
    """

    class _Resp:
        status_code = 200
        is_redirect = False
        headers: dict = {}
        text = (
            '<a href="/resultats-courses/evt-1/triathlon-m">Triathlon M</a>'
            '<a href="/resultats-courses/evt-1/classement-general">Classement général</a>'
            '<a href="/resultats-courses/evt-1/challenge-entreprises">Challenge Entreprises</a>'
            '<a href="/resultats-courses/evt-1/general-jeunes">Général Jeunes</a>'
        )

    class _Client:
        def get(self, url, follow_redirects=True):
            return _Resp()

    heats = breizhchrono._fetch_all_heats("evt-1", _Client())
    assert heats == [("triathlon-m", "Triathlon M")]


# --------------------------------------------------------------------------- #
# _detect_relay — libellé et slug (#295)
# --------------------------------------------------------------------------- #


def test_detect_relay_on_a_duo_heat_without_label():
    """Heat ciblé directement : pas de libellé, le slug seul porte le signal.

    `swim-run-m-duo` (Mesquer 2026) sortait `is_relay=False` faute de connaître
    « duo », et un duo compté individuel mélange équipes et solos au classement.
    """
    assert breizhchrono._detect_relay("", "swim-run-m-duo") is True


def test_detect_relay_on_a_duo_label():
    """Le libellé affiché suffit quand il porte le format (« Swim Run M Duo »)."""
    assert breizhchrono._detect_relay("Swim Run M Duo", "swim-run-m") is True


def test_detect_relay_keeps_individual_heats_solo():
    """Un heat individuel reste solo, quel que soit le côté d'où on le regarde."""
    assert breizhchrono._detect_relay("Swim Run S Indiv", "swim-run-s-indiv") is False
    assert breizhchrono._detect_relay("", "swimrun-court-solo") is False


def test_detect_relay_still_reads_the_truncated_relay_slug():
    """Non-régression : un slug relais tronqué à « --- » reste détecté.

    Sur Breizh Chrono, le slug d'un heat relais dont le libellé manque se
    termine par « --- » ; ce signal-là ne passe par aucun mot.
    """
    assert breizhchrono._detect_relay("", "triathlon-m---") is True


# --------------------------------------------------------------------------- #
# Front live.breizhchrono.com (moteur Klikego, façade différente) — issue #34
# --------------------------------------------------------------------------- #

_LIVE_CLASSEMENTS = (
    Path(__file__).parent / "fixtures" / "breizhchrono_live_classements.html"
).read_text()

_LIVE_INDEX = (
    Path(__file__).parent / "fixtures" / "breizhchrono_live_index.html"
).read_text()


def test_parse_live_url_avec_heat():
    url = (
        "https://live.breizhchrono.com/external/live5/classements.jsp"
        "?version=new&reference=1488071608761-688&heat=triathlon-distance-olympique"
    )
    reference, heat = _parse_live_url(url)
    assert reference == "1488071608761-688"
    assert heat == "triathlon-distance-olympique"


def test_parse_live_url_sans_heat():
    """index.jsp?reference= → reference seule, heat vide (import de toute l'épreuve)."""
    url = "https://live.breizhchrono.com/external/live5/index.jsp?reference=1488071608761-688"
    reference, heat = _parse_live_url(url)
    assert reference == "1488071608761-688"
    assert heat == ""


def test_parse_live_heats_dedoublonne():
    """Les heats sont les liens classements.jsp?...&heat= ; les doublons sautent."""
    heats = _parse_live_heats(_LIVE_CLASSEMENTS)
    slugs = [s for s, _ in heats]
    assert slugs == [
        "triathlon-distance-olympique",
        "swimrun-court-solo",
        "triathlon-distance-olympique---relais",
        "trail-11-km",
    ]
    # Le libellé permet la détection de relais en aval.
    labels = dict(heats)
    assert "Relais" in labels["triathlon-distance-olympique---relais"]


def test_parse_live_slug():
    """Le slug se lit dans le lien d'export de classements.jsp."""
    assert _parse_live_slug(_LIVE_CLASSEMENTS) == "triathlon-swimrun-dinard-cote-demeraude-2025"


def test_classements_ne_porte_aucune_date():
    """Garde-fou : classements.jsp n'expose PAS de date (c'est index.jsp qui l'a).

    Une date fictive dans la fixture avait masqué le bug « courses sans date ».
    """
    assert parse_page_date(_LIVE_CLASSEMENTS) is None


def test_parse_live_index_nom_et_dates_par_heat():
    """index.jsp donne le vrai nom d'épreuve (accentué) et une date PAR heat."""
    event_name, dates = parse_live_index(_LIVE_INDEX)
    assert event_name == "Triathlon SwimRun Dinard Côte d'Emeraude"
    # Les heats d'une même épreuve peuvent tomber des jours différents.
    assert dates["trail 11 km"] == date(2025, 9, 12)
    assert dates["triathlon distance olympique"] == date(2025, 9, 14)
    assert dates["swimrun court solo"] == date(2025, 9, 14)


def test_parse_live_index_vide():
    """HTML inexploitable → pas de nom, pas de dates (aucune exception)."""
    assert parse_live_index("<html></html>") == ("", {})


def test_bc_utilise_le_course_name_partage_avec_klikego():
    """`course_name` vit désormais dans `klikego_platform` (partagée avec Klikego,
    #308) : Breizh Chrono ne porte plus sa propre implémentation. Les cas de
    composition eux-mêmes sont couverts par test_klikego.py.

    La composition se fait sur le résultat de `build_heat_results`
    (`r.event_name`), jamais avant (#701) : sinon `parse_event_name` — appelé à
    l'intérieur de `build_heat_results` pour ne garder que le nom nu de
    l'épreuve — retire le libellé qu'on vient d'y ajouter."""
    import inspect

    src = inspect.getsource(breizhchrono._import_one_heat)
    assert "course_name(r.event_name, heat_label)" in src
    assert (
        course_name("Triathlon SwimRun Dinard Côte d'Emeraude", "Trail 11 KM")
        == "Triathlon SwimRun Dinard Côte d'Emeraude - Trail 11 KM"
    )


def test_live_import_one_heat_route_sur_lhote_live(monkeypatch):
    """_import_one_heat(base=LIVE_BASE, event_type=…) décode course-result.jsp
    sur l'hôte live et honore le type d'épreuve fourni (classification heat-seul).
    """
    page0 = (
        Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html"
    ).read_text()

    calls = {"urls": []}

    class FakeResp:
        def __init__(self, t, code=200):
            self.text, self.status_code = t, code

    class FakeClient:
        def get(self, url):
            calls["urls"].append(url)
            if "course-result.jsp" in url and "inter=&page=0" in url:
                return FakeResp(page0)
            return FakeResp(_EMPTY_PAGE)

    results = breizhchrono._import_one_heat(
        "1488071608761-688", "triathlon-distance-olympique", "Triathlon Distance Olympique",
        "Triathlon Swimrun Dinard Cote Demeraude 2025",
        "triathlon-swimrun-dinard-cote-demeraude-2025",
        date(2025, 9, 12), FakeClient(),
        base=breizhchrono.LIVE_BASE,
        source_url="https://live.breizhchrono.com/external/live5/classements.jsp"
        "?version=new&reference=1488071608761-688&heat=triathlon-distance-olympique",
        event_type="triathlon-m",
    )
    assert len(results) == 50
    # Le décodage a bien tapé l'hôte live (course-result.jsp sur live.breizhchrono.com).
    assert any(
        "live.breizhchrono.com/bc/resultats/course-result.jsp" in u
        for u in calls["urls"]
    )
    # Le type fourni prime (le slug « swimrun » n'a PAS pollué la classification).
    assert all(r.event_type == "triathlon-m" for r in results)
    assert all(r.provider == "breizhchrono" for r in results)


def test_registry_route_live_vers_moteur_klikego(monkeypatch):
    """L'URL live.breizhchrono.com n'est plus rejetée : sans heat, elle route
    vers le fan-out live instrumenté (#707) avec `reference` extraite de l'URL."""
    from app.scrapers import registry
    from app.scrapers.base import FanoutTrace

    captured = {}

    def fake_live_fanout(reference, *, cache_probe=None, on_heat_start=None):
        captured["reference"] = reference
        return ["sentinel"], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(breizhchrono, "scrape_live_event_fanout", fake_live_fanout)

    url = (
        "https://live.breizhchrono.com/external/live5/index.jsp"
        "?reference=1488071608761-688"
    )
    assert registry.detect_provider(url) == "breizhchrono"
    out, _trace = registry.scrape_event_all(url)
    assert out == ["sentinel"]
    assert captured == {"reference": "1488071608761-688"}


def test_registry_route_live_insensible_casse(monkeypatch):
    """Un hôte en majuscules (URL copiée/collée) route quand même vers le live."""
    from app.scrapers import registry
    from app.scrapers.base import FanoutTrace

    captured = {}

    def fake_live_fanout(reference, *, cache_probe=None, on_heat_start=None):
        captured["reference"] = reference
        return ["sentinel"], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(breizhchrono, "scrape_live_event_fanout", fake_live_fanout)

    url = "https://LIVE.BreizhChrono.com/external/live5/index.jsp?reference=42-7"
    assert registry.scrape_event_all(url)[0] == ["sentinel"]
    assert captured["reference"] == "42-7"


def test_registry_ne_route_pas_un_host_prefixe_vers_le_live(monkeypatch):
    """`live.breizhchrono.com.evil.tld` satisfaisait le `in` du dispatch (#432).

    L'égalité stricte sur le host le renvoie à la façade classique, donc à
    aucune requête vers un hôte contrôlé par un tiers via le moteur live.
    """
    from app.scrapers.registry import BreizhChronoProvider

    def refuse_live(*a, **kw):
        raise AssertionError("routé vers le moteur live sur un host usurpé")

    monkeypatch.setattr(breizhchrono, "scrape_live_event_all", refuse_live)
    monkeypatch.setattr(breizhchrono, "scrape_event_all", lambda *a, **kw: ["classique"])

    url = (
        "https://live.breizhchrono.com.evil.tld/external/live5/index.jsp"
        "?reference=1488071608761-688"
    )
    assert BreizhChronoProvider().scrape_event_all(url)[0] == ["classique"]


def test_live_mode_heat_unique_conserve_le_libelle_pour_le_relais(monkeypatch):
    """En mode heat unique, le libellé est récupéré depuis classements.jsp afin
    que la détection de relais fonctionne pour un slug live « ...---relais »."""
    page0 = (
        Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html"
    ).read_text()

    class FakeResp:
        def __init__(self, t, code=200):
            self.text, self.status_code = t, code

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            if "course-result.jsp" in url and "inter=&page=0" in url:
                return FakeResp(page0)
            if "course-result.jsp" in url:
                return FakeResp(_EMPTY_PAGE)
            # Page racine classements.jsp (sans heat=) → liste des heats + libellés.
            if "classements.jsp" in url and "heat=" not in url:
                return FakeResp(_LIVE_CLASSEMENTS)
            return FakeResp(_EMPTY_PAGE)

    monkeypatch.setattr(breizhchrono.httpx, "Client", lambda *a, **k: FakeClient())

    results = breizhchrono.scrape_live_event_all(
        "1488071608761-688", "triathlon-distance-olympique---relais"
    )
    assert len(results) == 50
    # Le libellé « ... - Relais » du root a bien été récupéré → is_relay propagé.
    assert all(r.is_relay is True for r in results)


class _FakeLiveClient:
    """Client live factice : sert classements.jsp, index.jsp et le data block."""

    def __init__(self):
        self.page0 = (
            Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html"
        ).read_text()

    class _Resp:
        def __init__(self, t, code=200):
            self.text, self.status_code = t, code

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url):
        if "course-result.jsp" in url and "inter=&page=0" in url:
            return self._Resp(self.page0)
        if "index.jsp" in url:
            return self._Resp(_LIVE_INDEX)
        if "classements.jsp" in url and "heat=" not in url:
            return self._Resp(_LIVE_CLASSEMENTS)
        return self._Resp(_EMPTY_PAGE)


def test_live_chaque_heat_a_son_nom_et_sa_date(monkeypatch):
    """Régression : les heats d'une épreuve live ne partagent plus un nom unique
    ni une date absente.

    Avant : les 4 heats sortaient tous nommés « Triathlon Swimrun Dinard Cote
    Demeraude 2025 » avec event_date=None → le Trail s'affichait sous un nom de
    triathlon, et les heats de même type fusionnaient sur l'identité de course.
    """
    monkeypatch.setattr(breizhchrono.httpx, "Client", lambda *a, **k: _FakeLiveClient())

    results = breizhchrono.scrape_live_event_all("1488071608761-688")

    by_name = {r.event_name: r for r in results}
    assert set(by_name) == {
        "Triathlon SwimRun Dinard Côte d'Emeraude - Triathlon Distance Olympique",
        "Triathlon SwimRun Dinard Côte d'Emeraude - Swimrun Court Solo",
        "Triathlon SwimRun Dinard Côte d'Emeraude - Triathlon Distance Olympique - Relais",
        "Triathlon SwimRun Dinard Côte d'Emeraude - Trail 11 KM",
    }
    # Date propre à chaque heat (le trail court la veille des triathlons).
    trail = by_name["Triathlon SwimRun Dinard Côte d'Emeraude - Trail 11 KM"]
    olympique = by_name[
        "Triathlon SwimRun Dinard Côte d'Emeraude - Triathlon Distance Olympique"
    ]
    assert trail.event_date == date(2025, 9, 12)
    assert olympique.event_date == date(2025, 9, 14)
    # Le type reste classé sur le heat seul.
    assert trail.event_type == "trail"
    assert olympique.event_type == "triathlon-m"


def test_bc_classique_nomme_chaque_heat():
    """Même correctif côté resultats.breizhchrono.com : un heat = une course nommée."""
    results = breizhchrono._import_one_heat(
        "1488071608761-688", "trail-11-km", "Trail 11 KM",
        "Triathlon Swimrun Dinard Cote Demeraude 2025",
        "triathlon-swimrun-dinard-cote-demeraude-2025",
        date(2025, 9, 12), _FakeLiveClient(),
    )
    assert results
    assert all(
        r.event_name == "Triathlon Swimrun Dinard Cote Demeraude 2025 - Trail 11 KM"
        for r in results
    )


def test_les_splits_fins_ne_sont_cherches_que_pour_le_club(monkeypatch):
    """Un club nantais qui n'est pas le nôtre ne déclenche plus de requête (#76)."""
    import httpx

    from app.scrapers import breizhchrono
    from app.scrapers.base import ScrapedResult

    demandes: list[str] = []

    class _Client:
        def get(self, url: str):
            demandes.append(url)
            return httpx.Response(404, request=httpx.Request("GET", url))

    # `source_url` et `provider` sont les deux champs sans valeur par défaut.
    def _resultat(club: str, bib: str) -> ScrapedResult:
        return ScrapedResult(
            source_url="https://live.breizhchrono.com/evt",
            provider="breizhchrono",
            club=club,
            bib_number=bib,
        )

    results = [
        _resultat("TRI CLUB NANTAIS", "1"),
        _resultat("RACING CLUB NANTAIS *", "2"),
        _resultat("ASPTT RENNES", "3"),
    ]

    breizhchrono._fetch_tcn_fine_splits(
        "https://live.breizhchrono.com", "evt", "heat", results, _Client()
    )

    assert len(demandes) == 1
    assert "dossard=1" in demandes[0]


def test_a_detail_page_without_splits_keeps_the_checkpoint_splits():
    """#1919 : même repli que Klikego, via la fonction partagée."""
    from app.scrapers.base import ScrapedResult

    class _Client:
        def get(self, url):
            return httpx.Response(200, text="<html></html>", request=httpx.Request("GET", url))

    member = ScrapedResult(
        source_url="https://live.breizhchrono.com/evt", provider="breizhchrono",
        club="TRI CLUB NANTAIS", bib_number="1", swim_time="00:10:00", bike_time="00:35:00",
    )

    breizhchrono._fetch_tcn_fine_splits(breizhchrono.BASE, "evt", "heat", [member], _Client())

    assert (member.swim_time, member.bike_time) == ("00:10:00", "00:35:00")


def test_une_date_d_epreuve_injoignable_est_journalisee(monkeypatch, caplog):
    """Un échec sur la page de date ne doit pas être avalé en silence.

    `event_date = None` change la clé `UNIQUE(name, event_date, event_type)` de
    `Course` : sans trace, une épreuve importée sans date est indiscernable
    d'une épreuve qui n'en publie pas.
    """
    class _Resp:
        text, status_code = _EMPTY_PAGE, 200

    class _Client:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, follow_redirects=True):
            # Panne passagère : la lecture de la date échoue, celle des heats
            # (même page, sans suivi de redirection) aboutit (#1920).
            if url.endswith("/resultats-courses/tri-test-42") and follow_redirects:
                raise httpx.ConnectError("breizhchrono injoignable")
            return _Resp()

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: _Client())

    with caplog.at_level("WARNING"):
        results = breizhchrono.scrape_event_all("42", "", "Triathlon de Test", "tri-test")

    assert results == []
    assert "breizhchrono injoignable" in caplog.text


def test_scrape_event_all_heats_de_meme_type_restent_distincts(monkeypatch):
    """Deux heats Breizh Chrono de libellés différents ne doivent pas fusionner
    en une seule Course (#701).

    Mesuré sur Trégastel 2026 : les 8 heats importés ressortaient tous nommés
    « Triathlon de la Côte de Granit Rose (Trégastel) 2026 », sans libellé —
    seul le badge de sport les distinguait au catalogue, et deux heats de même
    (event_type, is_relay) fusionnaient en une seule `Course` (#308).

    Cause : `_import_one_heat` composait le nom (`course_name`) **avant**
    d'appeler `build_heat_results`, qui écrase ensuite `event_name` avec
    `parse_event_name(heat_page_html, heat)` dès que le `<title>` de la page
    de heat suit le format BC (`- {code postal} - {ville}`) — ce nom nu ne
    porte plus le libellé qu'on venait de composer.
    """
    slug = "triathlon-de-test"
    event_id = "42"
    slug_id = f"{slug}-{event_id}"
    root_html = f"""
    <html><body>
      2026-06-07
      <a href="/resultats-courses/{slug_id}/triathlon-poussins-6-9-ans">Triathlon Poussins (6-9 ans)</a>
      <a href="/resultats-courses/{slug_id}/triathlon-pupilles-10-11-ans">Triathlon Pupilles (10-11 ans)</a>
    </body></html>
    """
    page0 = (Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html").read_text()

    def heat_title_html(label: str) -> str:
        # Gabarit BC : « Résultats {libellé du heat} - {épreuve} - {code postal} - {ville} ».
        return (
            f"<html><head><title>Résultats {label} - Triathlon de Test - "
            "44000 - Nantes</title></head><body></body></html>"
        )

    class FakeResp:
        def __init__(self, text: str, code: int = 200):
            self.text, self.status_code, self.is_redirect = text, code, False

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url: str, follow_redirects: bool = True):
            if url.endswith(f"/resultats-courses/{slug_id}"):
                return FakeResp(root_html)
            if "course-result.jsp" in url:
                if "inter=&" in url and "page=0" in url:
                    return FakeResp(page0)
                return FakeResp(_EMPTY_PAGE)
            if url.endswith("triathlon-poussins-6-9-ans"):
                return FakeResp(heat_title_html("Triathlon Poussins (6-9 ans)"))
            if url.endswith("triathlon-pupilles-10-11-ans"):
                return FakeResp(heat_title_html("Triathlon Pupilles (10-11 ans)"))
            return FakeResp(_EMPTY_PAGE)

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())

    results = breizhchrono.scrape_event_all(event_id, "", "Triathlon de Test", slug)

    poussins_names = {
        r.event_name for r in results
        if r.raw_data.get("heat_slug") == "triathlon-poussins-6-9-ans"
    }
    pupilles_names = {
        r.event_name for r in results
        if r.raw_data.get("heat_slug") == "triathlon-pupilles-10-11-ans"
    }

    assert poussins_names, "le heat poussins doit produire des résultats"
    assert pupilles_names, "le heat pupilles doit produire des résultats"
    assert poussins_names.isdisjoint(pupilles_names), (
        "sans le libellé de heat dans event_name, les deux heats fusionnent "
        "sur l'identité de Course (#701/#308)"
    )
    assert poussins_names == {"Triathlon de Test - Triathlon Poussins (6-9 ans)"}
    assert pupilles_names == {"Triathlon de Test - Triathlon Pupilles (10-11 ans)"}


# --------------------------------------------------------------------------- #
# scrape_event_fanout — fan-out instrumenté cache_probe/on_heat_start (#707)
# --------------------------------------------------------------------------- #

_MESQUER_ROOT_HTML = """
<html><body>
  <a href="/resultats-courses/tri-mesquer-42/heat-a">Heat A</a>
  <a href="/resultats-courses/tri-mesquer-42/heat-b">Heat B</a>
</body></html>
"""


def _make_bc_fanout_fake_client(monkeypatch, root_html=_MESQUER_ROOT_HTML):
    """Monkeypatch `http.client()` : sert `root_html` à la racine, vide ailleurs.

    Même parti pris que `test_klikego._make_fanout_fake_client` : les pages de
    heat rendent un HTML vide (aucun participant produit), les tests portent
    sur l'orchestration du fan-out (compteurs, cache, progression), pas sur le
    contenu — déjà couvert par `test_bc_import_one_heat_returns_dnf`.
    """
    calls = {"root": 0, "heat_pages": [], "detail": []}

    class FakeResp:
        def __init__(self, t, code=200):
            self.text, self.status_code = t, code
            self.is_redirect = False
            self.headers: dict = {}

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, follow_redirects=True):
            if url.endswith("/resultats-courses/tri-mesquer-42"):
                calls["root"] += 1
                return FakeResp(root_html)
            if "resultat-participant.jsp" in url:
                calls["detail"].append(url)
                return FakeResp(_EMPTY_PAGE)
            calls["heat_pages"].append(url)
            return FakeResp(_EMPTY_PAGE)

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())
    return calls


def test_scrape_event_fanout_nominal_returns_trace(monkeypatch):
    """Fan-out sans cache_probe : les 2 heats énumérés remontent une trace complète."""
    calls = _make_bc_fanout_fake_client(monkeypatch)

    results, trace = breizhchrono.scrape_event_fanout(
        "42", "Mesquer 2026", "tri-mesquer",
    )

    assert trace.heats_enumerated == 2
    assert trace.heats_cached == 0
    assert trace.heats_imported == 0  # dérivé côté import_service
    assert trace.failures == []
    assert f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/heat-a" in calls["heat_pages"]
    assert f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/heat-b" in calls["heat_pages"]


def test_scrape_event_fanout_cache_probe_skips_heats(monkeypatch):
    """cache_probe qui retourne True pour heat-a → seul heat-b est scrapé."""
    calls = _make_bc_fanout_fake_client(monkeypatch)

    def probe(heat_url: str) -> bool:
        return heat_url.endswith("/heat-a")

    results, trace = breizhchrono.scrape_event_fanout(
        "42", "Mesquer", "tri-mesquer", cache_probe=probe,
    )

    assert trace.heats_enumerated == 2
    assert trace.heats_cached == 1
    assert trace.cached_urls == [f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/heat-a"]
    assert f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/heat-a" not in calls["heat_pages"]
    assert f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/heat-b" in calls["heat_pages"]


def test_scrape_event_fanout_heat_failure_isolated(monkeypatch, caplog):
    """Un heat qui lève ne casse pas les autres — sa cause est capturée dans trace.failures."""
    _make_bc_fanout_fake_client(monkeypatch)

    original = breizhchrono._import_one_heat

    def flaky(event_id, heat_slug, heat_label, event_name, slug, event_date, client, **kwargs):
        if heat_slug == "heat-a":
            raise RuntimeError("boom on heat-a")
        return original(event_id, heat_slug, heat_label, event_name, slug, event_date, client, **kwargs)

    monkeypatch.setattr(breizhchrono, "_import_one_heat", flaky)

    with caplog.at_level("WARNING", logger="app.scrapers.breizhchrono"):
        results, trace = breizhchrono.scrape_event_fanout("42", "Mesquer", "tri-mesquer")

    assert trace.heats_enumerated == 2
    assert len(trace.failures) == 1
    assert trace.failures[0]["heat_slug"] == "heat-a"
    assert "boom on heat-a" in trace.failures[0]["reason"]
    assert any("heat-a" in rec.message for rec in caplog.records)


def test_scrape_event_fanout_on_heat_start_notifie_par_heat_non_cache(monkeypatch):
    """on_heat_start est notifié uniquement pour les heats effectivement scrapés,
    avec un total borné aux heats non cachés (pas `heats_enumerated`)."""
    _make_bc_fanout_fake_client(monkeypatch)

    notified: list[tuple[str, str, int, int]] = []

    def on_heat_start(heat_slug, heat_label, index, total):
        notified.append((heat_slug, heat_label, index, total))

    def probe(heat_url: str) -> bool:
        return heat_url.endswith("/heat-a")

    breizhchrono.scrape_event_fanout(
        "42", "Mesquer", "tri-mesquer", cache_probe=probe, on_heat_start=on_heat_start,
    )

    assert notified == [("heat-b", "Heat B", 1, 1)]


def test_scrape_event_fanout_repli_heat_vide_si_racine_sans_heats(monkeypatch):
    """Aucun heat découvert (racine sans nav inter-heats) → repli 1 heat vide,
    même comportement de dégradation que `scrape_event_all`."""
    calls = _make_bc_fanout_fake_client(monkeypatch, root_html="<html><body>rien</body></html>")

    results, trace = breizhchrono.scrape_event_fanout("42", "Mesquer", "tri-mesquer")

    assert trace.heats_enumerated == 1
    assert trace.failures == []
    assert f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/" in calls["heat_pages"]


# --------------------------------------------------------------------------- #
# scrape_live_event_fanout — pendant live du fan-out instrumenté (#707)
# --------------------------------------------------------------------------- #


def _patch_live_meta(monkeypatch, heats: list[tuple[str, str]]):
    monkeypatch.setattr(
        breizhchrono, "_fetch_live_meta",
        lambda client, reference: ("slug-x", "Event X", {}, None, heats),
    )


def test_scrape_live_event_fanout_nominal_returns_trace(monkeypatch):
    _patch_live_meta(monkeypatch, [("heat-a", "Heat A"), ("heat-b", "Heat B")])
    seen: list[str] = []
    monkeypatch.setattr(
        breizhchrono, "_import_one_live_heat",
        lambda reference, heat_slug, *a, **k: (seen.append(heat_slug), [])[1],
    )

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())

    results, trace = breizhchrono.scrape_live_event_fanout("ref-1")

    assert trace.heats_enumerated == 2
    assert trace.heats_cached == 0
    assert trace.failures == []
    assert seen == ["heat-a", "heat-b"]


def test_scrape_live_event_fanout_cache_probe_skips_heats(monkeypatch):
    _patch_live_meta(monkeypatch, [("heat-a", "Heat A"), ("heat-b", "Heat B")])
    seen: list[str] = []
    monkeypatch.setattr(
        breizhchrono, "_import_one_live_heat",
        lambda reference, heat_slug, *a, **k: (seen.append(heat_slug), [])[1],
    )

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())

    def probe(heat_url: str) -> bool:
        return "heat=heat-a" in heat_url

    results, trace = breizhchrono.scrape_live_event_fanout("ref-1", cache_probe=probe)

    assert trace.heats_enumerated == 2
    assert trace.heats_cached == 1
    assert seen == ["heat-b"]


def test_scrape_live_event_fanout_heat_failure_isolated(monkeypatch, caplog):
    _patch_live_meta(monkeypatch, [("heat-a", "Heat A"), ("heat-b", "Heat B")])

    def flaky(reference, heat_slug, *a, **k):
        if heat_slug == "heat-a":
            raise RuntimeError("boom on live heat-a")
        return []

    monkeypatch.setattr(breizhchrono, "_import_one_live_heat", flaky)

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())

    with caplog.at_level("WARNING", logger="app.scrapers.breizhchrono"):
        results, trace = breizhchrono.scrape_live_event_fanout("ref-1")

    assert len(trace.failures) == 1
    assert trace.failures[0]["heat_slug"] == "heat-a"
    assert "boom on live heat-a" in trace.failures[0]["reason"]


def test_scrape_event_fanout_survives_fine_split_timeout(monkeypatch, caplog):
    """A network flake on one TCN detail page must not lose the heats (#942)."""
    import httpx

    from app.scrapers.base import ScrapedResult

    class FakeResp:
        def __init__(self, text, code=200):
            self.text, self.status_code = text, code
            self.is_redirect = False
            self.headers: dict = {}

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, follow_redirects=True):
            if url.endswith("/resultats-courses/tri-mesquer-42"):
                return FakeResp(_MESQUER_ROOT_HTML)
            if "resultat-participant.jsp" in url and "dossard=1" in url:
                raise httpx.ReadTimeout("timeout", request=httpx.Request("GET", url))
            return FakeResp(_EMPTY_PAGE)

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())

    def fake_import(event_id, heat_slug, heat_label, event_name, slug, event_date, client, **kw):
        bib = "1" if heat_slug == "heat-a" else "2"
        return [ScrapedResult(
            source_url=f"{breizhchrono.BASE}/resultats-courses/tri-mesquer-42/{heat_slug}",
            provider="breizhchrono", club="TRI CLUB NANTAIS", bib_number=bib,
            swim_time="00:10:00", raw_data={"heat_slug": heat_slug},
        )]

    monkeypatch.setattr(breizhchrono, "_import_one_heat", fake_import)

    with caplog.at_level("WARNING", logger="app.scrapers.breizhchrono"):
        results, trace = breizhchrono.scrape_event_fanout("42", "Mesquer", "tri-mesquer")

    assert trace.failures == []
    assert sorted(r.bib_number for r in results) == ["1", "2"]
    timed_out = next(r for r in results if r.bib_number == "1")
    assert timed_out.swim_time == "00:10:00"
    assert any("heat-a" in rec.getMessage() for rec in caplog.records)


def test_a_live_host_coureur_jsp_url_routes_to_the_classic_engine(monkeypatch):
    """#1089 : Breizh Chrono publie aussi la fiche coureur sous `live.`, avec `?ref=`
    et non `?reference=`. Le moteur live la refusait faute de `reference`."""
    from app.scrapers.registry import BreizhChronoProvider

    def refuse_live(*a, **kw):
        raise AssertionError("fiche coureur routée vers le moteur live")

    captured = {}

    def fake_classic(event_id, heat, event_name, slug):
        captured.update(event_id=event_id, heat=heat)
        return ["classique"]

    monkeypatch.setattr(breizhchrono, "scrape_live_event_all", refuse_live)
    monkeypatch.setattr(breizhchrono, "scrape_event_all", fake_classic)

    url = (
        "https://live.breizhchrono.com/bc/resultats/coureur.jsp"
        "?ref=1488071608761-921&heat=swimrun-court-duo&dossard=111"
    )
    provider = BreizhChronoProvider()
    assert provider.targets_single_heat(url) is True
    assert provider.scrape_event_all(url)[0] == ["classique"]
    assert captured == {"event_id": "1488071608761-921", "heat": "swimrun-court-duo"}


# --------------------------------------------------------------------------- #
# coureur.jsp : slug et libellé de heat lus sur la page du heat (#1140)
# --------------------------------------------------------------------------- #

_DINARD_ID = "1488071608761-921"
_DINARD_SLUG = "triathlon-swimrun-dinard-cote-demeraude-2026"
_DINARD_HEAT_PAGE = (
    Path(__file__).parent / "fixtures" / "breizhchrono_heat_empty_slug.html"
).read_text()


def test_parse_heat_identity_reads_slug_and_label_from_the_heat_nav():
    assert breizhchrono._parse_heat_identity(
        _DINARD_HEAT_PAGE, _DINARD_ID, "swimrun-court-duo"
    ) == (_DINARD_SLUG, "Swimrun Court Duo")


def test_parse_heat_identity_compacts_the_label_spaces():
    assert breizhchrono._parse_heat_identity(
        _DINARD_HEAT_PAGE, _DINARD_ID, "swimrun-medium--zoggs-duo"
    ) == (_DINARD_SLUG, "Swimrun Medium ZOGGS Duo")


def test_parse_heat_identity_is_empty_when_the_page_does_not_name_the_heat():
    assert breizhchrono._parse_heat_identity(_DINARD_HEAT_PAGE, _DINARD_ID, "inconnu") == ("", "")
    assert breizhchrono._parse_heat_identity(_DINARD_HEAT_PAGE, "42-1", "swimrun-court-duo") == ("", "")
    assert breizhchrono._parse_heat_identity("<html></html>", _DINARD_ID, "swimrun-court-duo") == ("", "")


def _scrape_dinard_heat(monkeypatch, url: str):
    """Import d'un heat de Dinard 2026 par le provider, réseau simulé."""
    from app.scrapers.registry import BreizhChronoProvider

    page0 = (Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html").read_text()
    requested: list[str] = []

    class FakeResp:
        def __init__(self, text: str, code: int = 200):
            self.text, self.status_code, self.is_redirect = text, code, False

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url: str, follow_redirects: bool = True):
            requested.append(url)
            if "course-result.jsp" in url:
                return FakeResp(page0 if "inter=&" in url and "page=0" in url else _EMPTY_PAGE)
            if url.endswith(f"-{_DINARD_ID}/swimrun-court-duo"):
                return FakeResp(_DINARD_HEAT_PAGE)
            return FakeResp(_EMPTY_PAGE)

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())
    results, _trace = BreizhChronoProvider().scrape_event_all(url)
    return results, requested


def test_a_coureur_jsp_import_keeps_the_heat_name_and_the_canonical_source_url(monkeypatch):
    results, _ = _scrape_dinard_heat(
        monkeypatch,
        "https://resultats.breizhchrono.com/bc/resultats/coureur.jsp"
        f"?ref={_DINARD_ID}&heat=swimrun-court-duo&dossard=111",
    )

    assert results
    assert {r.event_name for r in results} == {
        "Triathlon SwimRun Dinard Côte d'Emeraude 2026 - Swimrun Court Duo"
    }
    assert {r.source_url for r in results} == {
        f"https://resultats.breizhchrono.com/resultats-courses/{_DINARD_SLUG}-{_DINARD_ID}/swimrun-court-duo"
    }
    assert {r.event_date for r in results} == {date(2026, 9, 11)}
    assert all(r.is_relay for r in results)


def test_a_coureur_jsp_import_shares_the_nominal_source_url_type_and_date(monkeypatch):
    """The name follows the per-heat naming of the fan-out, not the label-less
    name the nominal single-heat form keeps."""
    fiche, _ = _scrape_dinard_heat(
        monkeypatch,
        "https://resultats.breizhchrono.com/bc/resultats/coureur.jsp"
        f"?ref={_DINARD_ID}&heat=swimrun-court-duo&dossard=111",
    )
    nominale, _ = _scrape_dinard_heat(
        monkeypatch,
        f"https://resultats.breizhchrono.com/resultats-courses/{_DINARD_SLUG}-{_DINARD_ID}/swimrun-court-duo",
    )

    identite = lambda rs: {(r.source_url, r.event_type, r.event_date, r.is_relay) for r in rs}  # noqa: E731
    assert identite(fiche) == identite(nominale)
    assert len(identite(fiche)) == 1


def test_a_heat_page_that_names_nothing_keeps_the_previous_import(monkeypatch):
    """Sans lien vers le heat sur sa page, l'import garde l'ancien repli."""
    from app.scrapers.registry import BreizhChronoProvider

    page0 = (Path(__file__).parent / "fixtures" / "klikego_datablock_page0.html").read_text()

    class FakeResp:
        def __init__(self, text: str, code: int = 200):
            self.text, self.status_code, self.is_redirect = text, code, False

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url: str, follow_redirects: bool = True):
            if "course-result.jsp" in url and "inter=&" in url and "page=0" in url:
                return FakeResp(page0)
            return FakeResp(_EMPTY_PAGE)

    monkeypatch.setattr(breizhchrono.http, "client", lambda **k: FakeClient())
    results, _trace = BreizhChronoProvider().scrape_event_all(
        "https://resultats.breizhchrono.com/bc/resultats/coureur.jsp"
        f"?ref={_DINARD_ID}&heat=swimrun-court-duo&dossard=111"
    )

    assert results
    assert {r.source_url for r in results} == {
        f"https://resultats.breizhchrono.com/resultats-courses/-{_DINARD_ID}/swimrun-court-duo"
    }


def test_a_nominal_single_heat_url_keeps_its_label_less_name(monkeypatch):
    """#1140, review: the heat label is only injected on the empty-slug path.
    A nominal single-heat URL keeps the name it always had, otherwise courses
    already imported that way would lose their name-keyed lookups."""
    results, _ = _scrape_dinard_heat(
        monkeypatch,
        f"https://resultats.breizhchrono.com/resultats-courses/{_DINARD_SLUG}-{_DINARD_ID}/swimrun-court-duo",
    )

    assert {r.event_name for r in results} == {"Triathlon SwimRun Dinard Côte d'Emeraude 2026"}


def test_reimporting_a_nominal_single_heat_url_reuses_the_label_less_course(monkeypatch, db_session):
    from app.core.config import Settings
    from app.models.course import Course
    from app.services import import_service

    url = f"https://resultats.breizhchrono.com/resultats-courses/{_DINARD_SLUG}-{_DINARD_ID}/swimrun-court-duo"
    _scrape_dinard_heat(monkeypatch, url)  # installs the fake network
    settings = Settings(cache_ttl_in_progress_seconds=600, cache_ttl_finished_seconds=2592000)

    import_service.import_event(db_session, url, settings)
    before = [(c.id, c.name) for c in db_session.query(Course).all()]
    import_service.import_event(db_session, url, settings, force=True)

    assert [(c.id, c.name) for c in db_session.query(Course).all()] == before
    assert before and before[0][1] == "Triathlon SwimRun Dinard Côte d'Emeraude 2026"


def test_fetch_all_heats_compacts_label_spaces_like_the_single_heat_path():
    """#1140, review: one normaliser for heat labels on both paths."""
    slug_id = f"{_DINARD_SLUG}-{_DINARD_ID}"

    class FakeResp:
        status_code, is_redirect, headers = 200, False, {}
        text = _DINARD_HEAT_PAGE

    class FakeClient:
        def get(self, url, follow_redirects=True):
            return FakeResp()

    heats = dict(breizhchrono._fetch_all_heats(slug_id, FakeClient()))

    assert heats["swimrun-medium--zoggs-duo"] == "Swimrun Medium ZOGGS Duo"
    assert heats["swimrun-medium--zoggs-duo"] == breizhchrono._parse_heat_identity(
        _DINARD_HEAT_PAGE, _DINARD_ID, "swimrun-medium--zoggs-duo"
    )[1]


# --------------------------------------------------------------------------- #
# Re-scrape d'une épreuve qualifiée par son heat (nommée au fan-out, #2058)
# --------------------------------------------------------------------------- #

_DINARD_EVENT = "Triathlon SwimRun Dinard Côte d'Emeraude 2026"
_DINARD_QUALIFIED = f"{_DINARD_EVENT} - Swimrun Court Duo"
_DINARD_HEAT_URL = (
    "https://resultats.breizhchrono.com/resultats-courses/"
    f"{_DINARD_SLUG}-{_DINARD_ID}/swimrun-court-duo"
)
_SETTINGS = Settings(cache_ttl_in_progress_seconds=600, cache_ttl_finished_seconds=2592000)


def _admin(db) -> int:
    return user_repository.create(db, email="admin@exemple.fr", display_name="Admin").id


def _import_dinard(monkeypatch, db, url: str) -> Course:
    _scrape_dinard_heat(monkeypatch, url)  # installs the fake network
    import_service.import_event(db, url, _SETTINGS)
    return db.query(Course).one()


def _names(db) -> list[str]:
    return [course.name for course in db.query(Course)]


def _rescrape(db, course, admin_id) -> dict:
    return list(course_rescrape_service.iter_rescrape_course(
        db, course_id=course.id, user_id=admin_id, settings=_SETTINGS,
    ))[-1]


@pytest.mark.parametrize(
    ("first_url", "name"),
    [
        # `coureur.jsp` names the course as the event fan-out does.
        (
            f"https://resultats.breizhchrono.com/bc/resultats/coureur.jsp?ref={_DINARD_ID}"
            "&heat=swimrun-court-duo&dossard=1",
            _DINARD_QUALIFIED,
        ),
        (_DINARD_HEAT_URL, _DINARD_EVENT),
    ],
)
def test_a_rescrape_keeps_the_course_name_qualified_or_not(monkeypatch, db_session, first_url, name):
    course = _import_dinard(monkeypatch, db_session, first_url)

    final = _rescrape(db_session, course, _admin(db_session))

    assert final["phase"] == "done", final
    assert _names(db_session) == [name]


def _qualified_course(monkeypatch, db_session) -> Course:
    return _import_dinard(
        monkeypatch, db_session,
        f"https://resultats.breizhchrono.com/resultats-courses/-{_DINARD_ID}/swimrun-court-duo",
    )


def test_importing_the_heat_url_of_a_qualified_course_reuses_it(monkeypatch, db_session):
    _qualified_course(monkeypatch, db_session)

    import_service.import_event(db_session, _DINARD_HEAT_URL, _SETTINGS, force=True)

    assert _names(db_session) == [_DINARD_QUALIFIED]


def test_a_rescrape_keeps_the_name_an_admin_gave_to_a_qualified_course(monkeypatch, db_session):
    course = _qualified_course(monkeypatch, db_session)
    admin_id = _admin(db_session)
    admin_actions.update_course(
        db_session, course_id=course.id, fields={"name": "Swimrun de Dinard"}, user_id=admin_id
    )
    db_session.commit()

    final = _rescrape(db_session, course, admin_id)

    assert final["phase"] == "done", final
    assert _names(db_session) == ["Swimrun de Dinard"]


def test_a_source_switch_to_a_heat_url_reaches_the_qualified_course(monkeypatch, db_session):
    course = _qualified_course(monkeypatch, db_session)
    course_source_repository.get_active(db_session, course.id).url = "https://example.test/old"
    source = course_source_repository.attach(
        db_session, course=course, url=_DINARD_HEAT_URL, provider="breizhchrono"
    )
    db_session.commit()

    final = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=source.id,
        user_id=_admin(db_session), settings=_SETTINGS,
    ))[-1]

    assert final["phase"] == "done", final
    assert _names(db_session) == [_DINARD_QUALIFIED]

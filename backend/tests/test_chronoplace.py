"""
Tests unitaires pour scrapers/chronoplace.py (sans réseau).

Les fixtures sont des extraits réels du site (2026-07-25), réduits à quelques
lignes : structure conditionnelle Livewire et `wire:snapshot` conservés tels quels.
"""
import logging
from pathlib import Path

import httpx
import pytest

from app.scrapers import chronoplace

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


EPREUVE_494 = _fixture("chronoplace_epreuve_494.html")   # triathlon S, splits
EPREUVE_566 = _fixture("chronoplace_epreuve_566.html")   # swimrun, catégories relais
EPREUVE_493 = _fixture("chronoplace_epreuve_493.html")   # 24h VTT, isTeam
EPREUVE_551 = _fixture("chronoplace_epreuve_551.html")   # isTeam, nom vide, équipe en « Club »
RECHERCHE_2025 = _fixture("chronoplace_recherche_2025.html")  # annuaire, porteur des dates
# Markup de septembre 2026 : `sortBy` sur le bouton du `<th>`, deux tables par page.
EPREUVE_566_2026 = _fixture("chronoplace_epreuve_566_2026.html")  # swimrun, durée fixe
EPREUVE_551_2026 = _fixture("chronoplace_epreuve_551_2026.html")  # isTeam, tours fixés


def test_parse_url_avec_epreuve():
    slug, epreuve_id = chronoplace._parse_url(
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494"
    )
    assert (slug, epreuve_id) == ("spaycific-races-2025", "494")


def test_parse_url_slug_seul():
    """URL sans /epreuve/<id> : acceptée, l'id sera résolu par une requête."""
    slug, epreuve_id = chronoplace._parse_url(
        "https://www.chronoplace.fr/classement/spaycific-races-2025"
    )
    assert (slug, epreuve_id) == ("spaycific-races-2025", "")


def test_parse_url_ignore_la_query_string():
    slug, epreuve_id = chronoplace._parse_url(
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494?perPage=all"
    )
    assert (slug, epreuve_id) == ("spaycific-races-2025", "494")


def test_parse_url_rejette_une_page_hors_classement():
    with pytest.raises(ValueError, match="non reconnue"):
        chronoplace._parse_url("https://www.chronoplace.fr/recherche?module=classement")


def test_epreuve_path_demande_une_page_de_100_lignes():
    """`perPage=all` est plafonné à 100 lignes par le site (#1842) : on pagine."""
    assert chronoplace._race_path("spaycific-races-2025", "494") == (
        "/classement/spaycific-races-2025/epreuve/494?perPage=100&page=1"
    )
    assert chronoplace._race_path("spaycific-races-2025", "494", 3).endswith("perPage=100&page=3")


def test_parse_snapshot_deballe_les_tableaux_livewire():
    """Livewire sérialise une liste en `[valeur, {"s": "arr"}]` → on prend l'élément 0."""
    data = chronoplace._parse_snapshot(EPREUVE_494)

    assert data["epreuveId"] == 494
    assert data["isTeam"] is False
    assert data["analyticsContext"]["epreuve_name"] == "Spay'cific Triathlon S"
    assert data["analyticsContext"]["event_year"] == "2025"
    assert data["affichageDonnees"]["T_natation"] is True


def test_parse_snapshot_is_team():
    assert chronoplace._parse_snapshot(EPREUVE_493)["isTeam"] is True


def test_parse_snapshot_page_sans_composant():
    assert chronoplace._parse_snapshot("<html><body>rien</body></html>") == {}


def test_parse_snapshot_json_illisible():
    assert chronoplace._parse_snapshot('<div wire:snapshot="{pas du json">x</div>') == {}


def test_parse_snapshot_analytics_context_non_dict_devient_dict_vide():
    """Minor 2 : si Livewire sérialisait `analyticsContext` autrement (liste), les
    appelants (`.get(...)`) ne doivent pas lever d'AttributeError cryptique."""
    html = '<div wire:snapshot=\'{"data": {"analyticsContext": [1, 2, 3]}}\'></div>'
    assert chronoplace._parse_snapshot(html)["analyticsContext"] == {}


def test_parse_table_lit_les_colonnes_par_cle():
    """Le `temps` est la dernière colonne, après les splits : lire par position casserait."""
    rows = chronoplace._parse_table(EPREUVE_494)

    assert len(rows) == 3
    assert rows[0] == {
        "position": "1",
        "dossard": "90",
        "nom": "MARTIN Malo",
        "genre": "M",
        "club": "ENTENTE HAUTE BRETAGNE TRIATHLON",
        "T_natation": "00:10:53",
        "T1": "00:00:48",
        "T_velo": "00:31:01",
        "T2": "00:00:52",
        "T_course_a_pied": "00:04:33",
        "temps": "01:01:26",
    }


def test_parse_table_lit_la_cle_sur_le_bouton_du_th():
    """Septembre 2026 : `wire:click="sortBy(...)"` a glissé du `<th>` vers son
    `<button>`, et la page porte une seconde table (vue étroite). Sans ce
    correctif, tout import chronoplace rendait 0 participant."""
    rows = chronoplace._parse_table(EPREUVE_566_2026)

    assert len(rows) == 4
    assert rows[0]["position"] == "1"
    assert rows[0]["nom"] == "MARTIN Nicolas"
    assert rows[0]["nb_tours"] == "15"
    assert rows[0]["temps"] == "02:00:20"


def test_parse_table_colonnes_differentes_selon_lepreuve():
    """Le swimrun n'a ni genre ni club, mais une catégorie, un nb de tours et un écart."""
    rows = chronoplace._parse_table(EPREUVE_566)

    assert len(rows) == 3
    assert set(rows[0]) == {"position", "dossard", "nom", "categorie", "nb_tours", "temps", "ecart"}
    assert rows[1]["categorie"] == "Relais Mixte"
    assert rows[1]["ecart"] == "+5:16"


def test_parse_table_epreuve_sans_categorie():
    """La fixture 493 porte bien une colonne dossard (519, 618) : seule
    `categorie` manque (24h VTT par équipe, sans genre/catégorie affichés)."""
    rows = chronoplace._parse_table(EPREUVE_493)

    assert [r["nom"] for r in rows] == ["CREPHAISSON", "LA ROUE LA VRAIE"]
    assert "categorie" not in rows[0]


def test_parse_table_page_sans_tableau():
    assert chronoplace._parse_table("<html><body>rien</body></html>") == []


def test_parse_table_page_sans_tableau_journalise_un_warning(caplog):
    """Anomalie structurelle (Important 1) : sans <table>, un import « vert à 0
    participant » ne doit pas passer inaperçu."""
    with caplog.at_level(logging.WARNING):
        rows = chronoplace._parse_table("<html><body>rien</body></html>")

    assert rows == []
    assert len(caplog.records) == 1
    assert "table" in caplog.records[0].getMessage().lower()


def test_parse_table_sans_cle_de_colonne_journalise_un_warning(caplog):
    """Un <thead> sans `sortBy` (markup changé) est aussi une anomalie structurelle,
    distincte d'un tbody vide légitime."""
    html = """
    <table>
      <thead><tr><th>Position</th><th>Nom</th></tr></thead>
      <tbody><tr><td>1</td><td>MARTIN Malo</td></tr></tbody>
    </table>
    """
    with caplog.at_level(logging.WARNING):
        rows = chronoplace._parse_table(html)

    assert rows == []
    assert len(caplog.records) == 1
    assert "sortBy" in caplog.records[0].getMessage()


def test_parse_table_tbody_vide_ne_journalise_rien(caplog):
    """Cas légitime (fait n° 7 du plan) : épreuve créée mais pas encore
    chronométrée → tbody vide, `[]` sans le moindre bruit."""
    html = """
    <table>
      <thead><tr>
        <th wire:click="sortBy('position')">P</th>
        <th wire:click="sortBy('nom')">N</th>
      </tr></thead>
      <tbody></tbody>
    </table>
    """
    with caplog.at_level(logging.WARNING):
        rows = chronoplace._parse_table(html)

    assert rows == []
    assert caplog.records == []


def test_parse_table_scope_au_composant_livewire():
    """Une <table> décorative placée avant le composant `classement-table` ne
    doit pas être prise pour « la première table de la page » (Important 1,
    volet 2)."""
    html = """
    <table><tr><td>Table hors composant, ne pas lire</td></tr></table>
    <div wire:snapshot="{}">
      <table>
        <thead><tr>
          <th wire:click="sortBy('position')">P</th>
          <th wire:click="sortBy('nom')">N</th>
        </tr></thead>
        <tbody>
          <tr><td>1</td><td>MARTIN Malo</td></tr>
        </tbody>
      </table>
    </div>
    """
    assert chronoplace._parse_table(html) == [{"position": "1", "nom": "MARTIN Malo"}]


def test_parse_table_composant_livewire_vide_ne_retombe_pas_sur_la_page(caplog):
    """Composant présent mais privé de sa `<table>` (markup chronoplace modifié) :
    pas de repli sur la page entière, qui ferait lire une table décorative comme
    un classement. L'anomalie est journalisée, les données douteuses écartées."""
    html = """
    <table>
      <thead><tr><th wire:click="sortBy('position')">P</th></tr></thead>
      <tbody><tr><td>Table décorative hors composant</td></tr></tbody>
    </table>
    <div wire:snapshot="{}"><p>Aucun résultat</p></div>
    """
    with caplog.at_level(logging.WARNING):
        rows = chronoplace._parse_table(html)

    assert rows == []
    assert len(caplog.records) == 1
    assert "table" in caplog.records[0].getMessage().lower()


def test_parse_table_ignore_une_ligne_desalignee():
    """Anomalie jamais observée sur les 4 épreuves sondées, mais on ne décale rien."""
    html = """
    <table>
      <thead><tr>
        <th wire:click="sortBy('position')">P</th>
        <th wire:click="sortBy('nom')">N</th>
      </tr></thead>
      <tbody>
        <tr><td>1</td><td>MARTIN Malo</td></tr>
        <tr><td colspan="2">Aucun résultat</td></tr>
      </tbody>
    </table>
    """
    rows = chronoplace._parse_table(html)

    assert rows == [{"position": "1", "nom": "MARTIN Malo"}]


@pytest.mark.parametrize(
    "brut, attendu",
    [
        ("00:10:53", "00:10:53"),
        ("5:16", "00:05:16"),        # MM:SS → HH:MM:SS
        ("24:00:13", "24:00:13"),    # 24h VTT : durée > 24 h conservée telle quelle
        ("—", ""),                   # cellule de split vide (tiret cadratin)
        ("--", ""),                  # écart nul
        ("+5:16", ""),               # écart : ni temps ni split
        ("", ""),
    ],
)
def test_time_or_empty(brut, attendu):
    assert chronoplace._time_or_empty(brut) == attendu


@pytest.mark.parametrize("brut", ["", "—", "--", "+5:16", "+2:03:11"])
def test_is_unknown_time_rejection_marqueurs_connus(brut):
    """Les marqueurs légitimes ne sont jamais des rejets « inconnus » (anti-bruit)."""
    assert chronoplace._is_unknown_time_rejection(brut) is False


def test_is_unknown_time_rejection_format_inattendu():
    """Un format jamais vu (quatre champs) est un rejet inconnu, à distinguer du silence
    normal (Important 2)."""
    assert chronoplace._is_unknown_time_rejection("01:06:55:3") is True
    assert chronoplace._is_unknown_time_rejection("1:06:55:30") is True


def test_log_unknown_time_rejections_agrege_en_un_seul_warning(caplog):
    """Pas un warning par cellule : un signal agrégé par épreuve, avec un
    échantillon (contrainte de forme du Important 2)."""
    rows = [
        {"temps": "01:06:55:3"},
        {"temps": "01:10:00:1"},
        {"temps": "—"},  # marqueur connu : ne doit pas compter
    ]
    with caplog.at_level(logging.WARNING):
        chronoplace._log_unknown_time_rejections(rows, "spaycific-races-2025")

    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "spaycific-races-2025" in message
    assert "2 cellule" in message


def test_log_unknown_time_rejections_nomme_la_colonne_rejetee(caplog):
    """La conséquence dépend de la colonne : seul un rejet sur `temps` prive la
    participation de son temps total, donc la classe DNF (`mapping.derive_status`) ;
    un split rejeté laisse juste ce segment vide. Le message ne peut pas parler de
    DNF sans distinguer les deux, et l'échantillon doit nommer la colonne."""
    rows = [{"T_natation": "00:10:53:4"}, {"temps": "01:06:55:3"}]
    with caplog.at_level(logging.WARNING):
        chronoplace._log_unknown_time_rejections(rows, "x")

    message = caplog.records[0].getMessage()
    assert "T_natation" in message and "temps" in message
    assert "2 cellule" in message


def test_log_unknown_time_rejections_silence_si_rien_dinattendu(caplog):
    """Pas de bruit quand tout est un marqueur connu."""
    rows = [{"temps": "01:06:55"}, {"temps": "—"}, {"ecart": "+5:16"}]
    with caplog.at_level(logging.WARNING):
        chronoplace._log_unknown_time_rejections(rows, "x")
    assert caplog.records == []


def test_event_name_depuis_le_h1():
    """Le nom de l'épreuve doit figurer dans le nom de Course : `uq_course_identity`
    porte sur (name, event_date, event_type, is_relay), donc deux épreuves d'un même
    événement classées dans le même type fusionneraient sous le seul nom d'événement."""
    assert chronoplace._event_name(EPREUVE_494, "spaycific-races-2025") == (
        "Spay'cific Races 2025 - Spay'cific Triathlon S"
    )
    assert chronoplace._event_name(EPREUVE_566, "spaycific-races-2025") == (
        "Spay'cific Races 2025 - SwimRun"
    )


def test_event_name_repli_meta_description():
    html = (
        '<html><head><meta name="description" '
        'content="Résultats Spay\'cific Races 2025 - SwimRun"></head><body></body></html>'
    )
    assert chronoplace._event_name(html, "spaycific-races-2025") == (
        "Spay'cific Races 2025 - SwimRun"
    )


def test_event_name_repli_slug():
    assert chronoplace._event_name("<html><body></body></html>", "spaycific-races-2025") == (
        "Spaycific Races 2025"
    )


def _ids_epreuves(html, slug):
    return [epreuve_id for epreuve_id, _ in chronoplace._enumerate_races(html, slug)]


def test_enumerate_epreuves_donne_les_onglets_de_levenement():
    assert _ids_epreuves(EPREUVE_494, "spaycific-races-2025") == ["494", "566"]
    assert _ids_epreuves(EPREUVE_493, "24h-vtt-de-cergy-2025") == ["492", "493"]


def test_enumerate_epreuves_href_absolu():
    """Minor 3 : un href absolu ne doit pas faire disparaître une épreuve sœur."""
    html = """
    <a href="https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494">A</a>
    <a href="/classement/spaycific-races-2025/epreuve/566">B</a>
    """
    assert _ids_epreuves(html, "spaycific-races-2025") == ["494", "566"]


def test_enumerate_epreuves_ignore_les_autres_evenements():
    html = """
    <a href="/classement/spaycific-races-2025/epreuve/494">A</a>
    <a href="/classement/un-autre-evenement-2025/epreuve/777">B</a>
    <a href="/classement/spaycific-races-2025">C</a>
    """
    assert _ids_epreuves(html, "spaycific-races-2025") == ["494"]


def test_event_type_par_epreuve():
    """Le type se déduit du nom d'épreuve, pas de celui de l'événement : le swimrun
    de Spay'cific vit dans un événement typé « Triathlon » côté chronoplace."""
    analytics_tri = chronoplace._parse_snapshot(EPREUVE_494)["analyticsContext"]
    analytics_swimrun = chronoplace._parse_snapshot(EPREUVE_566)["analyticsContext"]

    assert chronoplace._event_type(analytics_tri, "") == "triathlon-s"
    assert analytics_swimrun["event_type"] == "Triathlon"
    assert chronoplace._event_type(analytics_swimrun, "") == "swimrun"


def test_event_type_uses_the_event_title_when_the_race_names_no_sport():
    """Youth races are named after an age group (Lèves 2025, #1095)."""
    analytics = {"epreuve_name": "Mini poussins (2019-2018)", "event_type": "Triathlon"}

    assert chronoplace._event_type(analytics, "SITRANS Bike & Run de Lèves 2025") == "bike-run"


def test_event_type_keeps_the_sport_a_race_names_itself():
    assert chronoplace._event_type({"epreuve_name": "Trail 12 km"}, "Triathlon de Vertou") == "trail"


def test_event_type_repli_sur_le_contexte_puis_le_nom():
    assert chronoplace._event_type({"event_type": "Duathlon"}, "") == "duathlon"
    assert chronoplace._event_type({}, "Aquathlon de Spay") == "aquathlon"


@pytest.mark.parametrize(
    "categorie, attendu",
    [
        ("Relais Mixte", True),
        ("Duo Masculin", True),
        ("Équipe entreprise", True),
        ("Solo Homme", False),
        ("", False),
    ],
)
def test_is_relay_category(categorie, attendu):
    assert chronoplace._is_relay_category(categorie) is attendu


class FakeResponse:
    def __init__(self, text: str, status_code: int = 200):
        self.text, self.status_code = text, status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPError(f"HTTP {self.status_code}")


class FakeClient:
    """Client HTTP factice : sert les fixtures et enregistre les URLs demandées."""

    def __init__(self, pages: dict[str, str] | None = None, defaut: FakeResponse | None = None):
        self.pages = pages or {}
        self.defaut = defaut or FakeResponse("<html>404</html>", 404)
        self.calls: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url: str):
        self.calls.append(url)
        for motif, page in self.pages.items():
            if motif in url:
                return page if isinstance(page, FakeResponse) else FakeResponse(page)
        return self.defaut


def test_fetch_renvoie_le_html():
    client = FakeClient({"/classement/": EPREUVE_494})
    assert chronoplace._fetch(client, "/classement/x/epreuve/1") == EPREUVE_494
    assert client.calls == ["https://www.chronoplace.fr/classement/x/epreuve/1"]


def test_fetch_404_leve_une_erreur_explicite():
    """Le site exige la paire slug + id exacte : un slug obsolète renvoie 404."""
    client = FakeClient()
    with pytest.raises(ValueError, match="slug obsolète ou épreuve retirée"):
        chronoplace._fetch(client, "/classement/spay-swimrun-2025/epreuve/566")


def test_fetch_erreur_serveur_remonte():
    client = FakeClient(defaut=FakeResponse("", 500))
    with pytest.raises(httpx.HTTPError):
        chronoplace._fetch(client, "/classement/x/epreuve/1")


def test_parse_event_date_depuis_la_carte_de_levenement():
    from datetime import date

    assert chronoplace._parse_event_date(RECHERCHE_2025, "spaycific-races-2025") == date(2025, 9, 21)
    assert chronoplace._parse_event_date(RECHERCHE_2025, "sitrans-bike-run-de-leves-2025") == (
        date(2025, 12, 14)
    )


def test_parse_event_date_slug_absent():
    assert chronoplace._parse_event_date(RECHERCHE_2025, "un-evenement-inconnu-2025") is None


def test_parse_event_date_markup_plat_renvoie_none():
    """Important 3 : sur un markup aplati (cartes non isolées), l'ancêtre porteur
    du <time> le plus proche engloberait plusieurs événements — jamais la date
    d'un autre événement, `None` en cas de doute (contrat du design)."""
    html = """
    <div class="grid">
      <h3>Le Trophée Madiot</h3>
      <time datetime="2026-07-19 00:00:00">19 juillet 2026</time>
      <a href="/classement/le-trophee-madiot-2026/epreuve/721">Voir</a>

      <h3>Spay'cific Races</h3>
      <time datetime="2025-09-21 00:00:00">21 septembre 2025</time>
      <a href="/classement/spaycific-races-2025/epreuve/494">Voir</a>
    </div>
    """
    assert chronoplace._parse_event_date(html, "spaycific-races-2025") is None


def test_parse_event_date_repli_texte_francais():
    """Si l'attribut `datetime` manque ou est illisible, on parse le texte affiché."""
    from datetime import date

    html = """
    <article><div>
      <time datetime="">21 septembre 2025</time>
      <a href="/classement/spaycific-races-2025/epreuve/494">Voir</a>
    </div></article>
    """
    assert chronoplace._parse_event_date(html, "spaycific-races-2025") == date(2025, 9, 21)


def test_fetch_event_date_interroge_lannuaire_filtre():
    from datetime import date

    client = FakeClient({"/recherche": RECHERCHE_2025})
    resultat = chronoplace._fetch_event_date(client, "spaycific-races-2025", "2025", "Triathlon")

    assert resultat == date(2025, 9, 21)
    assert client.calls == [
        "https://www.chronoplace.fr/recherche?module=classement&annee=2025&categorie=12"
    ]


def test_fetch_event_date_categorie_inconnue_ne_requete_pas():
    """La date est un bonus : une catégorie hors table ne coûte pas une requête."""
    client = FakeClient({"/recherche": RECHERCHE_2025})
    assert chronoplace._fetch_event_date(client, "x-2025", "2025", "Pétanque") is None
    assert client.calls == []


def test_fetch_event_date_annuaire_en_erreur():
    client = FakeClient(defaut=FakeResponse("", 500))
    assert chronoplace._fetch_event_date(client, "x-2025", "2025", "Triathlon") is None


def test_fetch_event_date_annee_inconnue_message_dedie(caplog):
    """Minor 1 : le message doit distinguer une année absente d'une catégorie
    inconnue — sinon on lit « catégorie inconnue » alors que c'est l'année qui
    manque, précisément le jour où le wire:snapshot change."""
    client = FakeClient({"/recherche": RECHERCHE_2025})
    with caplog.at_level(logging.INFO):
        resultat = chronoplace._fetch_event_date(client, "x-2025", "", "Triathlon")

    assert resultat is None
    assert client.calls == []
    assert "année" in caplog.text
    assert "catégorie" not in caplog.text


def test_fetch_event_date_annuaire_404_message_dedie(caplog):
    """Minor 4 : le 404 de l'annuaire ne doit pas reprendre le vocabulaire du
    classement (« Épreuve chronoplace introuvable… slug obsolète »), page
    différente. Contrainte dure : cette chaîne reste inchangée pour le cas du
    classement (voir test_fetch_404_leve_une_erreur_explicite)."""
    client = FakeClient(defaut=FakeResponse("", 404))
    with caplog.at_level(logging.WARNING):
        resultat = chronoplace._fetch_event_date(client, "x-2025", "2025", "Triathlon")

    assert resultat is None
    assert "Épreuve chronoplace introuvable" not in caplog.text
    assert "slug obsolète" not in caplog.text
    assert "Annuaire" in caplog.text


def _resultats(html: str, slug: str, event_date=None):
    return chronoplace._race_results(html, "https://exemple/url-demandee", slug, event_date)


def test_epreuve_results_triathlon():
    from datetime import date

    resultats = _resultats(EPREUVE_494, "spaycific-races-2025", date(2025, 9, 21))

    assert len(resultats) == 3
    tcn = resultats[1]
    assert tcn.provider == "chronoplace"
    assert tcn.source_url == "https://exemple/url-demandee"
    assert (tcn.athlete_name, tcn.athlete_firstname) == ("MASHAYEKHI", "Sherwin")
    assert tcn.bib_number == "49"
    assert tcn.club == "TRIATHLON CLUB NANTAIS"
    assert tcn.gender == "M"
    assert tcn.rank_overall == 8
    assert tcn.total_time == "01:06:55"
    assert tcn.event_name == "Spay'cific Races 2025 - Spay'cific Triathlon S"
    assert tcn.event_type == "triathlon-s"
    assert tcn.event_date == date(2025, 9, 21)
    assert tcn.is_relay is False


def test_epreuve_results_splits_dans_les_slots_positionnels():
    """Les 5 slots triathlon sont ré-étiquetés par sport dans services/mapping."""
    premier = _resultats(EPREUVE_494, "spaycific-races-2025")[0]

    assert premier.swim_time == "00:10:53"
    assert premier.t1_time == "00:00:48"
    assert premier.bike_time == "00:31:01"
    assert premier.t2_time == "00:00:52"
    assert premier.run_time == "00:04:33"


def test_epreuve_results_splits_absents_rendus_en_tiret():
    """Ligne réelle : splits non chronométrés (« — »), temps total présent."""
    sans_splits = _resultats(EPREUVE_494, "spaycific-races-2025")[2]

    assert sans_splits.total_time == "01:30:44"
    assert (sans_splits.swim_time, sans_splits.bike_time, sans_splits.run_time) == ("", "", "")


def test_epreuve_results_le_scraper_ne_se_prononce_pas_sur_le_statut():
    """Aucun label DNF/DNS/DSQ observé : on laisse mapping.derive_status décider."""
    assert all(r.status == "" for r in _resultats(EPREUVE_494, "spaycific-races-2025"))


def test_epreuve_results_temps_format_inconnu_journalise_une_fois(caplog):
    """Bout en bout (Important 2) : un format de temps jamais vu (quatre champs) ne
    doit pas se noyer en DNF silencieux — un seul warning agrégé, pas un par
    ligne, même si toutes les lignes sont touchées."""
    html = """
    <table>
      <thead><tr>
        <th wire:click="sortBy('position')">P</th>
        <th wire:click="sortBy('nom')">N</th>
        <th wire:click="sortBy('temps')">T</th>
      </tr></thead>
      <tbody>
        <tr><td>1</td><td>MARTIN Malo</td><td>01:06:55:3</td></tr>
        <tr><td>2</td><td>DUPONT Jean</td><td>01:10:00:1</td></tr>
      </tbody>
    </table>
    """
    with caplog.at_level(logging.WARNING):
        resultats = chronoplace._race_results(html, "https://exemple/url", "slug-x", None)

    assert [r.total_time for r in resultats] == ["", ""]  # DNF côté mapping, sans surprise
    assert len(caplog.records) == 1
    assert "2 cellule" in caplog.records[0].getMessage()


@pytest.mark.parametrize(
    "html, slug",
    [
        (EPREUVE_494, "spaycific-races-2025"),
        (EPREUVE_566, "spaycific-races-2025"),
        (EPREUVE_493, "24h-vtt-de-cergy-2025"),
    ],
)
def test_epreuve_results_aucun_warning_sur_les_fixtures_reelles(caplog, html, slug):
    """Anti-bruit : les fixtures réelles portent des splits « — » et des écarts
    « -- » / « +5:16 », tous légitimes — aucun warning ne doit s'en dégager. Un
    warning qui se déclenche en fonctionnement normal apprend à ignorer les logs."""
    with caplog.at_level(logging.WARNING):
        chronoplace._race_results(html, "https://exemple/url", slug, None)

    assert caplog.records == []


def test_epreuve_results_relais_detecte_par_la_categorie():
    resultats = _resultats(EPREUVE_566, "spaycific-races-2025")

    assert [r.is_relay for r in resultats] == [False, True, True]
    assert resultats[1].category == "Relais Mixte"
    assert resultats[0].event_type == "swimrun"


def test_epreuve_results_team_name_kept_whole():
    """#992 : un nom d'équipe n'est jamais découpé en nom et prénom, comme chez
    Sporthive et Chronoweb. Le binôme « A / B » reste entier pour #895."""
    individuel, relais = _resultats(EPREUVE_566, "spaycific-races-2025")[:2]

    assert relais.athlete_name == "MENARDAIS FERDINAND / COMPAIN LENA"
    assert relais.athlete_firstname == ""
    assert individuel.athlete_firstname != ""


def test_build_result_team_name_with_parenthesised_members_kept_whole():
    """Page live 559 (`isTeam`) : « CMTRI 4 (Mahé Gilbert - Nelson Jerolon) »."""
    resultat = chronoplace._build_result(
        {"position": "1", "nom": "CMTRI 4 (Mahé Gilbert - Nelson Jerolon)", "temps": "01:00:00"},
        url="u", event_name="E", event_type="bike-and-run", event_date=None, is_team=True,
    )

    assert resultat.athlete_name == "CMTRI 4 (Mahé Gilbert - Nelson Jerolon)"
    assert resultat.athlete_firstname == ""


def test_epreuve_results_team_name_falls_back_on_club_column():
    """#992, page 551 : épreuve `isTeam` dont la colonne « Équipe » est vide et
    dont l'identité est publiée dans « Club ». Elle devient le nom d'équipe,
    sans rester en club (ce n'en est pas un)."""
    resultats = _resultats(EPREUVE_551, "vetathlon-de-la-colmont-2025")

    assert [r.athlete_name for r in resultats] == [
        "ANTHONY-EMELINE", "TOSSEN Franck", "LES POTOS FORET MORLIER",
    ]
    assert all(r.athlete_firstname == "" for r in resultats)
    assert all(r.club == "" for r in resultats)
    assert resultats[0].raw_data["club"] == "ANTHONY-EMELINE"


def test_epreuve_results_logs_nameless_rows(caplog):
    html = EPREUVE_551.replace("<td>ANTHONY-EMELINE</td>", "<td></td>")

    with caplog.at_level(logging.WARNING, logger=chronoplace.__name__):
        resultats = _resultats(html, "vetathlon-de-la-colmont-2025")

    assert resultats[0].athlete_name == ""
    assert "1 ligne(s) sans nom" in caplog.text


def test_epreuve_results_is_team_du_snapshot():
    """24 h VTT : `isTeam:true`, aucune colonne catégorie — le relais vient du snapshot."""
    resultats = _resultats(EPREUVE_493, "24h-vtt-de-cergy-2025")

    assert all(r.is_relay for r in resultats)
    assert resultats[0].athlete_name == "CREPHAISSON"
    assert resultats[0].category == ""
    assert resultats[0].gender == ""


def test_epreuve_results_duree_superieure_a_24h():
    assert _resultats(EPREUVE_493, "24h-vtt-de-cergy-2025")[1].total_time == "24:00:13"


def test_epreuve_results_raw_data_conserve_toutes_les_cellules():
    """`nb_tours` et `ecart` ne sont ni temps ni split : ils ne vivent que là."""
    relais = _resultats(EPREUVE_566, "spaycific-races-2025")[1]

    assert relais.raw_data["nb_tours"] == "15"
    assert relais.raw_data["ecart"] == "+5:16"
    assert relais.raw_data["temps"] == "02:05:37"


def test_build_result_sans_colonne_dossard():
    """Certaines épreuves n'affichent pas le dossard : pas de KeyError, champ vide."""
    resultat = chronoplace._build_result(
        {"position": "1", "nom": "ONICOACH", "temps": "05:54:28"},
        url="u", event_name="E", event_type="triathlon", event_date=None, is_team=True,
    )

    assert resultat.bib_number == ""
    assert resultat.club == ""
    assert resultat.rank_overall == 1
    assert resultat.is_relay is True


URL_494 = "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494"

# L'ordre compte : « /classement/spaycific-races-2025 » est aussi un préfixe des URLs
# d'épreuve, il doit donc rester en dernier (FakeClient prend le premier motif qui matche).
PAGES_SPAYCIFIC = {
    "/epreuve/494": EPREUVE_494,
    "/epreuve/566": EPREUVE_566,
    "/recherche": RECHERCHE_2025,
    "/classement/spaycific-races-2025": EPREUVE_494,  # forme sans /epreuve/<id>
}


def _client_factice(monkeypatch, pages=None, defaut=None):
    client = FakeClient(pages if pages is not None else dict(PAGES_SPAYCIFIC), defaut)
    monkeypatch.setattr(chronoplace.httpx, "Client", lambda *a, **k: client)
    return client


def test_scrape_event_all_importe_toutes_les_epreuves_de_levenement(monkeypatch):
    """Un seul lien du Sheet couvre le triathlon ET le swimrun de Spay'cific."""
    client = _client_factice(monkeypatch)

    resultats = chronoplace.scrape_event_all(URL_494)

    assert len(resultats) == 6  # 3 lignes de fixture par épreuve
    assert {r.event_type for r in resultats} == {"triathlon-s", "swimrun"}
    assert client.calls == [
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494?perPage=100&page=1",
        "https://www.chronoplace.fr/recherche?module=classement&annee=2025&categorie=12",
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494?perPage=100&page=2",
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/566?perPage=100&page=1",
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/566?perPage=100&page=2",
    ]


def _page_n(n: int) -> str:
    """La fixture 494 telle que le site la sert pour `page=n` (snapshot `paginators`), un
    coureur renommé : deux pages identiques seraient la même page relue."""
    name = chronoplace._parse_table(EPREUVE_494)[0]["nom"].split()[0]
    return EPREUVE_494.replace("&quot;page&quot;:1", f"&quot;page&quot;:{n}").replace(name, f"{name}{n}")


def _end_page(n: int) -> str:
    """Page hors limite (sondée le 23/12/2026) : le composant reste, sans `<table>`."""
    return f"""<div wire:snapshot='{{"data": {{"paginators": [{{"page": {n}}}, {{"s": "arr"}}]}}}}'></div>"""


def _pages_paginees(page_2):
    return {
        "494?perPage=3&page=2": page_2,
        "494?perPage=3&page=3": _end_page(3),
        "566?perPage=3&page=2": _end_page(2),
        "/epreuve/494": EPREUVE_494,
        "/epreuve/566": EPREUVE_566,
        "/recherche": RECHERCHE_2025,
    }


def test_scrape_event_all_pagine_jusqu_a_une_page_vide(monkeypatch):
    monkeypatch.setattr(chronoplace, "_PAGE_SIZE", 3)
    client = _client_factice(monkeypatch, _pages_paginees(_page_n(2)))

    resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert trace.failures == []
    assert len(resultats) == 9  # 494 : pages 1 et 2 ; 566 : page 1
    pages = [c for c in client.calls if "/epreuve/494" in c]
    assert [c.rsplit("page=", 1)[1] for c in pages] == ["1", "2", "3"]


def test_pagination_s_arrete_quand_le_site_sert_une_autre_page(monkeypatch, caplog):
    """`page` ignoré : le site rend toujours la page 1, on n'empile pas les doublons."""
    monkeypatch.setattr(chronoplace, "_PAGE_SIZE", 3)
    client = _client_factice(monkeypatch, _pages_paginees(EPREUVE_494))

    with caplog.at_level(logging.WARNING, logger=chronoplace.logger.name):
        resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert trace.failures == []
    assert len(resultats) == 6
    assert len([c for c in client.calls if "/epreuve/494" in c]) == 2
    assert "page 1 au lieu de la page 2" in caplog.text


def test_pagination_met_l_epreuve_en_echec_sur_une_page_sans_classement(monkeypatch):
    """Une page de maintenance en 200 n'est pas la fin du classement."""
    monkeypatch.setattr(chronoplace, "_PAGE_SIZE", 3)
    _client_factice(monkeypatch, _pages_paginees("<html><body>Maintenance</body></html>"))

    resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert len(resultats) == 3  # 566 seule
    assert [f["heat_slug"] for f in trace.failures] == ["494"]


def test_pagination_au_plafond_met_l_epreuve_en_echec(monkeypatch):
    monkeypatch.setattr(chronoplace, "_PAGE_SIZE", 3)
    monkeypatch.setattr(chronoplace, "_MAX_PAGES", 2)
    _client_factice(monkeypatch, _pages_paginees(_page_n(2)))

    resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert len(resultats) == 3  # 566 seule
    assert [f["heat_slug"] for f in trace.failures] == ["494"]
    assert "plafond de 2 pages" in trace.failures[0]["reason"].lower()


def _bare_page(first: int, count: int, misaligned: int | None = None) -> str:
    """Tableau nu : une ligne par dossard, `misaligned` avec une cellule de trop."""
    rows = "".join(
        f"<tr><td>{n}</td><td>Coureur {n}</td>{'<td>?</td>' if n == misaligned else ''}</tr>"
        for n in range(first, first + count)
    )
    return (
        "<table><thead><tr><th wire:click=\"sortBy('dossard')\">D</th>"
        f"<th wire:click=\"sortBy('nom')\">N</th></tr></thead><tbody>{rows}</tbody></table>"
    )


@pytest.mark.parametrize("page_1, last_page", [
    (_bare_page(1, 100, misaligned=50), _end_page(3)),
    (_bare_page(1, 60), _end_page(3)),
    (_bare_page(1, 100), _bare_page(101, 5)),
], ids=["misaligned-row", "lowered-cap", "repeated-page"])
def test_more_pages_stops_on_an_empty_or_already_seen_page(page_1, last_page):
    page_2 = _bare_page(101, 5)
    client = FakeClient({"&page=2": page_2, "&page=3": last_page})

    assert chronoplace._more_pages(client, "ev", "1", page_1) == [page_2]
    assert len(client.calls) == 2


def test_scrape_event_all_date_cherchee_une_seule_fois(monkeypatch):
    """La date est celle de l'événement : une requête d'annuaire, pas une par épreuve."""
    from datetime import date

    client = _client_factice(monkeypatch)

    resultats = chronoplace.scrape_event_all(URL_494)

    assert len([c for c in client.calls if "/recherche" in c]) == 1
    assert all(r.event_date == date(2025, 9, 21) for r in resultats)


def test_scrape_event_all_source_url_est_canonique_par_epreuve(monkeypatch):
    """`source_url` = URL canonique de l'épreuve — clé de cache TTL par sous-unité (#195)."""
    _client_factice(monkeypatch)

    resultats = chronoplace.scrape_event_all(URL_494)

    urls = {r.source_url for r in resultats}
    assert urls == {
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494?perPage=all",
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/566?perPage=all",
    }


def test_scrape_event_all_url_sans_epreuve_resout_lid_dabord(monkeypatch):
    """La redirection du site perd la query string : `?perPage=100` serait ignoré."""
    client = _client_factice(monkeypatch)

    resultats = chronoplace.scrape_event_all(
        "https://www.chronoplace.fr/classement/spaycific-races-2025"
    )

    assert len(resultats) == 6
    assert client.calls[0] == "https://www.chronoplace.fr/classement/spaycific-races-2025"
    assert client.calls[1] == (
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494?perPage=100&page=1"
    )


def test_scrape_event_all_slug_obsolete_leve(monkeypatch):
    """Lien mort du Sheet (`spay-swimrun-2025`) : erreur explicite, pas de silence."""
    _client_factice(monkeypatch, pages={})

    with pytest.raises(ValueError, match="slug obsolète ou épreuve retirée"):
        chronoplace.scrape_event_all(
            "https://www.chronoplace.fr/classement/spay-swimrun-2025/epreuve/566"
        )


def test_scrape_event_all_epreuve_soeur_en_echec_est_ignoree(monkeypatch):
    """Une sœur qui tombe ne doit pas emporter l'épreuve demandée."""
    pages = dict(PAGES_SPAYCIFIC)
    pages["/epreuve/566"] = FakeResponse("", 500)
    _client_factice(monkeypatch, pages=pages)

    resultats = chronoplace.scrape_event_all(URL_494)

    assert len(resultats) == 3
    assert {r.event_type for r in resultats} == {"triathlon-s"}


def test_resolve_epreuve_id_sans_composant(monkeypatch):
    client = FakeClient({"/classement/": "<html><body>vide</body></html>"})

    with pytest.raises(ValueError, match="Aucune épreuve"):
        chronoplace._resolve_race_id(client, "spaycific-races-2025")


def test_registry_detecte_le_provider():
    from app.scrapers import registry

    assert registry.detect_provider(URL_494) == "chronoplace"
    assert registry.detect_provider("https://chronoplace.fr/classement/x/epreuve/1") == (
        "chronoplace"
    )


def test_registry_expose_chronoplace_comme_ciblable():
    """`provider_names()` alimente la validation de `--provider` en CLI."""
    from app.scrapers import registry

    assert "chronoplace" in registry.provider_names()


def test_registry_nattrape_pas_les_autres_hosts():
    from app.scrapers import registry

    assert registry.detect_provider("https://www.klikego.com/resultats/x/1") != "chronoplace"


# ── scrape_event_fanout — cache TTL par épreuve (épique #195) ────────────────


URL_494_CANONICAL = (
    "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494?perPage=all"
)
URL_566_CANONICAL = (
    "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/566?perPage=all"
)


def test_epreuve_source_url_est_absolue_et_porte_perpage_all():
    """La clé de cache TTL et le `source_url` du ScrapedResult doivent être identiques."""
    assert chronoplace._race_source_url("spaycific-races-2025", "494") == URL_494_CANONICAL


def test_scrape_event_fanout_nominal_returns_trace(monkeypatch):
    """Fan-out sans cache_probe : 2 épreuves énumérées, 2 scrapées, trace pleine."""
    _client_factice(monkeypatch)

    resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert trace.heats_enumerated == 2
    assert trace.heats_cached == 0
    assert trace.heats_imported == 0  # dérivé côté import_service
    assert trace.failures == []
    assert trace.cached_urls == []
    assert len(resultats) == 6  # 3 lignes de fixture par épreuve


def test_scrape_event_fanout_cache_probe_skips_epreuves(monkeypatch):
    """`cache_probe` renvoyant True pour 566 → seul 494 est scrapé, 566 est comptée cachée."""
    client = _client_factice(monkeypatch)

    def probe(sub_url: str) -> bool:
        return "/epreuve/566" in sub_url

    resultats, trace = chronoplace.scrape_event_fanout(URL_494, cache_probe=probe)

    assert trace.heats_enumerated == 2
    assert trace.heats_cached == 1
    assert trace.cached_urls == [URL_566_CANONICAL]
    assert trace.failures == []
    # Seule l'épreuve 494 a été GETée (plus l'annuaire pour la date).
    assert not any("/epreuve/566" in c for c in client.calls)
    # Toutes les lignes viennent de l'épreuve 494 (triathlon-s), 566 étant sautée.
    assert {r.event_type for r in resultats} == {"triathlon-s"}


def test_scrape_event_fanout_epreuve_failure_est_isolee(monkeypatch, caplog):
    """Une épreuve qui lève ne casse pas les autres — la cause est dans trace.failures."""
    pages = dict(PAGES_SPAYCIFIC)
    pages["/epreuve/566"] = FakeResponse("", 500)
    _client_factice(monkeypatch, pages=pages)

    with caplog.at_level(logging.WARNING, logger="app.scrapers.chronoplace"):
        resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert trace.heats_enumerated == 2
    assert len(trace.failures) == 1
    assert trace.failures[0]["heat_slug"] == "566"
    assert "500" in trace.failures[0]["reason"]
    # L'autre épreuve reste importée (3 lignes de fixture 494).
    assert len(resultats) == 3
    assert any("566" in rec.message for rec in caplog.records)


def test_scrape_event_fanout_aucune_epreuve_soeur(monkeypatch):
    """Une page sans onglets sœurs : une seule épreuve énumérée, aucune erreur."""
    # Le HTML de l'épreuve demandée n'expose aucun lien vers une sœur (le
    # `<div class="flex flex-wrap">` est stripé) — seule 494 est vue.
    html_sans_soeurs = EPREUVE_494.replace(
        '<a href="/classement/spaycific-races-2025/epreuve/566">SwimRun</a>', ""
    )
    pages = {
        "/epreuve/494": html_sans_soeurs,
        "/recherche": RECHERCHE_2025,
    }
    _client_factice(monkeypatch, pages=pages)

    resultats, trace = chronoplace.scrape_event_fanout(URL_494)

    assert trace.heats_enumerated == 1
    assert trace.heats_cached == 0
    assert trace.failures == []
    assert len(resultats) == 3


def test_scrape_event_fanout_on_heat_start_non_notifie_pour_les_cachees(monkeypatch):
    """`on_heat_start` : une notification par épreuve **effectivement scrapée**.

    Sans quoi la progression côté front sauterait des indices sur un ré-import
    majoritairement caché (« épreuve 2/2 » alors qu'on scrape la 1ère).
    """
    _client_factice(monkeypatch)

    def probe(sub_url: str) -> bool:
        return "/epreuve/566" in sub_url

    notifications: list[tuple[str, str, int, int]] = []

    def on_heat_start(sub_id: str, sub_label: str, index: int, total: int) -> None:
        notifications.append((sub_id, sub_label, index, total))

    chronoplace.scrape_event_fanout(URL_494, cache_probe=probe, on_heat_start=on_heat_start)

    # 1 épreuve à scraper (494), pas 2 : le total est celui des à-scraper.
    assert len(notifications) == 1
    sub_id, _label, index, total = notifications[0]
    assert sub_id == "494"
    assert index == 1
    assert total == 1


def test_registry_rend_la_trace_avec_les_resultats(monkeypatch):
    """La trace rendue par `ChronoplaceProvider` alimente les 5 compteurs de `fanout_counters`."""
    from app.scrapers import registry

    _client_factice(monkeypatch)
    provider = registry.get_provider(URL_494)
    assert isinstance(provider, registry.ChronoplaceProvider)

    _, trace = provider.scrape_event_all(URL_494)

    assert trace is not None
    assert trace.heats_enumerated == 2
    assert trace.failures == []


def test_chronoplace_provider_single_heat_scrapes_every_race_without_probe(monkeypatch):
    """`single_heat=True` (#698) ne cible **pas** une épreuve : Chronoplace n'a pas
    de sélecteur dans l'URL, et le contrat historique rend toutes les épreuves
    de l'événement. Seuls la sonde de cache et le suivi par épreuve tombent
    (#1120) : la trace dit quelle épreuve a échoué (#1911)."""
    from app.scrapers.base import FanoutTrace
    from app.scrapers.registry import ChronoplaceProvider

    appels: list[dict] = []

    def fanout(url, **kwargs):
        appels.append(kwargs)
        return ["r494"], FanoutTrace(heats_enumerated=2, failures=[{"heat_slug": "495", "reason": "503"}])

    monkeypatch.setattr(chronoplace, "scrape_event_fanout", fanout)

    provider = ChronoplaceProvider()
    results, trace = provider.scrape_event_all(URL_494, single_heat=True)

    assert results == ["r494"]
    assert appels == [{}]
    assert trace.failures == [{"heat_slug": "495", "reason": "503"}]


def test_relay_named_teammates_are_split_at_import(db_session):
    """#895 : « MENARDAIS FERDINAND / COMPAIN LENA » est composée ; « LE BOZEC HENRI »
    l'est aussi depuis que la particule situe le nom (#1237)."""
    from datetime import date

    from app.repositories import athlete_repository
    from app.services import import_persistence

    resultats = _resultats(EPREUVE_566, "spaycific-races-2025", date(2025, 9, 21))
    import_persistence.persist_results(db_session, "https://exemple/url-demandee", resultats)

    menardais = athlete_repository.get_by_identity_keys(db_session, "MENARDAIS", "FERDINAND")
    (participation,) = menardais.participations
    assert [(a.nom, a.prenom) for a in participation.teammates] == [
        ("MENARDAIS", "FERDINAND"), ("COMPAIN", "LENA"),
    ]
    le_bozec = athlete_repository.get_by_identity_keys(db_session, "LE BOZEC", "HENRI")
    (duo,) = le_bozec.participations
    assert [(a.nom, a.prenom) for a in duo.teammates] == [
        ("LE BOZEC", "HENRI"), ("BABINET", "SYLVAIN"),
    ]


# ── Markup de 2026 : l'épreuve sort du `<h1>` (#979) ─────────────────────────

#: Relevé sur `spaycific-races-2025/epreuve/494` le 2026-09-28 : le `<h1>` ne porte
#: plus que l'événement, l'épreuve passe dans un `<h2>` et `analyticsContext`.
_MARKUP_2026 = (
    "<html><body>"
    "<h1 class=\"font-display\">Spay'cific Races 2025</h1>"
    "<h2 class=\"font-display\">Classement – Spay'cific Triathlon S</h2>"
    "</body></html>"
)


def test_event_name_qualifies_the_h1_with_the_analytics_epreuve_name():
    assert chronoplace._event_name(
        _MARKUP_2026, "spaycific-races-2025", race="Spay'cific Triathlon S"
    ) == "Spay'cific Races 2025 - Spay'cific Triathlon S"


def test_event_name_falls_back_on_the_h2_without_its_prefix():
    assert chronoplace._event_name(_MARKUP_2026, "spaycific-races-2025") == (
        "Spay'cific Races 2025 - Spay'cific Triathlon S"
    )


def test_event_name_keeps_the_legacy_h1_unchanged():
    """L'ancien `<h1>` porte déjà l'épreuve : elle n'est pas ajoutée deux fois."""
    assert chronoplace._event_name(
        EPREUVE_494, "spaycific-races-2025", race="Spay'cific Triathlon S"
    ) == "Spay'cific Races 2025 - Spay'cific Triathlon S"


def test_sibling_epreuves_of_one_event_never_share_a_course_name():
    """Sitrans Bike & Run de Lèves : cinq épreuves, même date, même type, sortaient
    toutes sous le seul nom d'événement et fusionnaient en une Course."""
    noms = {
        chronoplace._event_name(
            "<html><body><h1>SITRANS Bike &amp; Run de Lèves 2025</h1></body></html>",
            "sitrans-bike-run-de-leves-2025",
            race=epreuve,
        )
        for epreuve in ("Mini poussins", "Poussins", "Pupilles", "Benjamins/Minimes", "Cadets/Juniors/Adultes")
    }

    assert len(noms) == 5



# ── Épreuves au nombre de tours (#993) ──────────────────────────────────────


def _colmont():
    return chronoplace._race_results(
        EPREUVE_551_2026,
        "https://www.chronoplace.fr/classement/vetathlon-de-la-colmont-2025/epreuve/551",
        "vetathlon-de-la-colmont-2025",
        None,
    )


def _spaycific():
    return chronoplace._race_results(
        EPREUVE_566_2026,
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/566",
        "spaycific-races-2025",
        None,
    )


def test_tours_fixes_une_ligne_sous_le_maximum_est_un_abandon():
    """Vétathlon de la Colmont 2025 (551) : 50 équipes à 9 tours, 2 à 5 et 1 à 1.
    Le tour incomplet est le seul signal d'abandon que publie la source : sans
    lui, l'équipe arrêtée après 1 tour sortait finisher, au meilleur temps."""
    resultats = _colmont()
    par_tours = {r.raw_data["nb_tours"]: r for r in resultats}

    assert par_tours["9"].status == ""
    assert par_tours["9"].total_time != ""
    for tours in ("5", "1"):
        abandon = par_tours[tours]
        assert abandon.status == "DNF"
        assert abandon.total_time == ""
        assert abandon.rank_overall is None
    assert not any(r.ranked_by_laps for r in resultats)


def test_duree_fixe_marque_l_epreuve_au_tour_sans_abandon():
    """SwimRun Spay'cific 2025 (566) : tout le monde arrêté vers 2 h, de 9 à 15
    tours. Personne n'abandonne, mais le temps ne mesure pas la performance."""
    resultats = _spaycific()

    assert all(r.ranked_by_laps for r in resultats)
    assert {r.status for r in resultats} == {""}


def test_epreuve_sans_tours_reste_ordinaire():
    resultats = chronoplace._race_results(
        EPREUVE_494,
        "https://www.chronoplace.fr/classement/spaycific-races-2025/epreuve/494",
        "spaycific-races-2025",
        None,
    )

    assert not any(r.ranked_by_laps for r in resultats)
    assert {r.status for r in resultats} == {""}



def test_ambiguous_lap_race_is_left_untouched():
    """Revue de lot 6 : une durée fixe dont un concurrent s'arrête tôt dépasse les
    20 % d'écart de temps, sans être pour autant à tours fixés (peu de lignes au
    maximum). Déclarer DNF tous ceux sous le maximum y effacerait le classement :
    faute d'un signal clair, on ne touche à rien."""
    from app.scrapers.base import ScrapedResult

    def ligne(tours, temps):
        r = ScrapedResult(source_url="u", provider="chronoplace", total_time=temps, rank_overall=1)
        r.raw_data = {"nb_tours": str(tours)}
        return r

    resultats = [ligne(15, "02:00:20"), ligne(13, "02:01:00"), ligne(12, "02:00:30"),
                 ligne(11, "02:01:03"), ligne(3, "00:30:00")]

    chronoplace._apply_lap_format(resultats, "spaycific")

    assert {r.status for r in resultats} == {""}
    assert not any(r.ranked_by_laps for r in resultats)
    assert all(r.total_time for r in resultats)

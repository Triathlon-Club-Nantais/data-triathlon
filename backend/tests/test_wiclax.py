"""
Tests unitaires pour scrapers/wiclax.py (sans réseau).

Couvre les helpers purs de parsing XML : extraction bib/nom, parsing d'un
compétiteur (formats Competitor et ChronoSmetron E/R), mapping des segments
(<Segments>) vers les index sN, et remplissage des splits depuis un <R>.
"""
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.scrapers import registry
from app.scrapers.base import ScrapedResult
from app.scrapers.classify import classify_event_type
from app.scrapers.wiclax import (
    _clax_url,
    _competitor_status,
    _fill_er_splits,
    _find_glive_url,
    _find_wiclax_link,
    _get_competitor_bib,
    _get_competitor_fullname,
    _heat_split_map,
    _parse_competitor,
    _resolve_to_wiclax_url,
    _segment_chain,
    scrape_event_all,
)
from app.services.mapping import build_splits

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(nom: str) -> str:
    return (FIXTURES / nom).read_text(encoding="utf-8")


def _el(xml: str) -> ET.Element:
    return ET.fromstring(xml)


def _segments(s_elems: str) -> list[ET.Element]:
    """Liste des <S> d'un bloc <Segments> construit à la volée."""
    return list(ET.fromstring(f"<Segments>{s_elems}</Segments>"))


def test_classify_event_type():
    assert classify_event_type("Triathlon L") == "triathlon-l"
    assert classify_event_type("Triathlon M") == "triathlon-m"
    assert classify_event_type("Sprint de la Roche") == "triathlon-s"
    assert classify_event_type("Ironman France") == "triathlon-xl"
    assert classify_event_type("Duathlon") == "duathlon"


def test_get_competitor_bib():
    assert _get_competitor_bib(_el('<Competitor Bib="42"/>')) == "42"
    assert _get_competitor_bib(_el('<E d="6159"/>')) == "6159"
    assert _get_competitor_bib(_el("<E/>")) == ""


def test_get_competitor_fullname_competitor_format():
    comp = _el('<Competitor Name="DUPONT" FirstName="Jean"/>')
    assert _get_competitor_fullname(comp) == "Jean DUPONT"


def test_get_competitor_fullname_e_format_nbsp():
    """Format E : nom dans n=, espace insécable normalisé."""
    comp = _el('<E n="Jean DUPONT"/>')
    assert _get_competitor_fullname(comp) == "Jean DUPONT"


def test_parse_competitor_standard_format():
    comp = _el(
        '<Competitor Bib="42" Name="DUPONT" FirstName="Jean" Club="TCN" '
        'Category="S3H" Gender="M" Rank="5" Time="01:59:00"/>'
    )
    r = _parse_competitor(comp, "http://x", "Triathlon de la Roche", "triathlon-m")
    assert r.bib_number == "42"
    assert r.athlete_name == "DUPONT"
    assert r.athlete_firstname == "Jean"
    assert r.club == "TCN"
    assert r.category == "S3H"
    assert r.gender == "M"
    assert r.rank_overall == 5
    assert r.total_time == "01:59:00"
    assert r.event_type == "triathlon-m"
    assert r.is_relay is False


def test_parse_competitor_e_format_with_parcours():
    """Format ChronoSmetron E : p= donne la discipline (prioritaire).

    Le dossard affiché est `v` (dossard réel) et non `d` (id interne/numéroté par
    vague). Le rang n'est PAS porté par `v` : ChronoSmetron ne stocke pas le rang
    dans le fichier (il est calculé au tri par scrape_event_all)."""
    comp = _el('<E d="6159" c="TCN" ca="S3H" x="M" v="3" p="Triathlon L"/>')
    r = _parse_competitor(comp, "http://x", "Event générique", "triathlon")
    assert r.bib_number == "3"             # v = dossard réel (pas d=6159)
    assert r.club == "TCN"
    assert r.category == "S3H"
    assert r.gender == "M"
    assert r.rank_overall is None          # rang absent du <E> → calculé au tri
    assert r.event_type == "triathlon-l"   # détecté depuis p="Triathlon L"
    assert r.is_relay is False


def test_parse_competitor_relay_detected():
    comp = _el('<E d="10" p="Relais S"/>')
    r = _parse_competitor(comp, "http://x", "Event", "triathlon")
    assert r.is_relay is True


def test_parse_competitor_event_name_qualified_by_parcours():
    """Issue #21 : le nom de course est qualifié par le parcours `p`.

    Deux parcours de même type (S-Open / S-Open Femmes → triathlon-s) doivent
    produire des noms de course distincts, sinon ils fusionnent en une seule
    Course (collisions de dossards → participants manquants, rangs dupliqués)."""
    comp = _el('<E d="5001" x="F" ca="S2F" v="12" p="S-Open Femmes"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de Vertou 2026", "triathlon")
    assert r.event_type == "triathlon-s"
    assert r.event_name == "Triathlon de Vertou 2026 - S-Open Femmes"


def test_parse_competitor_no_parcours_keeps_root_name():
    """Sans parcours `p`, le nom de course reste le nom racine de l'épreuve."""
    comp = _el('<E d="9999" n="ASPTT NANTES TRI"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de Vertou 2026", "triathlon")
    assert r.event_name == "Triathlon de Vertou 2026"


def test_parse_competitor_event_type_suit_le_sport_de_l_epreuve():
    """Le sport vient du nom d'épreuve, la taille du parcours.

    Les parcours ChronoWest ne nomment pas le sport (« S Duo », « M Solo ») : les
    classer seuls faisait retomber le classifieur sur son défaut `triathlon` et un
    swimrun était importé en triathlon-s.
    """
    comp = _el('<E d="1" n="LES PHELIPOPOV ." x="X" ca="V4" p="S Duo"/>')
    r = _parse_competitor(comp, "http://x", "RED OUF Swimrun 2026", "swimrun")
    assert r.event_type == "swimrun-s"
    assert r.event_name == "RED OUF Swimrun 2026 - S Duo"


def test_parse_competitor_course_annexe_garde_son_sport():
    """#941 : un trail d'un « Triathlon de X » reste un trail."""
    comp = _el('<E d="1" n="A B" x="M" p="Trail 12 km"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de Rumilly", "triathlon")
    assert r.event_type == "trail"
    assert r.event_name == "Triathlon de Rumilly - Trail 12 km"


def test_parse_competitor_event_type_parcours_nommant_le_sport():
    """Non-régression ChronoSmetron : un parcours qui nomme le sport reste prioritaire."""
    comp = _el('<E d="6159" v="3" p="Triathlon L"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de la Roche", "triathlon")
    assert r.event_type == "triathlon-l"


def test_parse_competitor_event_type_parcours_autre_sport():
    """Un parcours d'un autre sport dans une épreuve triathlon garde sa discipline."""
    comp = _el('<E d="7" v="7" p="Duathlon jeunes"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de Vertou 2026", "triathlon")
    assert r.event_type == "duathlon"


def test_parse_competitor_event_type_relais_chronosmetron_non_regression():
    """Non-régression ChronoSmetron (production) : parcours `Relais S`.

    Ce parcours ne nomme pas le sport — seul le nom d'épreuve qualifié
    (« Triathlon de la Roche - Relais S ») porte l'information « triathlon ».
    C'est justement le genre de cas visé par le changement de classification
    sur le nom qualifié (issue #21 / RED OUF) : si `classify.py` ou
    `utils.qualify_event_name` régresse, ce parcours dériverait silencieusement
    en production sans qu'aucun autre test ne le détecte.
    """
    comp = _el('<E d="10" p="Relais S"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de la Roche", "triathlon")
    assert r.event_type == "triathlon-s"


def test_parse_competitor_event_type_6_9_ans_chronosmetron_non_regression():
    """Non-régression ChronoSmetron (production) : parcours `6-9 Ans`.

    Comme « Relais S » ci-dessus, ce parcours ne nomme aucun sport : sans le
    nom d'épreuve qualifié, le classifieur n'a aucun indice de discipline. Le
    résultat attendu est le triathlon nu (sans taille), car « 6-9 Ans » ne
    porte pas non plus d'information de format.
    """
    comp = _el('<E d="11" p="6-9 Ans"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon de la Roche", "triathlon")
    assert r.event_type == "triathlon"


def test_scrape_event_all_same_type_parcours_distinct_courses(monkeypatch):
    """Issue #21 : deux parcours de même type avec dossards en collision restent
    des épreuves distinctes (noms de course différents) au lieu de fusionner."""
    xml = _event_xml(
        competitors=(
            '<E d="5001" n="Alice WIN" x="F" ca="S2F" v="1" p="S-Open Femmes"/>'
            '<E d="6001" n="Bob RUN" x="M" ca="S3M" v="1" p="S-Open"/>'
        ),
        results=(
            '<R d="5001" t="01:05:00"/>'
            '<R d="6001" t="00:58:00"/>'
        ),
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon de Vertou 2026", "triathlon", None),
    )
    results = scrape_event_all("http://x")
    by_name = {r.event_name for r in results}
    # Même dossard v="1" dans deux parcours → deux noms de course distincts,
    # sinon la déduplication (course_id, bib) fait disparaître un participant.
    assert by_name == {
        "Triathlon de Vertou 2026 - S-Open Femmes",
        "Triathlon de Vertou 2026 - S-Open",
    }
    # Chaque parcours a son propre 1er (rang calculé au tri par parcours).
    assert all(r.rank_overall == 1 for r in results)


def test_a_parcours_published_with_an_indiv_twin_is_a_team_course(monkeypatch):
    """#1213, Raid de la Loire 2026 : « Tri-Kayak » classe les équipes, « Tri-Kayak
    - Indiv » leurs équipiers un par un (club = nom de l'équipe). #1220 : ce jumeau
    n'est pas une épreuve, il nomme les équipiers de chaque équipe."""
    xml = _event_xml(
        competitors=(
            '<E d="1" n="PEPIFOLIES SQUAD" ca="TP" v="1" p="Tri-Kayak"/>'
            '<E d="3" n="LES AUTRES" ca="TP" v="3" p="Tri-Kayak"/>'
            '<E d="1001" n="CATINON Nicolas" x="M" ca="S4M" v="1001" c="PEPIFOLIES SQUAD" p="Tri-Kayak - Indiv"/>'
            '<E d="1002" n="PEPIN Léa" x="F" ca="S4F" v="1002" c="Pepifolies Squad" p="Tri-Kayak - Indiv"/>'
            '<E d="1003" n="SEUL Paul" x="M" ca="S4M" v="1003" c="LES AUTRES" p="Tri-Kayak - Indiv"/>'
            '<E d="2" n="SOLO" x="M" ca="S4M" v="2" p="Trail"/>'
        ),
        results=('<R d="1" t="03:05:00"/><R d="3" t="03:10:00"/><R d="2" t="01:00:00"/>'),
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Raid de la Loire", "triathlon", None),
    )

    results = scrape_event_all("http://x")

    assert [(r.event_name, r.athlete_name, r.is_relay, r.teammates) for r in results] == [
        ("Raid de la Loire - Tri-Kayak", "PEPIFOLIES SQUAD", True, (("CATINON", "Nicolas"), ("PEPIN", "Léa"))),
        # Un seul équipier publié : pas un relais composable, la ligne reste entière.
        ("Raid de la Loire - Tri-Kayak", "LES AUTRES", True, None),
        ("Raid de la Loire - Trail", "SOLO", False, None),
    ]


def test_an_indiv_twin_without_spaces_around_the_dash_names_the_teammates(monkeypatch):
    """#1253, Triathlon Sud Vendée 2026 : « Relais S » et son jumeau « Relais S-Indiv »."""
    xml = _event_xml(
        competitors=(
            '<E d="1" n="LES MOUETTES" ca="EQX" v="1" p="Relais S"/>'
            '<E d="1001" n="MARTIN Jean" x="M" ca="S4M" v="1001" c="LES MOUETTES" p="Relais S-Indiv"/>'
            '<E d="1002" n="DURAND Anne" x="F" ca="S4F" v="1002" c="LES MOUETTES" p="Relais S-Indiv"/>'
        ),
        results='<R d="1" t="01:05:00"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Sud Vendée", "triathlon", None),
    )

    results = scrape_event_all("http://x")

    assert [(r.event_name, r.is_relay, r.teammates) for r in results] == [
        ("Triathlon Sud Vendée - Relais S", True, (("MARTIN", "Jean"), ("DURAND", "Anne"))),
    ]
    # Matched by club, that club is the team name, not a member's club (#1906).
    assert results[0].teammate_clubs is None


def test_an_indiv_twin_without_club_names_the_teammates_by_bib_prefix(monkeypatch):
    """#1262, Triathlon Sud Vendée 2026 : le club des équipiers est vide, l'équipe
    431 nomme ses équipiers 4311, 4312, 4313 (son dossard suivi d'un chiffre)."""
    xml = _event_xml(
        competitors=(
            '<E d="431" n="LES MOUETTES" ca="EQX" v="431" p="Relais S"'
            ' ip2="Jean MARTIN" ip3="Anne DURAND" ip4="Paul PETIT"/>'
            '<E d="432" n="LES GOELANDS" ca="EQX" v="432" p="Relais S"/>'
            '<E d="4311" n="MARTIN&#160;Jean" x="M" ca="S4M" v="4311" p="Relais S-Indiv"/>'
            '<E d="4312" n="DURAND&#160;Anne" x="F" ca="S4F" v="4312" p="Relais S-Indiv"/>'
            '<E d="4313" n="PETIT&#160;Paul" x="M" ca="S4M" v="4313" p="Relais S-Indiv"/>'
            '<E d="4321" n="SEUL&#160;Luc" x="M" ca="S4M" v="4321" p="Relais S-Indiv"/>'
        ),
        results='<R d="431" t="01:05:00"/><R d="432" t="01:10:00"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Sud Vendée", "triathlon", None),
    )

    results = scrape_event_all("http://x")

    assert [(r.athlete_name, r.is_relay, r.teammates) for r in results] == [
        ("LES MOUETTES", True, (("MARTIN", "Jean"), ("DURAND", "Anne"), ("PETIT", "Paul"))),
        # Un seul équipier publié : la ligne reste entière.
        ("LES GOELANDS", True, None),
    ]


def test_an_indiv_twin_names_the_teammates_by_internal_id_prefix(monkeypatch):
    """#1269, Relais M de Sud Vendée 2026 : la vague préfixe l'identifiant interne
    `d` (équipe 5431, équipiers 54311 à 54313) et le dossard affiché ne suit plus
    la règle (équipe 431, équipiers 51311 à 51313)."""
    xml = _event_xml(
        competitors=(
            '<E d="5431" n="LES MOUETTES" ca="EQX" v="431" p="Relais M"/>'
            '<E d="54311" n="MARTIN&#160;Jean" x="M" ca="S4M" v="51311" p="Relais M-Indiv"/>'
            '<E d="54312" n="DURAND&#160;Anne" x="F" ca="S4F" v="51312" p="Relais M-Indiv"/>'
            '<E d="54313" n="PETIT&#160;Paul" x="M" ca="S4M" v="51313" p="Relais M-Indiv"/>'
        ),
        results='<R d="5431" t="02:05:00"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Sud Vendée", "triathlon", None),
    )

    results = scrape_event_all("http://x")

    assert [(r.bib_number, r.teammates) for r in results] == [
        ("431", (("MARTIN", "Jean"), ("DURAND", "Anne"), ("PETIT", "Paul"))),
    ]
    # Matched by id, each member's club is their own (#1906).
    assert results[0].teammate_clubs == ("", "", "")


def test_a_parcours_of_team_categories_is_a_team_course(monkeypatch):
    """Altichrono, lac du Bouchet 2026 : « SWIMRUN S » ne classe que des
    catégories d'équipe (EQX, EQF, EQM), sans mot d'équipe dans le parcours."""
    xml = _event_xml(
        competitors=(
            '<E d="1" n="LES CANARDS" ca="EQX" v="1" p="SWIMRUN S"/>'
            '<E d="2" n="LES PHOQUES" ca="EQF" v="2" p="SWIMRUN S"/>'
            '<E d="3" n="SOLO Jean" x="M" ca="S2" v="3" p="DISTANCE M INDIVIDUEL"/>'
        ),
        results='<R d="1" t="01:05:00"/><R d="2" t="01:10:00"/><R d="3" t="02:10:00"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "TRIATHLON DU LAC DU BOUCHET", "triathlon", None),
    )

    relais = {r.event_name: r.is_relay for r in scrape_event_all("http://x")}

    assert relais == {
        "TRIATHLON DU LAC DU BOUCHET - SWIMRUN S": True,
        "TRIATHLON DU LAC DU BOUCHET - DISTANCE M INDIVIDUEL": False,
    }


# --- Chaîne de segments par parcours (détection via les disc) ----------------


def test_segment_chain_triathlon_skips_laps():
    """Le chemin le plus court (par arête) écarte les tours, garde les totaux."""
    segs = _segments(
        '<S disc="5" ptg1="-999" ptg2="9" pcs="Tri M"/>'   # 0 nat tour 1
        '<S disc="5" ptg1="9" ptg2="0" pcs="Tri M"/>'      # 1 nat tour 2
        '<S disc="5" ptg1="-999" ptg2="0" pcs="Tri M"/>'   # 2 natation TOTAL
        '<S trans="1" ptg1="0" ptg2="1" pcs="Tri M"/>'     # 3 T1
        '<S disc="0" ptg1="1" ptg2="2" pcs="Tri M"/>'      # 4 vélo
        '<S trans="1" ptg1="2" ptg2="3" pcs="Tri M"/>'     # 5 T2
        '<S disc="6" ptg1="3" ptg2="4" pcs="Tri M"/>'      # 6 cap tour 1
        '<S disc="6" ptg1="4" ptg2="999" pcs="Tri M"/>'    # 7 cap tour 2
        '<S disc="6" ptg1="3" ptg2="999" pcs="Tri M"/>'    # 8 course à pied TOTAL
    )
    assert _segment_chain(segs, "Tri M") == [
        (2, "swim"), (3, "transition"), (4, "bike"), (5, "transition"), (8, "run"),
    ]


def test_segment_chain_youth_run_bike_run():
    """Course jeune (sans transition) : course à pied → vélo → course à pied."""
    segs = _segments(
        '<S disc="6" ptg1="-999" ptg2="1" pcs="10-13 Ans"/>'  # 0 CaP1
        '<S disc="0" ptg1="1" ptg2="3" pcs="10-13 Ans"/>'     # 1 Velo
        '<S disc="6" ptg1="3" ptg2="999" pcs="10-13 Ans"/>'   # 2 CaP2
    )
    assert _segment_chain(segs, "10-13 Ans") == [
        (0, "run"), (1, "bike"), (2, "run"),
    ]


def test_segment_chain_filters_by_parcours():
    """Un segment non rattaché au parcours (pcs) est ignoré."""
    segs = _segments(
        '<S disc="6" ptg1="-999" ptg2="1" pcs="10-13 Ans"/>'  # 0 CaP1 jeune
        '<S disc="0" ptg1="1" ptg2="3" pcs="10-13 Ans"/>'     # 1 Velo jeune
        '<S disc="6" ptg1="3" ptg2="999" pcs="10-13 Ans"/>'   # 2 CaP2 jeune
        '<S disc="5" ptg1="-999" ptg2="999" pcs="Triathlon M"/>'  # 3 autre parcours
    )
    assert _segment_chain(segs, "10-13 Ans") == [
        (0, "run"), (1, "bike"), (2, "run"),
    ]


def test_parcours_split_map_triathlon():
    """swim/bike/run → mapping triathlon, pas de surcharge d'event_type."""
    segs = _segments(
        '<S disc="5" ptg1="-999" ptg2="0" pcs="Tri M"/>'   # 0 natation
        '<S trans="1" ptg1="0" ptg2="1" pcs="Tri M"/>'     # 1 T1
        '<S disc="0" ptg1="1" ptg2="2" pcs="Tri M"/>'      # 2 vélo
        '<S trans="1" ptg1="2" ptg2="3" pcs="Tri M"/>'     # 3 T2
        '<S disc="6" ptg1="3" ptg2="999" pcs="Tri M"/>'    # 4 course à pied
    )
    split_map, override = _heat_split_map(segs, "Tri M")
    assert split_map == {"swim": 0, "t1": 1, "bike": 2, "t2": 3, "run": 4}
    assert override is None


def test_parcours_split_map_youth_is_duathlon():
    """course à pied → vélo → course à pied : run1→slot swim, run2→slot run,
    surcharge event_type=duathlon (→ splits course1/bike/course2)."""
    segs = _segments(
        '<S disc="6" ptg1="-999" ptg2="1" pcs="10-13 Ans"/>'  # 0 CaP1
        '<S disc="0" ptg1="1" ptg2="3" pcs="10-13 Ans"/>'     # 1 Velo
        '<S disc="6" ptg1="3" ptg2="999" pcs="10-13 Ans"/>'   # 2 CaP2
    )
    split_map, override = _heat_split_map(segs, "10-13 Ans")
    assert split_map == {"swim": 0, "bike": 1, "run": 2}
    assert override == "duathlon"

    r = ScrapedResult(source_url="http://x", provider="wiclax")
    result_elem = _el('<R s0="00:03:06" s1="00:07:33" s2="00:02:42"/>')
    _fill_er_splits(result_elem, r, split_map)
    assert r.swim_time == "00:03:06"  # CaP1
    assert r.bike_time == "00:07:33"  # Velo
    assert r.run_time == "00:02:42"   # CaP2


def test_fill_er_splits_fallback_no_segments():
    """Sans <Segments>, fallback sur s2/s3/s4/s5/s10."""
    r = ScrapedResult(source_url="http://x", provider="wiclax")
    result_elem = _el(
        '<R s2="00:11:00" s3="00:01:00" s4="01:05:00" s5="00:00:50" s10="00:41:10"/>'
    )
    _fill_er_splits(result_elem, r, {})
    assert r.swim_time == "00:11:00"
    assert r.t1_time == "00:01:00"
    assert r.bike_time == "01:05:00"
    assert r.t2_time == "00:00:50"
    assert r.run_time == "00:41:10"


# --- Statut explicite + hygiène non-finisher ---------------------------------


def test_parse_competitor_explicit_status_dnf():
    """Attribut Status="Abandon" → DNF + hygiène (temps/rangs purgés)."""
    comp = _el(
        '<Competitor Bib="5" Name="DUPONT" FirstName="Jean" '
        'Status="Abandon" Time="01:00:00" Rank="3"/>'
    )
    r = _parse_competitor(comp, "http://x", "Triathlon", "triathlon-s")
    assert r.status == "DNF"
    assert r.total_time == ""
    assert r.rank_overall is None


def test_parse_competitor_no_status_is_empty():
    """Sans marqueur → status="" et temps conservé (heuristique infra)."""
    comp = _el(
        '<Competitor Bib="5" Name="DUPONT" FirstName="Jean" Time="01:00:00" Rank="3"/>'
    )
    r = _parse_competitor(comp, "http://x", "Triathlon", "triathlon-s")
    assert r.status == ""
    assert r.total_time == "01:00:00"
    assert r.rank_overall == 3


def test_competitor_status_real_np_flag_is_dns():
    """Vrai signal Wiclax : flag binaire np="1" sur le <E> → DNS."""
    assert _competitor_status(_el('<E d="7" np="1"/>')) == "DNS"
    assert _competitor_status(_el('<E d="7" np="0"/>')) == ""
    assert _competitor_status(_el('<E d="7"/>')) == ""


def test_parse_competitor_np_flag_dns_hygiene():
    """np="1" sur un <E> → DNS + hygiène (temps/rangs purgés)."""
    comp = _el('<E d="7" v="12" x="M" ca="S3H" Time="01:00:00" np="1"/>')
    r = _parse_competitor(comp, "http://x", "Triathlon", "triathlon-s")
    assert r.status == "DNS"
    assert r.total_time == ""
    assert r.rank_overall is None
    assert r.rank_category is None
    assert r.rank_gender is None


def _event_xml(competitors: str, results: str) -> str:
    """Construit un .clax minimal au format ChronoSmetron E/R."""
    return (
        '<Root><Event Name="Triathlon Test" dt1="2026-06-08"/>'
        f"<Competitors>{competitors}</Competitors>"
        f"<Results>{results}</Results></Root>"
    )


def test_scrape_event_all_er_status_label_in_time_dnf(monkeypatch):
    """Un <R t="Abandon"> (libellé logé dans l'attribut temps) → DNF + hygiène."""
    xml = _event_xml(
        competitors='<E d="11" n="Jean DUPONT" x="M" ca="S3H" v="2"/>',
        results='<R d="11" t="Abandon"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Test", "triathlon-s", None),
    )
    results = scrape_event_all("http://x")
    by_bib = {r.bib_number: r for r in results}  # bib affiché = v (dossard réel)
    assert by_bib["2"].status == "DNF"
    assert by_bib["2"].total_time == ""
    assert by_bib["2"].rank_overall is None


def test_scrape_event_all_er_status_label_in_time_dsq(monkeypatch):
    """Un <R t="Disqualifié"> → DSQ + hygiène."""
    xml = _event_xml(
        competitors='<E d="12" n="Marie BETA" x="F" ca="S2F" v="4"/>',
        results='<R d="12" t="Disqualifié"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Test", "triathlon-s", None),
    )
    results = scrape_event_all("http://x")
    by_bib = {r.bib_number: r for r in results}  # bib affiché = v (dossard réel)
    assert by_bib["4"].status == "DSQ"
    assert by_bib["4"].total_time == ""
    assert by_bib["4"].rank_overall is None


def test_scrape_event_all_er_np_flag_dns(monkeypatch):
    """np="1" sur l'<E> dans le flux épreuve → DNS, même sans <R>."""
    xml = _event_xml(
        competitors='<E d="13" n="Paul GAMMA" x="M" ca="V1H" v="9" np="1"/>',
        results="",
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Test", "triathlon-s", None),
    )
    results = scrape_event_all("http://x")
    by_bib = {r.bib_number: r for r in results}  # bib affiché = v (dossard réel)
    assert by_bib["9"].status == "DNS"
    assert by_bib["9"].total_time == ""
    assert by_bib["9"].rank_overall is None


def test_scrape_event_all_er_finisher_unaffected(monkeypatch):
    """Un finisher normal (R t=temps) conserve temps/rang, status vide."""
    xml = _event_xml(
        competitors='<E d="14" n="Luc DELTA" x="M" ca="S3H" v="1"/>',
        results='<R d="14" t="01:02:03"/>',
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Test", "triathlon-s", None),
    )
    results = scrape_event_all("http://x")
    by_bib = {r.bib_number: r for r in results}  # bib affiché = v (dossard réel)
    assert by_bib["1"].status == ""
    assert by_bib["1"].total_time == "01:02:03"
    assert by_bib["1"].rank_overall == 1  # seul finisher du parcours → 1er au tri


def test_scrape_event_all_youth_run_bike_run_splits(monkeypatch):
    """Régression (Triathlon de la Roche) : course jeune run-bike-run dans le même
    .clax que le triathlon. Les segments sont scopés par parcours (pcs) → le jeune
    lit ses propres sN (s5/s6/s7), est reclassé duathlon, et ses splits sortent en
    course1/bike/course2. Le triathlon adulte reste inchangé."""
    segments = (
        '<S disc="5" ptg1="-999" ptg2="0" pcs="Triathlon M"/>'   # s0 natation
        '<S trans="1" ptg1="0" ptg2="1" pcs="Triathlon M"/>'     # s1 T1
        '<S disc="0" ptg1="1" ptg2="2" pcs="Triathlon M"/>'      # s2 vélo
        '<S trans="1" ptg1="2" ptg2="3" pcs="Triathlon M"/>'     # s3 T2
        '<S disc="6" ptg1="3" ptg2="999" pcs="Triathlon M"/>'    # s4 course à pied
        '<S disc="6" ptg1="-999" ptg2="1" pcs="10-13 Ans"/>'     # s5 CaP1
        '<S disc="0" ptg1="1" ptg2="3" pcs="10-13 Ans"/>'        # s6 Velo
        '<S disc="6" ptg1="3" ptg2="999" pcs="10-13 Ans"/>'      # s7 CaP2
    )
    competitors = (
        '<E d="1" n="Jean ADULTE" x="M" ca="S3M" v="10" p="Triathlon M"/>'
        '<E d="2" n="Paul JOUBERT" x="M" ca="PuM" v="95" p="10-13 Ans"/>'
    )
    results = (
        '<R d="1" t="02:00:00" s0="00:25:00" s1="00:02:00" '
        's2="01:00:00" s3="00:01:00" s4="00:32:00"/>'
        '<R d="2" t="00:13:23" s5="00:03:06" s6="00:07:33" s7="00:02:42"/>'
    )
    xml = (
        '<Root><Event Name="Triathlon de la Roche" dt1="2026-05-24"/>'
        f"<Segments>{segments}</Segments>"
        f"<Competitors>{competitors}</Competitors>"
        f"<Results>{results}</Results></Root>"
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon de la Roche", "triathlon", None),
    )
    by_bib = {r.bib_number: r for r in scrape_event_all("http://x")}

    adulte = by_bib["10"]
    assert adulte.event_type == "triathlon-m"
    assert adulte.swim_time == "00:25:00"
    assert adulte.bike_time == "01:00:00"
    assert adulte.run_time == "00:32:00"
    assert build_splits(adulte) == {
        "swim": "00:25:00", "t1": "00:02:00", "bike": "01:00:00",
        "t2": "00:01:00", "run": "00:32:00",
    }

    paul = by_bib["95"]
    assert paul.total_time == "00:13:23"
    assert paul.event_type == "duathlon"
    assert paul.swim_time == "00:03:06"  # CaP1
    assert paul.bike_time == "00:07:33"  # Velo
    assert paul.run_time == "00:02:42"   # CaP2
    # Étiquetage final via le gabarit duathlon : course1 / bike / course2
    assert build_splits(paul) == {
        "course1": "00:03:06", "bike": "00:07:33", "course2": "00:02:42",
    }


def test_scrape_event_all_er_ranks_computed_by_time(monkeypatch):
    """Régression : le rang général est calculé au TRI par temps, pas lu dans `v`.

    Reproduit le cas réel (Triathlon de la Roche) : `v` = dossard réel, `d` = id
    interne préfixé par vague. Avant correctif, le front affichait `v` comme rang
    (ex. 176 au lieu de 209) et `d` comme dossard (5176 au lieu de 176)."""
    xml = _event_xml(
        competitors=(
            '<E d="5150" n="Alice WIN" x="F" ca="S2F" v="150" p="Triathlon S"/>'
            '<E d="5099" n="Bob MID" x="M" ca="S3M" v="99" p="Triathlon S"/>'
            '<E d="5176" n="Thomas JARRIER" x="M" ca="S2M" v="176" p="Triathlon S"/>'
        ),
        results=(
            '<R d="5150" t="01:05:07"/>'
            '<R d="5099" t="01:20:00"/>'
            '<R d="5176" t="01:40:20"/>'
        ),
    )
    root = ET.fromstring(xml)
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon de la Roche", "triathlon-s", None),
    )
    by_bib = {r.bib_number: r for r in scrape_event_all("http://x")}
    # Dossard affiché = v (dossard réel), pas d (id interne 5xxx)
    assert set(by_bib) == {"150", "99", "176"}
    # Rangs au temps : WIN 1re, MID 2e, JARRIER 3e — indépendant de l'ordre des v
    assert by_bib["150"].rank_overall == 1
    assert by_bib["99"].rank_overall == 2
    assert by_bib["176"].rank_overall == 3
    # JARRIER : 2e homme (MID devant), seul S2M de son sexe → 1er catégorie
    assert by_bib["176"].rank_gender == 2
    assert by_bib["176"].rank_category == 1


# ── Date d'épreuve — le .clax ancien ne porte pas de date ISO ────────────────


def test_clax_event_date_iso():
    """Fichier récent : `dt1` porte la date ISO (cas Roche-sur-Yon 2025)."""
    from datetime import date

    from app.scrapers.wiclax import _clax_event_date

    elem = _el(
        '<Epreuve nom="Triathlon de la Roche 2025" dt1="2025-05-18" '
        'dates="dimanche 18 mai 2025" date="45795"/>'
    )
    assert _clax_event_date(elem) == date(2025, 5, 18)


def test_clax_event_date_french_label_when_no_iso():
    """Fichier ancien : pas de `dt1`, mais `dates` en toutes lettres.

    Cas réels « Triathlon de Montreuil Juigné » (2025) et « Sud Vendée (Sam) »
    (2024), tous deux importés sans date faute de lire ce libellé.
    """
    from datetime import date

    from app.scrapers.wiclax import _clax_event_date

    elem = _el(
        '<Epreuve nom="Triathlon de Montreuil Juigné" '
        'dates="dimanche 1 juin 2025" date="45809"/>'
    )
    assert _clax_event_date(elem) == date(2025, 6, 1)


def test_clax_event_date_ignores_serial_number():
    """Le numéro de série `date` n'est pas une source de vérité.

    Il vaut la date saisie dans le logiciel, parfois fausse (Couëron : sérial
    au 2024-10-01, épreuve réellement courue le 2024-10-06). Sans date lisible,
    on préfère aucune date à une date inventée.
    """
    from app.scrapers.wiclax import _clax_event_date

    assert _clax_event_date(_el('<Epreuve nom="COUËRON DUATHLON" dates="" date="45566"/>')) is None


def test_clax_event_date_absent():
    from app.scrapers.wiclax import _clax_event_date

    assert _clax_event_date(_el('<Epreuve nom="X"/>')) is None


# ── Détection de provider (registre) ─────────────────────────────────────────


def test_registry_detecte_chronowest():
    """chronowest.fr est un déploiement Wiclax/G-Live, pas un moteur inconnu."""
    assert registry.detect_provider(
        "https://chronowest.fr/resultats/trail-des-2-ponts-2026/"
    ) == "wiclax"
    assert registry.detect_provider("https://chronowest.fr/trail-des-2-ponts-2026/") == "wiclax"


def test_registry_hosts_wiclax_existants_inchanges():
    """Non-régression : les hosts déjà supportés restent routés vers wiclax."""
    for url in (
        "https://chronosmetron.wiclax-results.com/Triathlon%20de%20la%20Roche%202026/",
        "https://www.chronosmetron.com/resultats/",
        "https://x.wiclax.com/G-Live/g-live.html?f=../E/e.clax",
    ):
        assert registry.detect_provider(url) == "wiclax", url


def test_registry_host_inconnu_n_est_reconnu_par_personne():
    """L'allowlist reste explicite : pas de sniffing de contenu."""
    assert registry.detect_provider("https://exemple-inconnu.fr/resultats/") == ""


# ── Résolution d'URL : page → iframe G-Live ──────────────────────────────────


def test_find_glive_url_apostrophe_non_tronquee():
    """Bug #35 : la regex `[^"\\']*` coupait le src à l'apostrophe de LOC'orrida."""
    src = _find_glive_url(
        _fixture("chronowest_shell_locorrida.html"),
        "https://chronowest.fr/resultats/locorrida-2026/",
    )
    assert src == (
        "https://chronowest.fr/wp-content/glive/g-live.html"
        "?f=/wp-content/glive-results/locorrida-2026/LOC'orrida%202026.clax"
        "&t=0203054427&wp=1"
    )


def test_find_glive_url_src_racine_absolu():
    """ChronoSmetron : src racine-absolu → résolu contre l'host de la page."""
    src = _find_glive_url(
        _fixture("wiclax_directory_chronosmetron.html"),
        "https://chronosmetron.wiclax-results.com/Triathlon%20de%20la%20Roche%202026/",
    )
    assert src == (
        "https://chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=../Triathlon de la Roche 2026/Triathlon de la Roche.clax&t=1782107927"
    )


def test_find_glive_url_absente():
    """Une page sans iframe G-Live renvoie None (et non une exception)."""
    assert _find_glive_url(_fixture("chronowest_event_page.html"), "https://chronowest.fr/x/") is None


# ── Résolution d'URL : page épreuve → coquille de résultats ──────────────────


def test_find_wiclax_link_page_wordpress():
    """La page épreuve WordPress pointe vers la coquille /resultats/<slug>/.

    Le lien de nav /resultats-des-courses-et-classement/ ne doit pas matcher.
    """
    lien = _find_wiclax_link(
        _fixture("chronowest_event_page.html"),
        "https://chronowest.fr/trail-des-2-ponts-2026/",
    )
    assert lien == "https://chronowest.fr/resultats/trail-des-2-ponts-2026/"


def test_find_wiclax_link_absent():
    """Une coquille à iframe n'a pas de lien sortant Wiclax → None."""
    assert _find_wiclax_link(
        _fixture("chronowest_shell_locorrida.html"),
        "https://chronowest.fr/resultats/locorrida-2026/",
    ) is None


def test_find_wiclax_link_ignore_host_sosie():
    """`evilwiclax-results.com` n'est pas un sous-domaine de `wiclax-results.com`.

    Un suffixe brut suivrait ce lien hors du domaine attendu ; on exige le
    domaine exact ou un vrai sous-domaine (point séparateur).
    """
    html = (
        '<html><body><a href="https://evilwiclax-results.com/Course/">'
        "Résultats</a></body></html>"
    )
    assert _find_wiclax_link(html, "https://chronowest.fr/une-epreuve/") is None


def test_find_wiclax_link_page_chronosmetron():
    """Page événement ChronoSmetron (`chronosmetron.com`) : le lien LIVE/RESULTATS
    pointe vers `*.wiclax-results.com`, espaces du nom d'épreuve tels quels dans
    le `href` (fixture fondée sur https://www.chronosmetron.com/741-triathlon-de-
    st-calais-sam-2026, page réelle récupérée le 2026-07-12 : le lien y est bien
    porté par une balise <a href>, dans <div class="content-links">).
    """
    lien = _find_wiclax_link(
        _fixture("chronosmetron_event_page.html"),
        "https://www.chronosmetron.com/741-triathlon-de-st-calais-sam-2026",
    )
    assert lien == "https://chronosmetron.wiclax-results.com/Triathlon%20de%20St%20Calais%202026-Sam/"


class _FakeClient:
    """Client httpx factice : sert des fixtures depuis une table url → html."""

    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.appels: list[str] = []

    def get(self, url: str, headers=None):  # noqa: ARG002 — signature httpx
        self.appels.append(url)
        if url not in self.pages:
            raise AssertionError(f"URL non prévue par le test : {url}")
        return httpx.Response(200, text=self.pages[url], request=httpx.Request("GET", url))


def test_resolve_saute_de_la_page_epreuve_a_la_coquille():
    """Page épreuve WP (sans iframe) → lien /resultats/ → iframe G-Live."""
    client = _FakeClient({
        "https://chronowest.fr/trail-des-2-ponts-2026/": _fixture("chronowest_event_page.html"),
        "https://chronowest.fr/resultats/trail-des-2-ponts-2026/": _fixture(
            "chronowest_shell_locorrida.html"
        ),
    })
    url = _resolve_to_wiclax_url("https://chronowest.fr/trail-des-2-ponts-2026/", client)
    assert url == (
        "https://chronowest.fr/wp-content/glive/g-live.html"
        "?f=/wp-content/glive-results/locorrida-2026/LOC'orrida%202026.clax"
        "&t=0203054427&wp=1"
    )
    assert len(client.appels) == 2


def test_resolve_saute_de_la_page_evenement_chronosmetron_a_la_coquille():
    """Couverture bout-en-bout du chemin de résolution ChronoSmetron : page
    événement Joomla (lien vers `*.wiclax-results.com`) → page annuaire (iframe
    G-Live en `src` racine-absolu).

    Exerce le flux complet via `_resolve_to_wiclax_url` : deux requêtes HTTP
    successives (page événement → page annuaire), et validation que l'URL G-Live
    finale est construite correctement (host de la 2e page, src racine-absolu
    résolu). Les deux fixtures (St Calais / La Roche) assurent que chaque page
    joue son rôle (lien sortant sur la première, iframe sur la seconde) sans
    ambiguïté sur le flux réel exercé en production par `_fetch_clax`.
    """
    client = _FakeClient({
        "https://www.chronosmetron.com/741-triathlon-de-st-calais-sam-2026": _fixture(
            "chronosmetron_event_page.html"
        ),
        "https://chronosmetron.wiclax-results.com/Triathlon%20de%20St%20Calais%202026-Sam/": (
            _fixture("wiclax_directory_chronosmetron.html")
        ),
    })
    url = _resolve_to_wiclax_url(
        "https://www.chronosmetron.com/741-triathlon-de-st-calais-sam-2026", client
    )
    assert url == (
        "https://chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=../Triathlon de la Roche 2026/Triathlon de la Roche.clax&t=1782107927"
    )
    assert len(client.appels) == 2


def test_resolve_boucle_infinie_gardee():
    """Une page qui se pointe elle-même s'arrête sur ValueError, pas sur RecursionError."""
    piege = (
        '<html><body><a href="https://chronowest.fr/resultats/boucle/">ici</a></body></html>'
    )
    client = _FakeClient({"https://chronowest.fr/resultats/boucle/": piege})
    with pytest.raises(ValueError, match="G-Live"):
        _resolve_to_wiclax_url("https://chronowest.fr/resultats/boucle/", client)


def test_resolve_sans_iframe_ni_lien_leve_valueerror():
    client = _FakeClient({"https://chronowest.fr/vide/": "<html><body>rien</body></html>"})
    with pytest.raises(ValueError, match="G-Live"):
        _resolve_to_wiclax_url("https://chronowest.fr/vide/", client)


# ── Résolution d'URL : g-live.html?f=… → .clax ───────────────────────────────


def test_clax_url_chronosmetron_f_relatif():
    """Moteur sous /G-Live/, f= relatif (../) → remonte d'un cran."""
    assert _clax_url(
        "https://chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=../Triathlon%20de%20la%20Roche%202026/Triathlon%20de%20la%20Roche.clax"
    ) == (
        "https://chronosmetron.wiclax-results.com/"
        "Triathlon de la Roche 2026/Triathlon de la Roche.clax"
    )


def test_clax_url_chronowest_f_racine_absolu():
    """Moteur sous /wp-content/glive/, f= racine-absolu → écrase le chemin."""
    assert _clax_url(
        "https://chronowest.fr/wp-content/glive/g-live.html"
        "?f=/wp-content/glive-results/locorrida-2026/LOC'orrida%202026.clax"
        "&t=0203054427&wp=1"
    ) == "https://chronowest.fr/wp-content/glive-results/locorrida-2026/LOC'orrida 2026.clax"


@pytest.mark.parametrize("target", [
    "https://exemple.org/a.clax",
    "//exemple.org/a.clax",
    "https://evilwiclax-results.com/a.clax",
    "https://chronowest.fr@exemple.org/a.clax",
])
def test_clax_url_refuses_a_file_outside_the_timekeeper(target):
    with pytest.raises(ValueError, match="hors du chronométreur"):
        _clax_url(f"https://chronowest.fr/wp-content/glive/g-live.html?f={target}")


def test_clax_url_accepts_a_file_on_wiclax_results():
    target = "https://chronosmetron.wiclax-results.com/a.clax"

    assert _clax_url(f"https://chronowest.fr/wp-content/glive/g-live.html?f={target}") == target


def test_clax_url_sans_f_leve_valueerror():
    with pytest.raises(ValueError, match="f="):
        _clax_url("https://chronowest.fr/wp-content/glive/g-live.html")


# ── Parsing d'un .clax ChronoWest réel (réduit) ──────────────────────────────


def test_scrape_event_all_clax_chronowest(monkeypatch):
    """Le .clax ChronoWest a le même format que ChronoSmetron.

    Verrouille aussi l'immunité aux <E> parasites : ceux de <Equipes> sont des
    clubs, pas des athlètes. Ils n'ont pas d'attribut `d` et doivent être ignorés
    (le scraper itère largement via root.iter("E")).
    """
    root = ET.fromstring(_fixture("chronowest_red_ouf_reduit.clax"))
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "RED OUF Swimrun 2026", "swimrun", date(2026, 6, 28)),
    )
    results = scrape_event_all("https://chronowest.fr/resultats/red-ouf-2026/")

    # Les 2 <E> de <Equipes> (clubs, sans `d`) ne sont pas des participants.
    assert len(results) == 4
    by_bib = {r.bib_number: r for r in results}
    assert set(by_bib) == {"1", "2", "152", "153"}

    # Temps ChronoWest au format "01h47'59" → normalisé.
    assert by_bib["1"].total_time == "01:47:59"
    assert by_bib["2"].total_time == "01:49:04"

    # Rangs calculés au tri, par parcours (le .clax ne les stocke pas).
    assert by_bib["1"].rank_overall == 1
    assert by_bib["2"].rank_overall == 2

    # <R t="Abandon"> → DNF ; np="1" sans <R> → DNS. Hygiène dans les deux cas.
    assert by_bib["152"].status == "DNF"
    assert by_bib["153"].status == "DNS"
    for bib in ("152", "153"):
        assert by_bib[bib].total_time == ""
        assert by_bib[bib].rank_overall is None

    # Le sport vient du nom d'épreuve, la taille du parcours (Task 4).
    assert by_bib["1"].event_type == "swimrun-s"
    assert by_bib["152"].event_type == "swimrun-m"
    assert by_bib["1"].event_name == "RED OUF Swimrun 2026 - S Duo"
    assert by_bib["1"].event_date == date(2026, 6, 28)


def test_qualify_event_name_factorise_dans_utils():
    from app.scrapers.utils import qualify_event_name

    assert qualify_event_name("Triathlon de Vertou 2026", "S-Open Femmes") == (
        "Triathlon de Vertou 2026 - S-Open Femmes"
    )
    # Qualifiant déjà présent : pas de doublon.
    assert qualify_event_name("Triathlon M", "Triathlon M") == "Triathlon M"
    assert qualify_event_name("Triathlon M", "") == "Triathlon M"


# ── Fan-out par parcours — cache_probe, on_heat_start, isolation d'échec (#195)


def _clax_multi_parcours() -> ET.Element:
    """`.clax` synthétique à 3 parcours (S-Open Femmes / S-Open / Relais S).

    Format ChronoSmetron E/R ; deux finishers par parcours, pas de non-partant.
    """
    xml = (
        '<Root><Event Name="Triathlon Test 2026" dt1="2026-06-08"/>'
        '<Competitors>'
        '<E d="1001" n="Alice WIN" x="F" ca="S2F" v="1" p="S-Open Femmes"/>'
        '<E d="1002" n="Berthe TWO" x="F" ca="S3F" v="2" p="S-Open Femmes"/>'
        '<E d="2001" n="Bob RUN" x="M" ca="S3M" v="1" p="S-Open"/>'
        '<E d="2002" n="Marc TWO" x="M" ca="V1M" v="3" p="S-Open"/>'
        '<E d="3001" n="EQUIPE A" x="X" ca="V4" v="10" p="Relais S"/>'
        '<E d="3002" n="EQUIPE B" x="X" ca="V4" v="11" p="Relais S"/>'
        '</Competitors>'
        '<Results>'
        '<R d="1001" t="01:05:00"/><R d="1002" t="01:12:00"/>'
        '<R d="2001" t="00:58:00"/><R d="2002" t="01:03:00"/>'
        '<R d="3001" t="01:45:00"/><R d="3002" t="01:55:00"/>'
        '</Results></Root>'
    )
    return ET.fromstring(xml)


def _stub_fetch_clax(monkeypatch, root: ET.Element) -> None:
    monkeypatch.setattr(
        "app.scrapers.wiclax._fetch_clax",
        lambda _url: (root, "http://x", "Triathlon Test 2026", "triathlon", None),
    )


def test_parcours_slug_ascii_urlsafe():
    """Le slug d'un parcours est stable, ASCII et URL-safe."""
    from app.scrapers.wiclax import _heat_label_slug

    assert _heat_label_slug("S-Open Femmes") == "s-open-femmes"
    assert _heat_label_slug("6-9 Ans") == "6-9-ans"
    assert _heat_label_slug("Triathlon M — Individuel") == "triathlon-m-individuel"
    assert _heat_label_slug("") == ""


def test_sub_source_url_ajoute_parcours_et_strip_selecteur_dossard():
    """L'URL canonique dépouille `B=` et ajoute `parcours=<slug>`.

    `p=` reste intact — c'est `parcours=` qui porte le fan-out, choisi neuf
    pour éviter toute collision avec le paramètre source `p=`.
    """
    from app.scrapers.wiclax import _sub_source_url

    url = "https://chronosmetron.wiclax-results.com/G-Live/g-live.html?f=../E/e.clax&B=42"
    assert _sub_source_url(url, "S-Open Femmes") == (
        "https://chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=..%2FE%2Fe.clax&parcours=s-open-femmes"
    )
    # `p=` en query source n'est pas écrasé, seul `parcours=` est ajouté.
    url_with_p = "https://x.wiclax-results.com/g.html?f=e.clax&p=SOURCE_KEEP"
    result = _sub_source_url(url_with_p, "M Duo")
    assert "p=SOURCE_KEEP" in result
    assert "parcours=m-duo" in result


def test_sub_source_url_parcours_vide_pas_de_qualif():
    """Parcours vide → pas de suffixe `parcours=` (compat mono-parcours)."""
    from app.scrapers.wiclax import _sub_source_url

    url = "https://x.wiclax-results.com/g.html?f=e.clax"
    assert "parcours=" not in _sub_source_url(url, "")


def test_sub_source_url_normalise_host_www_et_double_encodage():
    """`www.`, la casse du host et un double encodage accidentel de la query
    (%2520 → %20) ne doivent pas produire une URL canonique distincte (#786) :
    trois façons de désigner la même ressource dédupliquent au même `attach()`.
    """
    from app.scrapers.wiclax import _sub_source_url

    reference = _sub_source_url(
        "https://chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=..%2FTriathlon+de+Montreuil.clax",
        "Triathlon M",
    )
    avec_www_et_majuscules = _sub_source_url(
        "https://WWW.Chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=..%2FTriathlon+de+Montreuil.clax",
        "Triathlon M",
    )
    double_encodage = _sub_source_url(
        "https://www.chronosmetron.wiclax-results.com/G-Live/g-live.html"
        "?f=..%2FTriathlon%2520de%2520Montreuil.clax",
        "Triathlon M",
    )
    assert avec_www_et_majuscules == reference
    assert double_encodage == reference


def test_sub_source_url_preserve_plus_litteral_dans_la_query():
    """Un `+` littéral (`%2B` dans l'URL source) n'est pas un espace mal encodé.

    Revue de code sur #786 : absorber le double encodage ne doit pas
    réinterpréter un `+` déjà décodé une fois par `parse_qs` comme un espace —
    ce serait corrompre le nom de fichier `.clax` réutilisé tel quel comme URL
    de re-fetch par `rescrape-db`.
    """
    from app.scrapers.wiclax import _sub_source_url

    url = "https://x.wiclax-results.com/G-Live/g-live.html?f=..%2FTriathlon%2BForce.clax"
    # `urlencode` réencode un `+` littéral en `%2B` (sinon ambigu avec un espace) :
    # `%2BForce` survivant prouve que le `+` n'a pas été lu comme un espace.
    assert "Triathlon%2BForce.clax" in _sub_source_url(url, "")


def test_sub_source_url_ne_fusionne_pas_chronosmetron_com_et_wiclax_results():
    """`chronosmetron.com` (vitrine Joomla) et `chronosmetron.wiclax-results.com`
    (moteur G-Live) restent deux hosts distincts (#786) : la normalisation
    n'absorbe que `www.`/casse d'un **même** host, jamais un alias de domaine —
    les deux servent un contenu différent (vérifié en prod)."""
    from app.scrapers.wiclax import _sub_source_url

    vitrine = _sub_source_url(
        "https://www.chronosmetron.com/761-triathlon-de-montreuil-2026-dim", ""
    )
    moteur = _sub_source_url(
        "https://www.chronosmetron.wiclax-results.com/761-triathlon-de-montreuil-2026-dim",
        "",
    )
    assert vitrine != moteur


def test_scrape_event_fanout_nominal_returns_trace(monkeypatch):
    """Fan-out sans cache_probe : 3 parcours énumérés, tous scrapés, trace complète."""
    from app.scrapers.base import FanoutTrace
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())
    results, trace = scrape_event_fanout("http://x")

    assert isinstance(trace, FanoutTrace)
    assert trace.heats_enumerated == 3
    assert trace.heats_cached == 0
    assert trace.heats_imported == 0  # dérivé côté import_service
    assert trace.failures == []
    assert trace.cached_urls == []
    # 6 participants sur 3 parcours (2 chacun).
    assert len(results) == 6


def test_scrape_event_fanout_cache_probe_skips_parcours(monkeypatch):
    """cache_probe True pour 1 parcours → 2 scrapés, 1 caché, cached_urls peuplé.

    Un parcours frais n'a AUCUN `ScrapedResult` construit (le sous-produit du
    fan-out par parcours, aval du fetch réseau partagé).
    """
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())

    def probe(sub_url: str) -> bool:
        return "parcours=s-open-femmes" in sub_url

    results, trace = scrape_event_fanout("http://x", cache_probe=probe)

    assert trace.heats_enumerated == 3
    assert trace.heats_cached == 1
    assert trace.failures == []
    assert len(trace.cached_urls) == 1
    assert "parcours=s-open-femmes" in trace.cached_urls[0]
    # 4 participants (2 parcours × 2), le parcours féminin est absent.
    assert len(results) == 4
    assert all("Alice" not in (r.athlete_firstname or "") for r in results)


def test_scrape_event_fanout_parcours_failure_isolated(monkeypatch, caplog):
    """Un parcours qui lève ne casse pas les autres — sa cause va dans trace.failures."""
    import logging as _log

    from app.scrapers import wiclax as wiclax_mod
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())
    original = wiclax_mod._finalize_heat

    def flaky(par_parcours, parcours, sub_url):
        if parcours == "Relais S":
            raise RuntimeError("boom on relais-s")
        return original(par_parcours, parcours, sub_url)

    monkeypatch.setattr(wiclax_mod, "_finalize_heat", flaky)

    with caplog.at_level(_log.WARNING, logger="app.scrapers.wiclax"):
        results, trace = scrape_event_fanout("http://x")

    assert trace.heats_enumerated == 3
    assert len(trace.failures) == 1
    assert trace.failures[0]["heat_slug"] == "relais-s"
    assert "boom on relais-s" in trace.failures[0]["reason"]
    assert any("Relais S" in rec.message for rec in caplog.records)
    # Les deux autres parcours ont produit leurs 4 résultats.
    assert len(results) == 4


def test_scrape_event_fanout_no_parcours_returns_empty(monkeypatch):
    """`.clax` sans aucun `<E>`/`<Competitor>` — retour ([], trace vide, pas d'erreur)."""
    from app.scrapers.wiclax import scrape_event_fanout

    empty = ET.fromstring(
        '<Root><Event Name="Vide" dt1="2026-01-01"/>'
        '<Competitors></Competitors><Results></Results></Root>'
    )
    _stub_fetch_clax(monkeypatch, empty)
    results, trace = scrape_event_fanout("http://x")

    assert results == []
    assert trace.heats_enumerated == 0
    assert trace.heats_cached == 0
    assert trace.failures == []
    assert trace.cached_urls == []


def test_scrape_event_fanout_on_heat_start_notifie_par_parcours_non_cache(monkeypatch):
    """`on_heat_start` : un appel par parcours scrapé, `total` = nombre à scraper.

    Un parcours caché (cache_probe → True) n'est PAS notifié. Sans ce filtre,
    la progression sauterait des indices sur un ré-import majoritairement caché
    (« parcours 3/3 » alors qu'on en scrape 1 seul).
    """
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())

    cached = {"parcours=s-open-femmes", "parcours=relais-s"}
    def probe(sub_url: str) -> bool:
        return any(token in sub_url for token in cached)

    notifications: list[tuple[str, str, int, int]] = []
    def on_heat_start(slug, label, index, total):
        notifications.append((slug, label, index, total))

    scrape_event_fanout("http://x", cache_probe=probe, on_heat_start=on_heat_start)

    # 3 énumérés, 2 cachés → 1 seul scrapé notifié.
    assert len(notifications) == 1
    assert notifications[0][2] == 1              # index
    assert notifications[0][3] == 1              # total = nombre à scraper
    assert notifications[0][0] == "s-open"       # slug du parcours restant
    assert notifications[0][1] == "S-Open"       # label = parcours d'origine


def test_scrape_event_fanout_source_url_canonique_par_parcours(monkeypatch):
    """Le `source_url` des résultats d'un parcours = URL canonique du parcours.

    C'est la clé du cache TTL et la valeur qui atterrira en `Course.source_url`
    : sans ce recouvrement, `cache_probe` reconnaîtrait une clé qui ne serait
    persistée nulle part.
    """
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())
    results, _ = scrape_event_fanout("http://x?B=1")

    # Un source_url distinct par parcours, mais UN seul par parcours — tous les
    # résultats d'un parcours partagent la même clé de cache TTL.
    urls = {r.source_url for r in results}
    assert len(urls) == 3
    slugs_attendus = {"s-open-femmes", "s-open", "relais-s"}
    slugs_vus = {u.rsplit("parcours=", 1)[-1] for u in urls}
    assert slugs_vus == slugs_attendus
    # Et `B=` a bien été dépouillé partout.
    assert all("B=" not in url for url in urls)


def test_wiclax_provider_returns_its_trace(monkeypatch):
    """Le `WiclaxProvider` rend sa `FanoutTrace` avec ses résultats, comme `KlikegoProvider`.

    `import_dispatch.scrape_all` en dépend pour peupler les 5 compteurs
    remontés par le SSE.
    """
    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())
    provider = registry.WiclaxProvider()

    results, trace = provider.scrape_event_all(
        "https://chronosmetron.wiclax-results.com/E/e.clax",
    )
    assert len(results) == 6
    assert trace is not None
    assert trace.heats_enumerated == 3
    assert trace.failures == []


def test_wiclax_provider_single_heat_bypass_fanout(monkeypatch):
    """Échappatoire `single_heat=True` : appel legacy, trace synthétique 1-parcours.

    Pas de découpage par parcours (Wiclax n'expose pas de sélecteur d'URL
    ciblant un parcours ; l'échappatoire vaut « ne pas fan-outer »).
    """
    _stub_fetch_clax(monkeypatch, _clax_multi_parcours())
    provider = registry.WiclaxProvider()

    results, trace = provider.scrape_event_all(
        "https://chronosmetron.wiclax-results.com/E/e.clax",
        single_heat=True,
    )

    # Legacy scrape_event_all → 6 résultats bruts (aucun découpage source_url).
    assert len(results) == 6
    assert trace is not None
    assert trace.heats_enumerated == 1


def _clax_multi_parcours_avec_orphelin() -> ET.Element:
    """`.clax` à 3 parcours + un E sans `p=` (ligne fantôme, bug #79/#195).

    Un participant sans attribut `p=` — dossard inconnu, cas rare mais documenté
    par le bug #79. Sans fix, il crée une Course avec `source_url` = URL de
    l'événement, qui court-circuite le ré-import via `cached_result`.
    """
    xml = (
        '<Root><Event Name="Triathlon Test 2026" dt1="2026-06-08"/>'
        '<Competitors>'
        '<E d="1001" n="Alice WIN" x="F" ca="S2F" v="1" p="S-Open Femmes"/>'
        '<E d="2001" n="Bob RUN" x="M" ca="S3M" v="1" p="S-Open"/>'
        '<E d="3001" n="EQUIPE A" x="X" ca="V4" v="10" p="Relais S"/>'
        '<E d="9999" n="DOSSARD INCONNU *****" x="X" ca="" v=""/>'
        '</Competitors>'
        '<Results>'
        '<R d="1001" t="01:05:00"/><R d="2001" t="00:58:00"/>'
        '<R d="3001" t="01:45:00"/>'
        '</Results></Root>'
    )
    return ET.fromstring(xml)


def test_fanout_ecarte_les_participants_orphelins_dans_evenement_multi_parcours(
    monkeypatch, caplog,
):
    """Un E sans `p=` dans un événement multi-parcours n'est PAS scrapé.

    Sinon il crée une `Course` avec `source_url` = URL de l'événement, qui
    matchera au ré-import via `cached_result` et court-circuitera tout le
    fan-out (issue #195, symptôme constaté sur Vertou 2026). L'orphelin est
    journalisé — pas silencieux — pour que l'exploitant remonte le cas à la
    source (bug #79).
    """
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, _clax_multi_parcours_avec_orphelin())
    with caplog.at_level("WARNING"):
        results, trace = scrape_event_fanout("http://x")

    # 3 vrais parcours importés — l'orphelin est écarté.
    assert trace.heats_enumerated == 3
    urls = {r.source_url for r in results}
    assert len(urls) == 3
    # Aucun résultat ne porte l'URL nue de l'événement.
    assert all("parcours=" in u for u in urls)
    # Le nom "DOSSARD INCONNU" n'est pas dans les résultats.
    assert not any("INCONNU" in (r.athlete_name or "") for r in results)
    # Le cas orphelin est journalisé (WARNING) — pas silencieux.
    assert any("orphelin" in rec.message.lower() or "sans parcours" in rec.message.lower()
               for rec in caplog.records)


def test_fanout_garde_mono_parcours_sans_p_attribute(monkeypatch):
    """Un événement mono-parcours (tous les E sans `p=`) reste importé entier.

    Rétro-compat pour les `.clax` historiques qui ne portaient pas d'attribut
    `p=` — leur source_url reste l'URL de l'événement, comportement legacy.
    """
    xml = (
        '<Root><Event Name="Mono Parcours 2026" dt1="2026-06-08"/>'
        '<Competitors>'
        '<E d="1" n="Alice" x="F" ca="S2F" v="1"/>'
        '<E d="2" n="Bob" x="M" ca="S3M" v="2"/>'
        '</Competitors>'
        '<Results>'
        '<R d="1" t="01:00:00"/><R d="2" t="01:05:00"/>'
        '</Results></Root>'
    )
    from app.scrapers.wiclax import scrape_event_fanout

    _stub_fetch_clax(monkeypatch, ET.fromstring(xml))
    results, trace = scrape_event_fanout("http://x")

    # Un seul parcours — celui vide, source_url = URL entrante (comportement legacy).
    assert trace.heats_enumerated == 1
    assert len(results) == 2


def _sert_clax(monkeypatch, xml: str | bytes) -> None:
    """Bouchonne la sortie HTTP réelle de `_fetch_clax` sur un contenu `.clax` fixe."""
    from app.core import http
    from app.scrapers import wiclax

    vraie_fabrique = http.client
    monkeypatch.setattr(http, "_resolve", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr(
        wiclax.http,
        "client",
        lambda **kwargs: vraie_fabrique(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=xml)),
            **kwargs,
        ),
    )


def test_fetch_clax_lit_le_nom_de_l_epreuve_et_non_le_nom_du_fichier(monkeypatch):
    """#945 : le nom vient de `Epreuve@nom`, pas du `f=` d'un export renommé."""
    from app.scrapers.wiclax import _fetch_clax

    _sert_clax(monkeypatch, _fixture("chronowest_red_ouf_reduit.clax"))

    _, _, event_name, event_type, event_date = _fetch_clax(
        "https://chronowest.fr/wp-content/glive/g-live.html?f=/2026-RED%20OUF%20export.clax"
    )

    assert event_name == "RED OUF Swimrun 2026"
    assert event_type == "swimrun"
    assert event_date == date(2026, 6, 28)


@pytest.mark.parametrize("encoding", ["iso-8859-1", "utf-8", "utf-8-sig"])
def test_fetch_clax_honours_the_declared_encoding(monkeypatch, encoding):
    """#1913 : sans charset HTTP, c'est la déclaration du fichier qui fait foi."""
    from app.scrapers.wiclax import _fetch_clax

    declared = "ISO-8859-1" if encoding == "iso-8859-1" else "utf-8"
    xml = f'<?xml version="1.0" encoding="{declared}"?><Epreuve nom="Forêt"><E n="LEFÈVRE Zoé"/></Epreuve>'
    _sert_clax(monkeypatch, xml.encode(encoding))

    root, _, event_name, _, _ = _fetch_clax(
        "https://chronowest.fr/wp-content/glive/g-live.html?f=/export.clax"
    )

    assert event_name == "Forêt"
    assert root.find("E").get("n") == "LEFÈVRE Zoé"


def test_fetch_clax_lit_un_element_event_sans_enfant(monkeypatch):
    """#945 : un `<Event/>` sans enfant est faux en booléen, il doit rester lu."""
    from app.scrapers.wiclax import _fetch_clax

    _sert_clax(monkeypatch, '<Root><Event Name="Duathlon de Vertou"/></Root>')

    _, _, event_name, event_type, _ = _fetch_clax(
        "https://chronowest.fr/wp-content/glive/g-live.html?f=/export.clax"
    )

    assert event_name == "Duathlon de Vertou"
    assert event_type == "duathlon"


def _row(name, firstname="", club="", category="", is_relay=False):
    from app.scrapers.base import ScrapedResult

    return ScrapedResult(
        source_url="http://x", provider="wiclax", athlete_name=name,
        athlete_firstname=firstname, club=club, category=category, is_relay=is_relay,
    )


def test_a_youth_teammate_gives_its_category_to_the_team_row():
    """#881: the import filter only reads the row category, so it must see the youth."""
    from app.core.youth import is_youth
    from app.scrapers.wiclax import _attach_teammates

    team = _row("LES RAPIDES", category="EQX", is_relay=True)
    _attach_teammates([team], [
        _row("DUPONT", "Jean", club="LES RAPIDES", category="SEH"),
        _row("DUPONT", "Lea", club="LES RAPIDES", category="MIF"),
    ])

    assert is_youth(team.event_name, team.category)


def test_a_teammate_whose_club_is_not_the_team_stays_attached_by_internal_id():
    """#1262 : 4311 porte son club (TCN), 4312 et 4313 n'en ont pas ; l'équipe 431
    garde ses trois équipiers."""
    from app.scrapers.wiclax import _attach_teammates

    team = _row("LES MOUETTES", category="EQX", is_relay=True)
    team.raw_data["d"] = "431"
    members = [
        _row("MARTIN", "Jean", club="TCN"),
        _row("DURAND", "Anne"),
        _row("PETIT", "Paul"),
    ]
    for ident, m in zip(("4311", "4312", "4313"), members, strict=True):
        m.raw_data["d"] = ident
    _attach_teammates([team], members)

    assert team.teammates == (("MARTIN", "Jean"), ("DURAND", "Anne"), ("PETIT", "Paul"))


def test_teammates_without_a_first_name_are_not_attached():
    from app.scrapers.wiclax import _attach_teammates

    team = _row("LES RAPIDES", category="EQX", is_relay=True)
    _attach_teammates([team], [
        _row("DUPONT", "Jean", club="LES RAPIDES"),
        _row("MARTIN", "", club="LES RAPIDES"),
    ])

    assert team.teammates is None


def _members_by_id(team_id, names):
    members = [_row(name, firstname) for name, firstname in names]
    for rank, member in enumerate(members, start=1):
        member.raw_data["d"] = f"{team_id}{rank}"
    return members


def test_a_teammate_running_two_legs_is_attached_once():
    """#1283, Relais S 431 : l'équipier de deux relais figure deux fois dans le jumeau."""
    from app.scrapers.wiclax import _attach_teammates

    team = _row("LES MOUETTES", category="EQX", is_relay=True)
    team.raw_data["d"] = "431"
    _attach_teammates([team], _members_by_id("431", [
        ("MARTIN", "Jean"), ("DURAND", "Anne"), ("Martin", "Jéan"),
    ]))

    assert team.teammates == (("MARTIN", "Jean"), ("DURAND", "Anne"))


def test_a_repeated_teammate_is_matched_on_the_import_identity_key():
    """#1283 : tiret et apostrophe ne distinguent pas deux personnes à l'import (FR-010)."""
    from app.scrapers.wiclax import _attach_teammates

    team = _row("LES MOUETTES", category="EQX", is_relay=True)
    team.raw_data["d"] = "431"
    _attach_teammates([team], _members_by_id("431", [
        ("L'APPARTIEN", "Jean-Pierre"), ("DURAND", "Anne"), ("L APPARTIEN", "JEAN PIERRE"),
    ]))

    assert team.teammates == (("L'APPARTIEN", "Jean-Pierre"), ("DURAND", "Anne"))


def test_a_team_of_one_person_running_every_leg_stays_whole():
    """#1283, Relais XS 2401 : une seule personne pour les trois relais."""
    from app.scrapers.wiclax import _attach_teammates

    team = _row("SOLO", category="EQX", is_relay=True)
    team.raw_data["d"] = "2401"
    _attach_teammates([team], _members_by_id("2401", [("MARTIN", "Jean")] * 3))

    assert team.teammates is None

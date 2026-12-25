from datetime import date

import pytest

from app.models.admin_action_log import AdminActionLog
from app.models.course import Course
from app.models.participation import Participation
from app.scrapers.base import ScrapedResult
from tests.conftest import save_entry
from tests.test_api.conftest import valider_toutes_les_participations


def _payload(bib="42", nom="DUPONT", club="TCN"):
    """Payload d'une saisie manuelle via `POST /participations`.

    `provider` a été retiré du contrat d'entrée et `source_url` y est
    silencieusement ignoré (#565) : la route force toujours `provider="manuel"`
    et aucune source active. Ce comportement est couvert par
    `tests/test_auth/test_manual_participation_no_active_source.py`, pas ici.
    """
    return {
        "athlete_name": nom,
        "athlete_firstname": "Jean",
        "gender": "M",
        "club": club,
        "event_name": "Triathlon de Nantes",
        "event_date": "2026-05-16",
        "event_type": "triathlon-m",
        "bib_number": bib,
        "category": "V1H",
        "rank_overall": 10,
        "total_time": "01:59:00",
        "swim_time": "00:20:00",
        "bike_time": "01:00:00",
        "run_time": "00:39:00",
    }


def _created(client, db_session, payload=None):
    """Saisie publique, puis sa ligne relue en base : la réponse ne porte plus d'identifiant (#1724)."""
    before = db_session.query(Participation).count()
    resp = client.post("/api/v1/participations", json=payload or _payload())
    assert resp.status_code == 201, resp.text
    assert db_session.query(Participation).count() == before + 1
    return db_session.query(Participation).order_by(Participation.id.desc()).first()


def test_create_and_get_participation(client, db_session):
    pid = _created(client, db_session).id

    got = client.get(f"/api/v1/participations/{pid}")
    assert got.status_code == 200
    body = got.json()
    assert body["athlete"]["nom"] == "DUPONT"
    assert body["course"]["name"] == "Triathlon de Nantes"
    assert body["splits"] == {"swim": "00:20:00", "bike": "01:00:00", "run": "00:39:00"}
    assert body["bib_number"] == "42"


def test_create_participation_with_segments(client, db_session):
    # Chemin générique : segments étiquetés libres, déplafonnés, priment sur les slots.
    payload = _payload(bib="77")
    payload.pop("swim_time", None)
    payload.pop("bike_time", None)
    payload.pop("run_time", None)
    payload["event_type"] = "swimrun-l"
    payload["segments"] = [["swim1", "00:10:00"], ["run1", "00:20:00"], ["swim2", "00:08:00"]]
    pid = _created(client, db_session, payload).id
    assert client.get(f"/api/v1/participations/{pid}").json()["splits"] == {
        "swim1": "00:10:00",
        "run1": "00:20:00",
        "swim2": "00:08:00",
    }


def test_list_filters(client, db_session):
    client.post("/api/v1/participations", json=_payload(bib="1", nom="DUPONT", club="TCN"))
    client.post("/api/v1/participations", json=_payload(bib="2", nom="MARTIN", club="ASPTT"))
    valider_toutes_les_participations(db_session)

    by_name = client.get("/api/v1/participations", params={"name": "dupont"})
    assert len(by_name.json()) == 1

    by_club = client.get("/api/v1/participations", params={"scope": "club"})
    assert by_club.status_code == 200
    assert by_club.json()[0]["club"] == "TCN"


def test_delete_participation(client, db_session):
    pid = _created(client, db_session).id
    # La suppression est hors de l'`assert` : sous `python -O` elle ne partirait
    # pas, et le 404 attendu ensuite ne prouverait plus rien.
    suppression = client.delete(f"/api/v1/participations/{pid}")
    assert suppression.status_code == 204
    assert client.get(f"/api/v1/participations/{pid}").status_code == 404


def test_delete_participation_consigne_une_entree_au_journal(client, db_session):
    """#439 — le geste le plus irréversible de l'API ne laissait aucune trace."""
    pid = _created(client, db_session).id

    suppression = client.delete(f"/api/v1/participations/{pid}")
    assert suppression.status_code == 204

    entrees = db_session.query(AdminActionLog).all()
    assert [(e.action, e.entity_type, e.entity_id) for e in entrees] == [
        ("participation.delete", "participation", pid)
    ]


def test_supprimer_deux_fois_rend_404_et_n_ecrit_rien_de_plus(client, db_session):
    """FR-014, FR-016 — un autre administrateur est passé avant : 404, pas 204.

    Un second 204 laisserait croire à une seconde suppression, et une seconde
    entrée au journal ferait compter deux gestes là où il n'y en a eu qu'un.
    """
    pid = _created(client, db_session).id
    client.delete(f"/api/v1/participations/{pid}")

    seconde = client.delete(f"/api/v1/participations/{pid}")

    assert seconde.status_code == 404
    assert db_session.query(AdminActionLog).count() == 1


def test_supprimer_un_resultat_en_attente_de_validation_rend_204_et_journalise(
    client, db_session
):
    """US2-AC6 — la route ne distingue pas les deux états.

    Un résultat créé par `POST /participations` naît en attente (#270) : le
    supprimer est le même geste, avec la même trace. Côté page, sa disparition
    ne bouge aucun indicateur — les cinq sont calculés sur les validés.
    """
    creation = _created(client, db_session)
    assert creation.is_pending_validation is True
    pid = creation.id

    suppression = client.delete(f"/api/v1/participations/{pid}")
    assert suppression.status_code == 204
    assert db_session.query(AdminActionLog).count() == 1


def test_get_missing_404(client):
    assert client.get("/api/v1/participations/9999").status_code == 404


def test_is_pending_validation_est_force_a_la_creation(client, db_session):
    """FR-016 — et un client qui tente de poser `false` lui-même ne le peut pas."""
    payload = _payload()
    payload["is_pending_validation"] = False
    assert _created(client, db_session, payload).is_pending_validation is True


def test_distance_km_saisie_est_transmise_a_l_epreuve(client, db_session):
    """FR-009 — distance totale des disciplines sans format normalisé."""
    payload = _payload(bib="88")
    payload["event_type"] = "raid-multisport"
    payload["distance_km"] = 42.5
    assert _created(client, db_session, payload).course.distance_km == 42.5


@pytest.mark.parametrize("distance", ["Infinity", "-Infinity", "NaN", "1e400"])
def test_a_distance_that_is_not_a_finite_number_is_refused(client, distance):
    response = client.post("/api/v1/participations", json={**_payload(), "distance_km": distance})
    assert response.status_code == 422


def test_sortie_porte_les_nouveaux_champs(client, db_session):
    payload = _payload(bib="99")
    payload["team_name"] = "Les Foulées"
    payload["evidence_url"] = "https://club.example/resultats"
    row = _created(client, db_session, payload)
    assert row.team_name == "Les Foulées"
    assert row.evidence_url == "https://club.example/resultats"


def test_evidence_url_ne_cree_aucune_source_de_scraping(client, db_session):
    """research.md D5 — le lien de vérification n'est jamais une CourseSource :
    sinon `attach` la poserait active sur cette épreuve neuve, qui entrerait
    dans le circuit de re-scrape avec `provider="manuel"`."""
    from app.repositories import course_repository

    payload = _payload(bib="100", nom="VERIF")
    payload["evidence_url"] = "https://club.example/resultats-officiels"
    course_id = _created(client, db_session, payload).course_id

    course = course_repository.get(db_session, course_id)
    assert course.sources == []
    assert course.provider == ""
    assert course.source_url == ""


def test_is_tcn_expose_le_verdict_du_backend(client, db_session):
    """Le front n'a plus à deviner : le backend tranche et le dit."""
    client.post("/api/v1/participations", json=_payload(bib="1", nom="DUPONT", club="TRI CLUB NANTAIS"))
    client.post("/api/v1/participations", json=_payload(bib="2", nom="MARTIN", club="RACING CLUB NANTAIS *"))
    valider_toutes_les_participations(db_session)

    rows = client.get("/api/v1/participations").json()
    par_club = {r["club"]: r["is_tcn"] for r in rows}

    assert par_club["TRI CLUB NANTAIS"] is True
    assert par_club["RACING CLUB NANTAIS *"] is False


def test_stats_is_null_when_provider_is_not_eligible(client, db_session):
    """Une saisie manuelle n'ouvre jamais l'état détaillé, quel que soit son contenu (FR-003)."""
    pid = _created(client, db_session).id
    assert client.get(f"/api/v1/participations/{pid}").json()["stats"] is None


def _scraped(bib, nom="DUPONT", club="TCN", **kw) -> ScrapedResult:
    """Résultat scrapé d'un fournisseur éligible aux statistiques détaillées.

    Construit hors de `POST /participations` (#565) : depuis le correctif,
    cette route force toujours `provider="manuel"`, jamais éligible
    (`core/splits_reliability.MANUAL_PROVIDER`) — ces tests visent
    `participation_stats_service`, pas la garde de la route, donc le
    fournisseur légitime passe par le chemin d'import (`scrape_service`).
    """
    base = dict(
        source_url="https://raceresult.example/nantes",
        provider="raceresult",
        athlete_name=nom,
        athlete_firstname="Jean",
        gender="M",
        club=club,
        event_name="Triathlon de Nantes",
        event_date=date(2026, 5, 16),
        event_type="triathlon-m",
        bib_number=bib,
        category="V1H",
        rank_overall=10,
        total_time="01:59:00",
        swim_time="00:20:00",
        bike_time="01:00:00",
        run_time="00:39:00",
    )
    base.update(kw)
    return ScrapedResult(**base)


def test_stats_is_null_for_a_relay(client, db_session):
    participation = save_entry(db_session, _scraped(bib="9", is_relay=True))
    body = client.get(f"/api/v1/participations/{participation.id}").json()
    assert body["stats"] is None


def test_stats_is_populated_for_an_eligible_course(client, db_session):
    save_entry(db_session, _scraped(bib="1", nom="DUPONT"))
    participation = save_entry(db_session, _scraped(bib="2", nom="MARTIN"))

    stats = client.get(f"/api/v1/participations/{participation.id}").json()["stats"]

    assert stats is not None
    # #1362 : `medians` s'ajoute, aucun bloc existant renommé ni retiré.
    assert set(stats) == {"segments", "ranking_evolution", "comparison", "improvement", "medians"}


def test_stats_comparison_rows_carry_raw_seconds_additively(client, db_session):
    """US4 (#466) : extension additive de ComparisonRow, ne casse pas la forme existante."""
    save_entry(db_session, _scraped(bib="4", nom="DUPONT"))
    participation = save_entry(db_session, _scraped(bib="5", nom="MARTIN"))

    stats = client.get(f"/api/v1/participations/{participation.id}").json()["stats"]

    assert stats["comparison"]
    row = stats["comparison"][0]
    assert set(row) == {"position_label", "rank", "percentages", "mine_seconds", "theirs_seconds"}
    assert set(row["mine_seconds"]) == set(row["percentages"])
    assert set(row["theirs_seconds"]) == set(row["percentages"])


def test_stats_serves_the_medians_in_their_own_block(client, db_session):
    """#1362 : bloc additif, `comparison` garde sa forme et ses seules positions."""
    for index in range(11):
        participation = save_entry(
            db_session, _scraped(bib=f"m{index}", nom=f"MEDIAN{index}", rank_overall=index + 1)
        )

    stats = client.get(f"/api/v1/participations/{participation.id}").json()["stats"]

    assert [row["kind"] for row in stats["medians"]] == ["median", "category_median"]
    assert all(row["rank"] > 0 for row in stats["comparison"])
    median = stats["medians"][0]
    assert set(median) == {"kind", "label", "sample_size", "percentages", "mine_seconds", "theirs_seconds"}
    assert median["sample_size"] == 11
    assert median["percentages"]["total"] == 100.0


def test_stats_ranking_evolution_steps_carry_cumulative_seconds(client, db_session):
    """US5 (#466) : extension additive de RankingEvolutionStep."""
    save_entry(db_session, _scraped(bib="6", nom="DUPONT"))
    participation = save_entry(db_session, _scraped(bib="7", nom="MARTIN"))

    stats = client.get(f"/api/v1/participations/{participation.id}").json()["stats"]

    assert stats["ranking_evolution"]
    step = stats["ranking_evolution"][0]
    assert set(step) == {"segment", "scratch_position", "segment_position", "cumulative_seconds"}
    assert step["cumulative_seconds"] == 20 * 60


def test_stats_ignores_club_membership(client, db_session):
    """FR-004 : les splits sont déjà publics ailleurs, la page n'ajoute aucune confidentialité."""
    participation = save_entry(
        db_session, _scraped(bib="3", nom="MARTIN", club="ASPTT")
    )

    body = client.get(f"/api/v1/participations/{participation.id}").json()

    assert body["is_tcn"] is False
    assert body["stats"] is not None


def test_course_listing_carries_the_field_without_computing_it(client, db_session):
    """Le champ est additif partout où `ParticipationOut` est sérialisé ; le calcul, lui, ne l'est pas."""
    participation = save_entry(db_session, _scraped(bib="4"))

    rows = client.get(f"/api/v1/courses/{participation.course_id}").json()["participations"]

    assert [row["stats"] for row in rows] == [None]


def test_un_resultat_non_attribue_rend_teammates_vide(client, db_session):
    pid = _created(client, db_session).id

    assert client.get(f"/api/v1/participations/{pid}").json()["teammates"] == []


def test_un_relais_attribue_rend_ses_equipiers_dans_l_ordre(client, db_session):
    from app.repositories import athlete_repository, participation_repository

    pid = _created(client, db_session).id
    participation = participation_repository.get(db_session, pid)
    paul = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    participation_repository.replace_teammates(
        db_session, participation, [paul.id, participation.athlete_id]
    )
    db_session.commit()

    equipiers = client.get(f"/api/v1/participations/{pid}").json()["teammates"]

    assert [(a["nom"], a["prenom"]) for a in equipiers] == [("MARTIN", "Paul"), ("DUPONT", "Jean")]


def test_a_pending_declaration_never_rewrites_an_existing_athlete_club(client, db_session):
    """#915 : la quarantaine couvrait la ligne de résultat, pas la fiche. Déclarer un
    autre club sortait le membre du roster TCN, sans validation ni trace."""
    from app.models.athlete import Athlete

    existing = Athlete(nom="DUPONT", prenom="Jean", club="TRIATHLON CLUB NANTAIS")
    db_session.add(existing)
    db_session.commit()

    created = _created(client, db_session, _payload(club="AUTRE CLUB"))

    db_session.refresh(existing)
    assert created.athlete_id == existing.id
    assert existing.club == "TRIATHLON CLUB NANTAIS"


def test_a_pending_declaration_still_gives_a_new_athlete_its_declared_club(client, db_session):
    from app.models.athlete import Athlete

    created = _created(client, db_session, _payload(nom="NOUVEAU", club="AUTRE CLUB"))

    assert db_session.get(Athlete, created.athlete_id).club == "AUTRE CLUB"



# --- Contrat d'entrée resserré (#1019) ---------------------------------------


@pytest.mark.parametrize(
    "champ, valeur",
    [
        ("athlete_name", ""),
        ("athlete_name", "   "),
        ("event_name", ""),
        ("event_type", "xyz"),
        ("event_type", "triathlon_m"),
        ("status", "n'importe quoi"),
        ("rank_overall", -5),
        ("rank_overall", 0),
        ("rank_category", 0),
        ("rank_gender", -1),
        ("event_date", "31/12/2026"),
        ("event_date", "2026-02-30"),
        ("total_time", "abc"),
        ("swim_time", "20 min"),
        ("run_time", "00:61:00"),
        ("segments", [["swim1", "dix minutes"]]),
    ],
)
def test_une_saisie_hors_contrat_est_refusee_en_422(client, db_session, champ, valeur):
    payload = _payload()
    payload[champ] = valeur

    resp = client.post("/api/v1/participations", json=payload)

    assert resp.status_code == 422
    assert db_session.query(Participation).count() == 0


@pytest.mark.parametrize("champ", ["athlete_name", "event_name", "event_type"])
def test_un_champ_obligatoire_absent_est_refuse_en_422(client, champ):
    payload = _payload()
    del payload[champ]

    assert client.post("/api/v1/participations", json=payload).status_code == 422


@pytest.mark.parametrize(
    "champ, valeur",
    [
        ("status", ""),
        ("status", "DNF"),
        ("status", "DSQ"),
        ("event_date", None),
        ("total_time", ""),
        ("total_time", "1:59:00"),
        ("event_type", "swim-bike-xl"),
    ],
)
def test_une_saisie_conforme_reste_acceptee(client, champ, valeur):
    payload = _payload()
    payload[champ] = valeur

    assert client.post("/api/v1/participations", json=payload).status_code == 201


def test_les_noms_sont_debarrasses_des_blancs(client, db_session):
    payload = _payload(nom="  DUPONT  ")

    assert _created(client, db_session, payload).athlete.nom == "DUPONT"


def test_raw_data_envoye_est_ignore_et_jamais_persiste(client, db_session):
    payload = _payload()
    payload["raw_data"] = {"x": "y" * 10_000}

    resp = client.post("/api/v1/participations", json=payload)

    assert resp.status_code == 201
    assert db_session.query(Participation).one().raw_data in (None, {})



@pytest.mark.parametrize(
    "temps, accepte",
    [
        ("", True), ("0:00:00", True), ("1:05:30", True), ("01:05:30", True),
        ("100:00:00", True), (" 1:05:30 ", True),
        ("05:30", False), ("1:5:30", False), ("1:05:3", False), ("1:05:30.5", False),
        ("1:60:00", False), ("1:05:60", False), ("1000:00:00", False), ("1h05", False),
    ],
)
def test_le_format_de_temps_accepte_est_exactement_celui_documente(client, temps, accepte):
    """Formats consignés dans `docs/api/saisies-et-identifiants.md` (#1019), miroir du formulaire."""
    payload = _payload()
    payload["total_time"] = temps

    statut = client.post("/api/v1/participations", json=payload).status_code

    assert statut == (201 if accepte else 422)


def _oppose_jean_dupont(db_session):
    from app.core.identity import identity_hash
    from app.repositories import opposition_repository

    opposition = opposition_repository.create(
        db_session, identity_hash=identity_hash("DUPONT", "Jean"), requested_on=date(2026, 9, 1),
        applied_by_user_id=None,
    )
    db_session.commit()
    return opposition


def _stored_rows(db_session):
    from app.models.athlete import Athlete

    return tuple(db_session.query(model).count() for model in (Participation, Athlete, Course))


def test_a_manual_result_for_an_opposed_person_answers_like_a_quarantined_entry(client, db_session):
    """#1514 : la réponse publique ne dit plus qu'une personne s'est opposée, et rien n'est gardé."""
    opposition = _oppose_jean_dupont(db_session)

    opposed = client.post("/api/v1/participations", json=_payload())

    assert opposed.status_code == 201
    assert _stored_rows(db_session) == (0, 0, 0)

    db_session.delete(opposition)
    db_session.commit()
    accepted = client.post("/api/v1/participations", json=_payload())

    assert accepted.status_code == 201
    assert opposed.json() == accepted.json()
    assert opposed.json()["is_pending_validation"] is True


@pytest.mark.parametrize(
    "identity",
    [
        {"athlete_name": "DUPONT Jean / MARTIN Paul", "athlete_firstname": ""},
        {"athlete_name": "MARTIN", "athlete_firstname": "Paul", "team_name": "DUPONT Jean / MARTIN Paul"},
        {"athlete_name": "MARTIN", "athlete_firstname": "Paul", "team_name": "Jean Dupont"},
        {"athlete_name": "MARTIN", "athlete_firstname": "Paul", "team_name": "DUPONT Jean + MARTIN Paul"},
        {"athlete_name": "MARTIN", "athlete_firstname": "Paul", "team_name": "Paul Martin, Jean Dupont"},
        {"athlete_name": "Jean DUPONT & Paul MARTIN", "athlete_firstname": ""},
    ],
)
def test_a_manual_relay_naming_an_opposed_person_is_silently_dropped(client, db_session, identity):
    """#1506, #1514 : un libellé de relais (nom saisi ou nom d'équipe) qui nomme une personne opposée."""
    _oppose_jean_dupont(db_session)

    resp = client.post("/api/v1/participations", json={**_payload(), "is_relay": True, **identity})

    assert resp.status_code == 201
    assert "oppos" not in resp.text
    assert _stored_rows(db_session) == (0, 0, 0)


def test_an_opposed_manual_entry_meets_the_other_refusals_like_anyone(client, db_session):
    """#1514 : une saisie jeune est refusée pareil, qu'elle nomme ou non une personne opposée."""
    _oppose_jean_dupont(db_session)
    payload = {**_payload(club="ASPTT"), "category": "MIH"}

    opposed = client.post("/api/v1/participations", json=payload)
    other = client.post("/api/v1/participations", json={**payload, "athlete_name": "MARTIN"})

    assert opposed.status_code == 422
    assert (opposed.status_code, opposed.json()) == (other.status_code, other.json())


@pytest.mark.parametrize(
    ("event_name", "category"),
    [("Triathlon de Nantes", "MIH"), ("Triathlon de Nantes", "BEF"), ("Triathlon Jeunes", "V1H")],
)
def test_a_manual_youth_result_is_refused_like_the_import_drops_it(client, db_session, event_name, category):
    """#1280 : la saisie manuelle applique la règle jeunes de l'import (#881)."""
    payload = _payload(club="ASPTT")
    payload["event_name"] = event_name
    payload["category"] = category

    resp = client.post("/api/v1/participations", json=payload)

    assert resp.status_code == 422
    assert "jeune" in resp.json()["detail"]
    assert db_session.query(Participation).count() == 0
    assert db_session.query(Course).count() == 0


def test_a_manual_youth_result_of_a_tcn_member_is_accepted_like_the_import_keeps_it(client):
    """#1280 : même exception que l'import, qui garde un heat jeune portant un TCN (#1221)."""
    payload = _payload(club="TCN")
    payload["category"] = "MIH"

    assert client.post("/api/v1/participations", json=payload).status_code == 201


@pytest.mark.parametrize("field", [
    "athlete_firstname", "gender", "club", "format_label", "bib_number", "category", "team_name", "evidence_url",
])
def test_create_participation_refuses_an_oversized_text(client, field):
    assert client.post("/api/v1/participations", json=_payload() | {field: "a" * 2001}).status_code == 422


@pytest.mark.parametrize("segments", [[["s", "00:01:00"]] * 51, [["s" * 101, "00:01:00"]]])
def test_create_participation_refuses_oversized_segments(client, segments):
    assert client.post("/api/v1/participations", json=_payload() | {"segments": segments}).status_code == 422


@pytest.mark.parametrize("extra", [
    {"athlete_name": "DU\x00PONT"}, {"athlete_firstname": "Je\x00an"}, {"event_name": "Triathlon\x00"},
    {"club": "\x00"}, {"bib_number": "1\x002"}, {"team_name": "a\x00b"}, {"evidence_url": "https://e.fr/\x00"},
    {"segments": [["na\x00tation", "00:01:00"]]},
])
def test_create_participation_refuses_a_nul_character(client, db_session, extra):
    """PostgreSQL rejects it at insertion, SQLite does not: the schema has to."""
    assert client.post("/api/v1/participations", json=_payload() | extra).status_code == 422
    assert _stored_rows(db_session) == (0, 0, 0)

import os
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, text

from app.core.time import utcnow
from app.models.athlete import Athlete
from app.models.course import Course
from app.models.course_source import CourseSource
from app.models.participation import Participation
from app.repositories import athlete_repository, course_repository, participation_repository

_SQLITE_ONLY = pytest.mark.skipif(
    bool(os.environ.get("TEST_POSTGRES_URL")),
    reason="`EXPLAIN QUERY PLAN` est propre à SQLite ; le job PostgreSQL (#947) ne le lit pas.",
)


def test_get_or_create_dedups_on_identity(db_session):
    c1 = course_repository.get_or_create(
        db_session,
        name="Triathlon de Nantes",
        event_date=date(2026, 5, 16),
        event_type="triathlon-m",
        provider="klikego",
    )
    c2 = course_repository.get_or_create(
        db_session,
        name="Triathlon de Nantes",
        event_date=date(2026, 5, 16),
        event_type="triathlon-m",
        provider="klikego",
    )
    assert c1.id == c2.id


def test_different_event_type_is_distinct_course(db_session):
    c1 = course_repository.get_or_create(
        db_session, name="Tri X", event_date=date(2026, 5, 16), event_type="triathlon-s"
    )
    c2 = course_repository.get_or_create(
        db_session, name="Tri X", event_date=date(2026, 5, 16), event_type="triathlon-m"
    )
    assert c1.id != c2.id


def test_is_relay_makes_distinct_course(db_session):
    solo = course_repository.get_or_create(
        db_session,
        name="Triathlon de Nantes",
        event_date=date(2026, 5, 16),
        event_type="triathlon-m",
        is_relay=False,
    )
    relais = course_repository.get_or_create(
        db_session,
        name="Triathlon de Nantes",
        event_date=date(2026, 5, 16),
        event_type="triathlon-m",
        is_relay=True,
    )
    assert solo.id != relais.id
    assert solo.is_relay is False
    assert relais.is_relay is True


def test_get_by_identity_discriminates_on_is_relay(db_session):
    course_repository.get_or_create(
        db_session,
        name="Tri Y",
        event_date=date(2026, 6, 1),
        event_type="triathlon-s",
        is_relay=True,
    )
    found_solo = course_repository.get_by_identity(
        db_session, "Tri Y", date(2026, 6, 1), "triathlon-s", is_relay=False
    )
    found_relais = course_repository.get_by_identity(
        db_session, "Tri Y", date(2026, 6, 1), "triathlon-s", is_relay=True
    )
    assert found_solo is None
    assert found_relais is not None
    assert found_relais.is_relay is True


def test_get_by_active_source_retrouve_lepreuve_malgre_un_event_type_different(db_session):
    """#294 — la lecture qui retrouve un heat reclassé, `event_type` hors du filtre.

    C'est le champ qui a changé de valeur entre deux scrapes (`classify` affiné) :
    le chercher à l'égalité est précisément ce qui faisait naître une seconde
    `Course` à côté de la première.
    """
    url = "https://www.wiclax.com/mesquer-2026/resultats"
    course = course_repository.get_or_create(
        db_session,
        name="Triathlon de Mesquer S",
        event_date=date(2026, 6, 14),
        event_type="swimrun-s",
        source_url=url,
        provider="wiclax",
    )

    trouvee = course_repository.get_by_active_source(
        db_session,
        source_url=url,
        name="Triathlon de Mesquer S",
        event_date=date(2026, 6, 14),
        is_relay=False,
    )

    assert trouvee is not None
    assert trouvee.id == course.id


def test_get_by_active_source_ne_voit_pas_les_sources_passives(db_session):
    """D2 — une passive n'alimente aucun affichage (#279), elle ne classe rien.

    Sans le filtre `is_active`, coller la seconde publication d'une épreuve
    reclasserait un classement venu d'un autre chronométreur.
    """
    from app.repositories import course_source_repository

    course = course_repository.get_or_create(
        db_session,
        name="Triathlon de Mesquer S",
        event_date=date(2026, 6, 14),
        event_type="swimrun-s",
        source_url="https://k/mesquer",
        provider="klikego",
    )
    passive = course_source_repository.attach(
        db_session, course=course, url="https://w/mesquer", provider="wiclax"
    )
    assert passive.is_active is False

    assert (
        course_repository.get_by_active_source(
            db_session,
            source_url="https://w/mesquer",
            name="Triathlon de Mesquer S",
            event_date=date(2026, 6, 14),
            is_relay=False,
        )
        is None
    )


def test_get_by_active_source_discrimine_sur_le_nom_la_date_et_le_relais(db_session):
    """Les trois champs d'identité restés dans le filtre séparent bien deux heats
    d'une même URL — c'est le solo qui répond au solo, jamais le relais."""
    url = "https://www.wiclax.com/carnac/resultats"
    solo = course_repository.get_or_create(
        db_session,
        name="Triathlon de Carnac",
        event_date=date(2026, 6, 14),
        event_type="triathlon-s",
        source_url=url,
        provider="wiclax",
    )
    course_repository.get_or_create(
        db_session,
        name="Triathlon de Carnac",
        event_date=date(2026, 6, 14),
        event_type="triathlon-s",
        is_relay=True,
        source_url=url,
        provider="wiclax",
    )

    trouvee = course_repository.get_by_active_source(
        db_session,
        source_url=url,
        name="Triathlon de Carnac",
        event_date=date(2026, 6, 14),
        is_relay=False,
    )

    assert trouvee.id == solo.id
    assert (
        course_repository.get_by_active_source(
            db_session,
            source_url=url,
            name="Un autre nom",
            event_date=date(2026, 6, 14),
            is_relay=False,
        )
        is None
    )


def test_reclassify_updates_existing_course_instead_of_duplicating(db_session):
    """#294 — le geste lui-même : la ligne change de sport, elle ne se dédouble pas.

    Mesuré sur Mesquer 2026, 498 finishers rangés en `swimrun-s` alors que
    l'épreuve est un `triathlon-s`.
    """
    course = course_repository.get_or_create(
        db_session,
        name="Triathlon de Mesquer S",
        event_date=date(2026, 6, 14),
        event_type="swimrun-s",
        source_url="https://w/mesquer",
        provider="wiclax",
    )

    rendue = course_repository.reclassify(db_session, course, "triathlon-s")

    assert rendue.id == course.id
    assert course.event_type == "triathlon-s"
    assert db_session.query(Course).count() == 1


def test_reclassify_refuse_une_collision_didentite(db_session):
    """`uq_course_identity` d'abord : reclasser vers l'identité d'une épreuve déjà
    en base ferait tomber le flush sur la contrainte, en plein import. La ligne
    garde alors sa classification — c'est un doublon à fusionner (#287), pas une
    écriture à forcer."""
    occupante = course_repository.get_or_create(
        db_session,
        name="Triathlon de Mesquer S",
        event_date=date(2026, 6, 14),
        event_type="triathlon-s",
        source_url="https://autre/mesquer",
        provider="timepulse",
    )
    reclassee = course_repository.get_or_create(
        db_session,
        name="Triathlon de Mesquer S",
        event_date=date(2026, 6, 14),
        event_type="swimrun-s",
        source_url="https://w/mesquer",
        provider="wiclax",
    )

    rendue = course_repository.reclassify(db_session, reclassee, "triathlon-s")

    assert rendue.id == reclassee.id
    assert reclassee.event_type == "swimrun-s", "la contrainte prime sur le scrape"
    assert occupante.event_type == "triathlon-s"
    assert db_session.query(Course).count() == 2


def test_iter_all_filtre_par_provider_et_anciennete(db_session):
    from datetime import timedelta

    from app.core.time import utcnow

    # `source_url` en plus du provider, et ce n'est pas du décor depuis #279 : le
    # provider est porté par la **source**, dont l'URL est la raison d'être. Un
    # provider sans URL ne se range plus nulle part (cf.
    # `test_course_derived_source.test_a_provider_without_a_url_is_not_representable`).
    vieux = course_repository.get_or_create(
        db_session, name="Vieux", event_date=date(2025, 1, 1),
        event_type="triathlon-m", source_url="https://k/vieux", provider="klikego",
    )
    vieux.scraped_at = utcnow() - timedelta(days=40)
    frais = course_repository.get_or_create(
        db_session, name="Frais", event_date=date(2026, 1, 1),
        event_type="triathlon-m", source_url="https://t/frais", provider="timepulse",
    )
    frais.scraped_at = utcnow()
    db_session.flush()

    tous = course_repository.iter_all(db_session)
    assert {c.name for c in tous} == {"Vieux", "Frais"}

    klikego = course_repository.iter_all(db_session, provider="klikego")
    assert {c.name for c in klikego} == {"Vieux"}

    anciens = course_repository.iter_all(db_session, older_than_days=30)
    assert {c.name for c in anciens} == {"Vieux"}


def _epreuve_peuplee(db_session, nom, nb_participations):
    """Une épreuve et ses N résultats, chacun sur un athlète distinct."""
    from app.repositories import athlete_repository, participation_repository

    course = course_repository.get_or_create(
        db_session, name=nom, event_date=date(2026, 5, 17),
        event_type="triathlon-m", source_url=f"https://k/{nom}", provider="klikego",
    )
    db_session.flush()
    for indice in range(nb_participations):
        athlete = athlete_repository.get_or_create(
            db_session, nom=f"{nom}-{indice}", prenom="Coureur"
        )
        db_session.flush()
        participation_repository.create(
            db_session, athlete_id=athlete.id, course_id=course.id, bib_number=str(indice)
        )
    db_session.flush()
    return course


def test_delete_emporte_les_participations_de_l_epreuve(db_session):
    """AC1 — la cascade est portée par l'ORM (`delete-orphan`), pas par la DB."""
    from app.models.participation import Participation

    course = _epreuve_peuplee(db_session, "Supprimee", 3)
    course_id = course.id

    course_repository.delete(db_session, course)
    db_session.flush()

    assert course_repository.get(db_session, course_id) is None
    restantes = db_session.query(Participation).filter_by(course_id=course_id).count()
    assert restantes == 0


def _objectif_sur(db_session, course):
    from app.models.season_goal import SeasonGoal
    from app.models.user import User

    user = User(email="objectif@exemple.fr")
    db_session.add(user)
    db_session.flush()
    goal = SeasonGoal(user_id=user.id, season=2026, kind="race", course_id=course.id, race_name="X")
    db_session.add(goal)
    db_session.flush()
    return goal


@pytest.mark.dangling_references
def test_delete_detache_les_objectifs_de_saison(db_session):
    """`ON DELETE SET NULL` est inerte sur la base SQLite de dev : le détachement est explicite."""
    course = _epreuve_peuplee(db_session, "Cible", 1)
    goal = _objectif_sur(db_session, course)

    course_repository.delete(db_session, course)
    db_session.flush()
    db_session.refresh(goal)

    assert goal.course_id is None


@pytest.mark.dangling_references
def test_delete_all_detache_les_objectifs_de_saison(db_session):
    course = _epreuve_peuplee(db_session, "Cible", 1)
    goal = _objectif_sur(db_session, course)

    course_repository.delete_all(db_session)
    db_session.refresh(goal)

    assert goal.course_id is None


def test_delete_ne_touche_pas_les_epreuves_voisines(db_session):
    from app.models.participation import Participation

    cible = _epreuve_peuplee(db_session, "Cible", 2)
    voisine = _epreuve_peuplee(db_session, "Voisine", 2)
    voisine_id = voisine.id

    course_repository.delete(db_session, cible)
    db_session.flush()

    assert course_repository.get(db_session, voisine_id) is not None
    assert db_session.query(Participation).filter_by(course_id=voisine_id).count() == 2


@_SQLITE_ONLY
def test_le_filtre_scope_club_utilise_l_index_fonctionnel(db_session):
    """Non-régression #351 : `_filtered(club_only=True)` ne balaie plus `participations`.

    Sans index, le filtre de portée ne peut être servi que ligne à ligne — avec
    `tcn_clause(Participation.club)` (huit fonctions SQL imbriquées), mesuré 15-20x
    plus lent en production (876-1906 ms contre 92-109 ms, sondage #328). Depuis
    #1206 le filtre lit la colonne indexée `counts_for_tcn`. Ce test
    verrouille le **plan de requête**, pas un temps d'exécution : à cette échelle,
    SQLite en mémoire reste rapide même sans index (~13 ms mesurés sur la base de
    dev, 20 300 lignes, cf. le commit) — un test chronométré ne détecterait donc
    pas la régression qu'un retrait de l'index représenterait.

    Volume comparable à l'ordre de grandeur du sondage (des milliers de lignes,
    pas une poignée) : bulk-insert via le Core plutôt que le repository ligne à
    ligne, dont chaque `flush()` serait un aller-retour à cette échelle.
    """
    course = course_repository.get_or_create(
        db_session, name="Volume club", event_date=date(2026, 5, 18),
        event_type="triathlon-m",
    )
    db_session.flush()

    nb_participations = 3000
    db_session.execute(
        Athlete.__table__.insert(),
        [
            {"nom": f"Bulk{i}", "prenom": "Test", "gender": "", "birth_date": None,
             "club": None, "created_at": utcnow()}
            for i in range(nb_participations)
        ],
    )
    db_session.flush()
    athlete_ids = [
        row[0]
        for row in db_session.execute(
            select(Athlete.id).where(Athlete.nom.like("Bulk%")).order_by(Athlete.id)
        ).all()
    ]
    db_session.execute(
        Participation.__table__.insert(),
        [
            {
                "athlete_id": athlete_id,
                "course_id": course.id,
                "club": "Triathlon Club Nantais" if i % 50 == 0 else f"Autre Club {i}",
                "bib_number": str(i),
                "status": "finisher",
                "created_at": utcnow(),
            }
            for i, athlete_id in enumerate(athlete_ids)
        ],
    )
    db_session.flush()

    qobj = course_repository._filtered(
        db_session, name=None, event_type=None, club_only=True,
        date_from=None, date_to=None,
    )
    # Même forme que la requête réellement journalisée « lente » dans le sondage :
    # un `count(*)` enveloppant la sous-requête distincte, pas la liste paginée.
    count_stmt = select(func.count()).select_from(qobj.statement.subquery())
    compiled = count_stmt.compile(db_session.bind, compile_kwargs={"literal_binds": True})

    plan = [tuple(row) for row in db_session.execute(text(f"EXPLAIN QUERY PLAN {compiled}"))]

    plan_text = " | ".join(str(row) for row in plan)
    assert "ix_participations_counts_for_tcn" in plan_text, plan_text


def test_reset_scraped_at_all_remet_toutes_les_epreuves_a_null(db_session):
    a = course_repository.get_or_create(
        db_session, name="Tri A", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    b = course_repository.get_or_create(
        db_session, name="Tri B", event_date=date(2026, 5, 2), event_type="triathlon-m"
    )
    course_repository.touch_scraped_at(db_session, a)
    course_repository.touch_scraped_at(db_session, b)
    db_session.flush()

    touchees = course_repository.reset_scraped_at_all(db_session)

    assert touchees == 2
    db_session.expire(a)
    db_session.expire(b)
    assert course_repository.get(db_session, a.id).scraped_at is None
    assert course_repository.get(db_session, b.id).scraped_at is None


def test_delete_all_supprime_toutes_les_epreuves_sources_et_resultats(db_session):
    from app.repositories import course_source_repository

    a = course_repository.get_or_create(
        db_session, name="Tri A", event_date=date(2026, 5, 1), event_type="triathlon-m",
        source_url="https://k/a", provider="klikego",
    )
    # Une épreuve à sources multiples (#278) : le DELETE de masse ne doit pas
    # ne cibler que la source active.
    course_source_repository.add(db_session, course=a, url="https://w/a", provider="wiclax")
    course_repository.get_or_create(
        db_session, name="Tri B", event_date=date(2026, 5, 2), event_type="triathlon-m",
        source_url="https://k/b", provider="klikego",
    )
    athlete = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    db_session.flush()
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=a.id, bib_number="1"
    )
    db_session.flush()

    efface = course_repository.delete_all(db_session)

    assert efface == 2
    # Lecture agrégée fraîche, pas `course_repository.get(db_session, a.id)` :
    # `a`/`b` sont dans l'identity map depuis avant le `DELETE` de masse, et
    # `delete_all` ne les périme pas (même choix que `participation_repository
    # .delete_all` — voir sa docstring) ; les relire par ORM sur cette session
    # testerait une staleté connue et acceptée, pas le comportement du dépôt.
    assert db_session.query(Course).count() == 0
    assert db_session.query(CourseSource).count() == 0
    assert db_session.query(Participation).count() == 0


# --- Géocodage persisté (#579) -----------------------------------------------


def test_coordinates_by_id_ne_rend_que_les_epreuves_geocodees(db_session):
    geocodee = course_repository.get_or_create(
        db_session, name="Tri Géocodée", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    geocodee.latitude, geocodee.longitude = 47.2181, -1.5528
    pas_geocodee = course_repository.get_or_create(
        db_session, name="Tri Pas Géocodée", event_date=date(2026, 5, 2), event_type="triathlon-m"
    )
    db_session.flush()

    coords = course_repository.coordinates_by_id(
        db_session, [geocodee.id, pas_geocodee.id]
    )

    assert coords == {geocodee.id: (47.2181, -1.5528)}


def test_coordinates_by_id_liste_vide_ne_requete_pas(db_session):
    assert course_repository.coordinates_by_id(db_session, []) == {}


def test_list_missing_geocode_ecarte_les_epreuves_deja_geocodees(db_session):
    geocodee = course_repository.get_or_create(
        db_session, name="Tri Géocodée", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    geocodee.latitude, geocodee.longitude = 47.2, -1.5
    jamais_tentee = course_repository.get_or_create(
        db_session, name="Tri Jamais Tentée", event_date=date(2026, 5, 2), event_type="triathlon-m"
    )
    db_session.flush()

    cibles = course_repository.list_missing_geocode(db_session, retry_after=utcnow())

    assert [c.id for c in cibles] == [jamais_tentee.id]


def test_list_missing_geocode_ecarte_un_echec_encore_frais(db_session):
    """Un échec récent (`geocoded_at` posé, coordonnées nulles) n'est pas retenté."""
    echec_recent = course_repository.get_or_create(
        db_session, name="Tri Échec Récent", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    echec_recent.geocoded_at = utcnow()
    db_session.flush()

    cibles = course_repository.list_missing_geocode(
        db_session, retry_after=utcnow() - timedelta(days=7)
    )

    assert cibles == []


def test_list_missing_geocode_retente_un_echec_perime(db_session):
    """Passé le délai `retry_after`, l'échec redevient une cible."""
    echec_perime = course_repository.get_or_create(
        db_session, name="Tri Échec Périmé", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    echec_perime.geocoded_at = utcnow() - timedelta(days=30)
    db_session.flush()

    cibles = course_repository.list_missing_geocode(
        db_session, retry_after=utcnow() - timedelta(days=7)
    )

    assert [c.id for c in cibles] == [echec_perime.id]


def test_list_missing_geocode_respecte_limit(db_session):
    for index in range(3):
        course_repository.get_or_create(
            db_session, name=f"Tri {index}", event_date=date(2026, 5, index + 1),
            event_type="triathlon-m",
        )
    db_session.flush()

    cibles = course_repository.list_missing_geocode(db_session, retry_after=utcnow(), limit=2)

    assert len(cibles) == 2


def test_save_geocode_attempt_persiste_un_succes(db_session):
    course = course_repository.get_or_create(
        db_session, name="Tri Succès", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    db_session.flush()

    course_repository.save_geocode_attempt(db_session, course, (47.2181, -1.5528))

    assert course.latitude == 47.2181
    assert course.longitude == -1.5528
    assert course.geocoded_at is not None


def test_relocating_a_course_clears_its_weather(db_session):
    """#1370 : une épreuve déplacée (#1256) redemande la météo de son vrai lieu."""
    course = course_repository.get_or_create(
        db_session, name="Tri Déplacé", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    course.latitude, course.longitude = 16.0, -61.7
    course.weather_temperature_c, course.weather_fetched_at = 28.0, utcnow()
    db_session.flush()

    course_repository.save_geocode_attempt(db_session, course, (16.0, -61.7))
    assert course.weather_temperature_c == 28.0

    course_repository.save_geocode_attempt(db_session, course, (47.8, -1.7))
    assert course.weather_temperature_c is None
    assert course.weather_fetched_at is None


def _weathered_course(db_session, name):
    course = course_repository.get_or_create(
        db_session, name=name, event_date=date(2025, 6, 1), event_type="triathlon-m"
    )
    course.latitude, course.longitude = 47.2, -1.55
    db_session.flush()
    course_repository.save_weather(
        db_session, course, temperature_c=21.0, wind_kmh=10.0, precipitation_mm=0.0
    )
    return course


def test_redating_a_course_clears_its_weather(db_session):
    """#1468 : la météo d'un autre jour est redemandée après `redate`."""
    course = _weathered_course(db_session, "Tri Redaté")

    course_repository.redate(db_session, course, date(2025, 9, 14))

    assert course.weather_temperature_c is None
    assert course.weather_wind_kmh is None
    assert course.weather_precipitation_mm is None
    assert course in course_repository.list_missing_weather(db_session, dated_before=date(2026, 1, 1))


def test_same_date_keeps_the_weather(db_session):
    course = _weathered_course(db_session, "Tri Même Date")

    course_repository.redate(db_session, course, date(2025, 6, 1))
    course_repository.update_identity(db_session, course, event_date=date(2025, 6, 1), name="Tri Même Date")

    assert course.weather_temperature_c == 21.0
    assert course.weather_fetched_at is not None


def test_save_geocode_attempt_persiste_un_echec_sans_coordonnees(db_session):
    course = course_repository.get_or_create(
        db_session, name="Tri Échec", event_date=date(2026, 5, 1), event_type="triathlon-m"
    )
    db_session.flush()

    course_repository.save_geocode_attempt(db_session, course, None)

    assert course.latitude is None
    assert course.longitude is None
    assert course.geocoded_at is not None


def test_scope_club_selects_courses_without_distinct(db_session):
    """#918: PostgreSQL has no equality operator for `json`, so a `SELECT DISTINCT`
    over `courses` (which carries `quality_issues`) fails at planning time."""
    from sqlalchemy.dialects import postgresql

    qobj = course_repository._filtered(
        db_session, name=None, event_type=None, club_only=True,
        date_from=None, date_to=None,
    )
    sql = str(qobj.statement.compile(dialect=postgresql.dialect()))
    assert "DISTINCT" not in sql.upper(), sql


def test_scope_club_lists_a_course_once_despite_several_club_members(db_session):
    course = course_repository.get_or_create(
        db_session, name="Tri club", event_date=date(2026, 5, 18), event_type="triathlon-m",
    )
    for i in range(3):
        athlete = athlete_repository.get_or_create(db_session, nom=f"MEMBRE{i}", prenom="Test")
        participation_repository.create(
            db_session, athlete_id=athlete.id, course_id=course.id, bib_number=str(i),
            club="Triathlon Club Nantais",
        )
    db_session.flush()

    assert [c.id for c in course_repository.list_all(db_session, club_only=True, hide_pending_only=False)] == [course.id]
    assert course_repository.count_all(db_session, club_only=True, hide_pending_only=False) == 1


@_SQLITE_ONLY
def test_active_source_url_lookup_uses_the_url_index(db_session):
    """Every URL lookup filters on the active source's URL (#1025)."""
    from app.models.course_source import CourseSource

    query = course_repository._by_active_source(db_session, CourseSource.url == "https://x")
    compiled = query.statement.compile(db_session.bind, compile_kwargs={"literal_binds": True})

    plan = [tuple(row) for row in db_session.execute(text(f"EXPLAIN QUERY PLAN {compiled}"))]

    plan_text = " | ".join(str(row) for row in plan)
    assert "ix_course_sources_url_active" in plan_text, plan_text



def test_identity_lookups_and_renames_use_the_cleaned_name(db_session):
    """Stored clean by `get_or_create`, the name must be looked up clean too (#1088, review)."""
    course = course_repository.get_or_create(
        db_session, name="Swimrun Dinard", event_date=date(2026, 5, 1), event_type="swimrun"
    )

    assert course_repository.get_by_identity(
        db_session, "Swimrun  Dinard ", date(2026, 5, 1), "swimrun", False
    ) is course

    course_repository.update_identity(db_session, course, name="  Swimrun   Dinard 2026 ")
    assert course.name == "Swimrun Dinard 2026"


def test_get_or_create_cleans_the_course_name_whitespace(db_session):
    """Manual entry stored `Swimrun Dinard Côté d'Émeraude ` as is (#1088)."""
    course = course_repository.get_or_create(
        db_session, name="  Swimrun   Dinard ", event_date=date(2026, 5, 1), event_type="swimrun"
    )
    meme = course_repository.get_or_create(
        db_session, name="Swimrun Dinard", event_date=date(2026, 5, 1), event_type="swimrun"
    )

    assert course.name == "Swimrun Dinard"
    assert meme.id == course.id


# ── Compteurs dénormalisés sous écritures concurrentes (#1099) ───────────────


def _two_sessions(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401
    from app.core.database import Base
    from tests.conftest import enforce_foreign_keys

    engine = create_engine(f"sqlite:///{tmp_path / 'counts.db'}")
    enforce_foreign_keys(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    return engine, factory(), factory()


def test_concurrent_count_adjustments_keep_every_delta(tmp_path):
    engine, first, second = _two_sessions(tmp_path)
    try:
        course = Course(name="Tri", event_type="triathlon-m", participation_count=5, tcn_count=2)
        first.add(course)
        first.commit()
        stale = first.get(Course, course.id)
        assert stale.participation_count == 5

        other = second.get(Course, course.id)
        course_repository.adjust_counts(second, other, participation_delta=1)
        second.commit()

        course_repository.adjust_counts(first, stale, participation_delta=1)
        first.commit()

        assert stale.participation_count == 7
    finally:
        first.close()
        second.close()
        engine.dispose()


def test_recount_reads_rows_written_by_another_session(tmp_path):
    engine, first, second = _two_sessions(tmp_path)
    try:
        course = Course(name="Tri", event_type="triathlon-m")
        athlete = Athlete(nom="DUPONT", prenom="Jean")
        first.add_all([course, athlete])
        first.flush()
        first.add(Participation(course_id=course.id, athlete_id=athlete.id, bib_number="1", club="TCN"))
        first.commit()
        loaded = first.get(Course, course.id)

        second.add(Participation(course_id=course.id, athlete_id=athlete.id, bib_number="2"))
        second.add(
            Participation(
                course_id=course.id, athlete_id=athlete.id, bib_number="3", is_pending_validation=True
            )
        )
        second.commit()

        course_repository.recount(first, loaded)
        first.commit()

        assert loaded.participation_count == 2
    finally:
        first.close()
        second.close()
        engine.dispose()


@pytest.mark.parametrize("event_date", [date(2026, 5, 17), None])
def test_get_or_create_rereads_the_course_when_the_insert_is_refused(db_session, monkeypatch, event_date):
    """Two concurrent creations both miss the read; the constraint settles it (#1981)."""
    if event_date is None and db_session.get_bind().dialect.name != "postgresql":
        pytest.skip("NULLS NOT DISTINCT: PostgreSQL only")
    identity = {"name": "Triathlon de Nantes", "event_date": event_date, "event_type": "triathlon-m"}
    first = course_repository.get_or_create(db_session, **identity)
    pending = course_repository.get_or_create(db_session, **{**identity, "name": "Autre"})
    real = course_repository.get_by_identity
    answers = iter([None])
    monkeypatch.setattr(course_repository, "get_by_identity", lambda *a: next(answers, real(*a)))

    again = course_repository.get_or_create(db_session, **identity, source_url="https://k/x", provider="klikego")

    assert again.id == first.id
    assert db_session.query(Course).count() == 2
    assert pending.id is not None

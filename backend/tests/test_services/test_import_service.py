import contextlib
import json
from collections import Counter
from datetime import date, timedelta
from types import SimpleNamespace

import psycopg.errors
import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    DomainError,
    ProviderNotSupportedError,
    ResultsUnavailableError,
    ScraperError,
)
from app.core.time import utcnow
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import (
    athlete_repository,
    course_repository,
    course_source_repository,
    participation_repository,
    tcn_count_repository,
    user_repository,
)
from app.scrapers.base import (
    FanoutTrace,
    MissingResultsError,
    ScrapedResult,
    UnhandledUrlError,
)
from app.services import (
    admin_actions,
    course_rescrape_service,
    deadlock,
    import_dispatch,
    import_fields,
    import_persistence,
    import_service,
    quality,
)
from tests.conftest import save_entry


def _settings() -> Settings:
    return Settings(cache_ttl_in_progress_seconds=600, cache_ttl_finished_seconds=2592000)


def _result(bib, nom, prenom="Jean", **kw) -> ScrapedResult:
    # `source_url` = URL de l'épreuve importée, comme le posent tous les
    # scrapers réels sur chacun de leurs résultats. Depuis #156,
    # `mapping.get_or_create_course` la retient en priorité pour `Course.source_url`
    # (clé de cache TTL) — un placeholder distinct (l'ancien "http://detail")
    # casserait le cache re-scrape de `cached_result`.
    base = dict(
        source_url=URL,
        provider="klikego",
        athlete_name=nom,
        athlete_firstname=prenom,
        bib_number=bib,
        event_name="Triathlon de Nantes",
        event_date=date(2026, 5, 16),
        event_type="triathlon-m",
        total_time="01:59:00",
    )
    base.update(kw)
    return ScrapedResult(**base)


URL ="https://www.klikego.com/resultats/event/123"


def _counters(out: dict) -> dict:
    """Sous-ensemble compteurs, indépendant du reste du contrat.

    Les tests historiques comparent `imported`/`updated`/`skipped`/`reconciled` en
    dict strict — ajouter `courses` (#135) casserait chacun sans rien apprendre.
    Ce filtre garde le sens (l'assertion porte sur les seuls compteurs) et laisse
    le contrat s'étendre sans re-toucher les tests.
    """
    return {k: out[k] for k in ("imported", "updated", "skipped", "reconciled")}


def test_import_ne_resout_la_course_qu_une_fois_par_lot(db_session, patch_scraper, monkeypatch):
    """`_Persister.add()` doit consulter son cache avant `mapping.get_or_create_course` (#759).

    Sans cache, chaque participation d'une même course re-résout la course depuis
    zéro (doublon, get_or_create, attach) — mesuré à ~7000 requêtes sur une course
    à 2396 participants en prod.
    """
    original = import_persistence.mapping.get_or_create_course
    appels = []

    def _compte(db, scraped, event_url):
        appels.append(scraped.bib_number)
        return original(db, scraped, event_url)

    monkeypatch.setattr(import_persistence.mapping, "get_or_create_course", _compte)

    patch_scraper([_result(str(i), "DUPONT", prenom=f"P{i}") for i in range(5)])
    import_service.import_event(db_session, URL, _settings())

    assert len(appels) == 1


def test_import_creates_entities_then_a_reimport_is_cached(db_session, patch_scraper):
    patch_scraper([_result("1", "DUPONT"), _result("2", "MARTIN")])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 2, "updated": 0, "skipped": 0, "reconciled": 0}
    assert len(participation_repository.list_participations(db_session, page_size=100)) == 2

    # 2e import immédiat → court-circuité par le cache TTL, `updated: 0` compris
    out = import_service.import_event(db_session, URL, _settings())
    assert out["cached"] is True
    assert out["imported"] == 0
    assert out["updated"] == 0
    assert out["skipped"] == 2


def test_import_stamps_the_active_source_and_leaves_passive_ones_alone(db_session, patch_scraper):
    """`course_sources.last_scraped_at` had no writer at all (#1087)."""
    patch_scraper([_result("1", "DUPONT")])
    import_service.import_event(db_session, URL, _settings())
    course = course_repository.get_latest_by_source_url(db_session, URL)
    passive = course_source_repository.add(
        db_session, course=course, url="https://www.klikego.com/resultats/autre/9", provider="klikego"
    )
    course.scraped_at = utcnow() - timedelta(days=40)
    db_session.commit()  # expiration visible sous le verrou d'URL (#1024)

    import_service.import_event(db_session, URL, _settings())

    active = course_source_repository.get_active(db_session, course.id)
    assert active.last_scraped_at is not None
    assert active.last_scraped_at >= utcnow() - timedelta(minutes=1)
    assert passive.last_scraped_at is None


def test_reimport_respecte_un_club_corrige_a_la_main(db_session, patch_scraper):
    """#439, SC-008 — la correction manuelle du club survit à un réimport complet.

    Les deux coureurs de l'épreuve sont traités par le **même** appel de
    `resolve` : celui dont le club a été corrigé garde sa valeur, l'autre suit le
    chronométreur. C'est le seul test qui éprouve l'invariant sur le chemin réel
    d'import plutôt que sur le repository seul.
    """
    patch_scraper(
        [
            _result("1", "VERROU", prenom="Vera", club="ASPTT NANTES"),
            _result("2", "SUIVEUR", prenom="Sam", club="ASPTT NANTES"),
        ]
    )
    import_service.import_event(db_session, URL, _settings())

    auteur = user_repository.create(db_session, email="admin@exemple.fr")
    db_session.flush()
    verrouille = athlete_repository.get_by_identity_keys(db_session, "VERROU", "Vera")
    admin_actions.update_athlete(
        db_session,
        athlete_id=verrouille.id,
        fields={"club": "TRI CLUB NANTAIS"},
        user_id=auteur.id,
    )

    # Le chronométreur, lui, ignore la correction et publie son propre libellé.
    patch_scraper(
        [
            _result("1", "VERROU", prenom="Vera", club="ASPTT NANTES 44"),
            _result("2", "SUIVEUR", prenom="Sam", club="ASPTT NANTES 44"),
        ]
    )
    import_service.import_event(db_session, URL, _settings(), force=True)

    assert athlete_repository.get(db_session, verrouille.id).club == "TRI CLUB NANTAIS"
    suiveur = athlete_repository.get_by_identity_keys(db_session, "SUIVEUR", "Sam")
    assert suiveur.club == "ASPTT NANTES 44"


_OLD_URL = "https://www.klikego.com/resultats/event/2024"


def test_importing_an_older_race_keeps_the_current_club(db_session, patch_scraper):
    """#965: the latest race run sets the club, not the latest race imported."""
    patch_scraper([_result("1", "RECENT", prenom="Rita", club="TRIATHLON CLUB NANTAIS")])
    import_service.import_event(db_session, URL, _settings())

    patch_scraper([
        _result(
            "7", "RECENT", prenom="Rita", club="TRIATHLON ATLANTIQUE CARQUEFOU",
            source_url=_OLD_URL, event_name="Triathlon d'antan", event_date=date(2024, 5, 4),
        )
    ])
    import_service.import_event(db_session, _OLD_URL, _settings())

    athlete = athlete_repository.get_by_identity_keys(db_session, "RECENT", "Rita")
    assert athlete.club == "TRIATHLON CLUB NANTAIS"


def test_importing_a_newer_race_updates_the_club(db_session, patch_scraper):
    """#965: the other way round, a more recent race moves the club along."""
    patch_scraper([
        _result(
            "7", "MOBILE", prenom="Max", club="TRIATHLON ATLANTIQUE CARQUEFOU",
            source_url=_OLD_URL, event_name="Triathlon d'antan", event_date=date(2024, 5, 4),
        )
    ])
    import_service.import_event(db_session, _OLD_URL, _settings())

    patch_scraper([_result("1", "MOBILE", prenom="Max", club="TRIATHLON CLUB NANTAIS")])
    import_service.import_event(db_session, URL, _settings())

    athlete = athlete_repository.get_by_identity_keys(db_session, "MOBILE", "Max")
    assert athlete.club == "TRIATHLON CLUB NANTAIS"

    # Rescraping the older race afterwards must not bring its club back: this
    # is where import order used to win.
    patch_scraper([
        _result(
            "7", "MOBILE", prenom="Max", club="TRIATHLON ATLANTIQUE CARQUEFOU",
            source_url=_OLD_URL, event_name="Triathlon d'antan", event_date=date(2024, 5, 4),
        )
    ])
    import_service.import_event(db_session, _OLD_URL, _settings(), force=True)

    assert athlete_repository.get(db_session, athlete.id).club == "TRIATHLON CLUB NANTAIS"


def test_manual_entry_compares_the_course_date_like_the_import(db_session, patch_scraper):
    """#965, review: both paths compare the date of the course the result lands
    on, not the date the source claims. Here the manual entry is reconciled by
    rule R onto an older course while claiming a newer date."""
    patch_scraper([_result("1", "MEME", prenom="Mia", club="TRIATHLON CLUB NANTAIS")])
    import_service.import_event(db_session, URL, _settings())
    bc_url = "https://resultats.breizhchrono.com/resultats-courses/tri-ancien-1488071608761-5/tri-m"
    course_repository.get_or_create(
        db_session, name="Tri ancien", event_date=date(2024, 5, 4), event_type="triathlon-m",
        source_url=bc_url, provider="breizhchrono",
    )
    db_session.flush()

    save_entry(db_session, ScrapedResult(
        source_url=bc_url, provider="breizhchrono", athlete_name="MEME", athlete_firstname="Mia",
        bib_number="42", event_name="Autre nom", event_date=date(2026, 10, 1),
        event_type="triathlon-m", total_time="01:59:00", club="TRIATHLON ATLANTIQUE CARQUEFOU",
    ))

    athlete = athlete_repository.get_by_identity_keys(db_session, "MEME", "Mia")
    assert athlete.club == "TRIATHLON CLUB NANTAIS"


def test_reimport_backfills_empty_gender_but_keeps_known_one(db_session, patch_scraper):
    """#964: batch resolution fills an empty gender from a later import and
    never overwrites a gender already set, same rule as `resolve`."""
    patch_scraper(
        [
            _result("1", "SANSEXE", prenom="Alex", gender=""),
            _result("2", "GENRE", prenom="Lou", gender="M"),
        ]
    )
    import_service.import_event(db_session, URL, _settings())

    patch_scraper(
        [
            _result("1", "SANSEXE", prenom="Alex", gender="F"),
            _result("2", "GENRE", prenom="Lou", gender="F"),
        ]
    )
    import_service.import_event(db_session, URL, _settings(), force=True)

    assert athlete_repository.get_by_identity_keys(db_session, "SANSEXE", "Alex").gender == "F"
    assert athlete_repository.get_by_identity_keys(db_session, "GENRE", "Lou").gender == "M"


def test_import_normalizes_the_gender_to_m_f_or_empty(db_session, patch_scraper):
    """#936: `H`, `Femme`, `X` published by providers land as `M`, `F`, `""`."""
    patch_scraper(
        [
            _result("1", "HOMME", prenom="Hugo", gender="H"),
            _result("2", "FEMME", prenom="Fanny", gender="Femme"),
            _result("3", "AUTRE", prenom="Alix", gender="X"),
        ]
    )
    import_service.import_event(db_session, URL, _settings())

    assert athlete_repository.get_by_identity_keys(db_session, "HOMME", "Hugo").gender == "M"
    assert athlete_repository.get_by_identity_keys(db_session, "FEMME", "Fanny").gender == "F"
    assert athlete_repository.get_by_identity_keys(db_session, "AUTRE", "Alix").gender == ""


def test_reimport_backfills_a_normalized_gender(db_session, patch_scraper):
    """#936: the backfill of an empty gender goes through the same normalizer,
    and an unreadable value (`X`) backfills nothing."""
    patch_scraper([_result("1", "VIDE", prenom="Cam", gender=""), _result("2", "RESTE", prenom="Sam", gender="")])
    import_service.import_event(db_session, URL, _settings())

    patch_scraper([_result("1", "VIDE", prenom="Cam", gender="W"), _result("2", "RESTE", prenom="Sam", gender="X")])
    import_service.import_event(db_session, URL, _settings(), force=True)

    assert athlete_repository.get_by_identity_keys(db_session, "VIDE", "Cam").gender == "F"
    assert athlete_repository.get_by_identity_keys(db_session, "RESTE", "Sam").gender == ""


def test_import_skips_youth_heats_and_rows(db_session, patch_scraper):
    """#881: an event import no longer brings children's results in, whether
    the heat name or the row category says so. Cadets stay imported."""
    patch_scraper(
        [
            _result("1", "ADULTE", prenom="Ada"),
            _result("2", "ENFANT", prenom="Eli", event_name="Triathlon de Nantes - Poussins"),
            _result("3", "MINIME", prenom="Max", category="MIH"),
            _result("4", "CADET", prenom="Cal", category="CAH"),
        ]
    )

    out = import_service.import_event(db_session, URL, _settings())

    assert out["imported"] == 2
    assert athlete_repository.get_by_identity_keys(db_session, "ENFANT", "Eli") is None
    assert athlete_repository.get_by_identity_keys(db_session, "MINIME", "Max") is None
    assert athlete_repository.get_by_identity_keys(db_session, "CADET", "Cal") is not None


@pytest.mark.parametrize(
    ("rows", "imported"),
    [
        pytest.param(
            [
                _result("1", "ADULTE", prenom="Ada"),
                _result("2", "MINIME", prenom="Max", category="MIH", club="TRIATHLON CLUB NANTAIS"),
                _result("3", "BENJAMIN", prenom="Ben", category="BEH", club="ASPTT NANTES"),
            ],
            3,
            id="tcn-youth-keeps-all-youth-rows",
        ),
        pytest.param(
            [
                _result("1", "ADULTE", prenom="Ada", club="TRIATHLON CLUB NANTAIS"),
                _result("2", "BENJAMIN", prenom="Ben", category="BEH", club="ASPTT NANTES"),
            ],
            1,
            id="tcn-adult-only-drops-youth-rows",
        ),
    ],
)
def test_import_keeps_a_mixed_heat_youth_rows_only_with_a_tcn_youth(
    db_session, patch_scraper, rows, imported
):
    """#1221: a heat carrying at least one TCN youth keeps all its youth rows;
    without a TCN youth, #881 still applies, even when an adult is TCN."""
    patch_scraper(rows)

    out = import_service.import_event(db_session, URL, _settings())

    assert out["imported"] == imported


def test_import_keeps_a_youth_named_heat_with_a_tcn_youth_only(db_session, patch_scraper):
    """#1221: a heat youth by its name follows the same rule, heat by heat."""
    gardee = "Triathlon de Nantes - Poussins"
    ecartee = "Triathlon de Nantes - Pupilles"
    patch_scraper(
        [
            _result("1", "POUSSIN", prenom="Paul", event_name=gardee, club="TRIATHLON CLUB NANTAIS"),
            _result("2", "AUTRE", prenom="Alix", event_name=gardee, club="ASPTT NANTES"),
            _result("3", "PUPILLE", prenom="Pia", event_name=ecartee, club="ASPTT NANTES"),
        ]
    )

    out = import_service.import_event(db_session, URL, _settings())

    assert out["imported"] == 2
    assert athlete_repository.get_by_identity_keys(db_session, "PUPILLE", "Pia") is None


def test_import_does_not_count_excluded_youth_ranks_as_gaps(db_session, patch_scraper):
    """#1222: a mixed ranking whose youth rows are excluded stays reliable."""
    from app.models.course import Course

    patch_scraper(
        [
            _result("1", "PREMIER", prenom="Ada", rank_overall=1),
            _result("2", "MINIME", prenom="Max", category="MIH", rank_overall=2),
            _result("3", "TROISIEME", prenom="Tom", rank_overall=3),
        ]
    )

    import_service.import_event(db_session, URL, _settings())

    course = db_session.query(Course).one()
    assert "rank_gap" not in (course.quality_issues or {})
    assert course.is_reliable_computed is True


def test_import_locks_every_course_it_writes(db_session, patch_scraper, monkeypatch):
    """#982: an import waits on the course lock an admin gesture holds, instead
    of writing under it; the admin gesture, in turn, gets a 409."""
    from app.repositories import lock_repository

    verrouillees = []
    monkeypatch.setattr(lock_repository, "lock_course", lambda _db, cid: verrouillees.append(cid))
    patch_scraper([
        _result("1", "UN", event_name="Epreuve A"),
        _result("2", "DEUX", event_name="Epreuve A"),
        _result("3", "TROIS", event_name="Epreuve B"),
    ])

    import_service.import_event(db_session, URL, _settings())

    assert len(verrouillees) == 2
    assert len(set(verrouillees)) == 2


def test_import_recreates_a_course_deleted_while_it_waited_on_the_lock(
    db_session, patch_scraper, monkeypatch
):
    """Revue de lot 6 : l'import attend le verrou d'une épreuve qu'un admin est
    en train de supprimer. Au réveil, la ligne n'existe plus : il la résout de
    nouveau au lieu d'écrire sous une clé étrangère morte."""
    from sqlalchemy.orm import sessionmaker

    from app.models.course import Course
    from app.repositories import lock_repository

    patch_scraper([_result("1", "PREMIER")])
    import_service.import_event(db_session, URL, _settings())
    course = course_repository.get_latest_by_source_url(db_session, URL)
    course.scraped_at = utcnow() - timedelta(days=40)
    db_session.commit()
    supprimee = []

    def _lock_course(db, course_id):
        # Le geste admin qui tenait le verrou vient de commiter la suppression.
        if not supprimee:
            supprimee.append(course_id)
            autre = sessionmaker(bind=db.get_bind())()
            autre.delete(autre.get(Course, course_id))
            autre.commit()
            autre.close()

    monkeypatch.setattr(lock_repository, "lock_course", _lock_course)
    patch_scraper([_result("1", "PREMIER"), _result("2", "SECOND")])

    out = import_service.import_event(db_session, URL, _settings())

    assert supprimee
    assert out["imported"] == 2
    recree = course_repository.get_latest_by_source_url(db_session, URL)
    assert participation_repository.count_for_course(db_session, recree.id) == 2


def test_concurrent_import_of_the_same_url_reuses_the_committed_result(
    db_session, patch_scraper, monkeypatch
):
    """#1024: two imports of one URL are serialized on an advisory lock. The
    second, once it holds the lock, sees the first one's commit through the
    cache check and writes nothing more."""
    from app.repositories import lock_repository

    patch_scraper([_result("1", "PREMIER")])
    concurrent_fait = []

    def _lock_import_url(db, url):
        # Pendant que ce second import attendait le verrou, le premier a commité.
        if not concurrent_fait:
            concurrent_fait.append(url)
            monkeypatch.setattr(lock_repository, "lock_import_url", lambda *_: None)
            # L'autre import tourne dans un autre process : il ne voit pas le marqueur (#2000).
            with monkeypatch.context() as autre_process:
                autre_process.setattr(import_service, "scraping", lambda *_, **__: contextlib.nullcontext())
                import_service.import_event(db, URL, _settings())

    monkeypatch.setattr(lock_repository, "lock_import_url", _lock_import_url)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert concurrent_fait == [URL]
    assert phases[-1]["phase"] == "done"
    assert phases[-1]["imported"] == 0
    course = course_repository.get_latest_by_source_url(db_session, URL)
    assert participation_repository.count_for_course(db_session, course.id) == 1


def test_a_forced_import_takes_the_url_lock_without_the_cache_check(
    db_session, patch_scraper, monkeypatch
):
    from app.repositories import lock_repository

    verrous = []
    monkeypatch.setattr(lock_repository, "lock_import_url", lambda _db, url: verrous.append(url))
    patch_scraper([_result("1", "FORCE")])

    import_service.import_event(db_session, URL, _settings(), force=True)

    assert verrous == [URL]


def test_a_lap_count_course_is_marked_and_left_out_of_time_statistics(db_session, patch_scraper):
    """#993: on a fixed-duration race, the time does not measure the
    performance. The course carries the format; the time histogram and the
    comparison to reference positions leave it out."""
    from app.services import participation_stats_service, stats_service

    patch_scraper([
        _result("1", "UN", rank_overall=1, total_time="02:00:20", ranked_by_laps=True),
        _result("2", "DEUX", rank_overall=2, total_time="02:00:30", ranked_by_laps=True),
    ])
    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    assert course.ranked_by_laps is True
    assert stats_service.course_summary(db_session, course.id)["histogram"] is None
    ligne = participation_repository.list_for_course(db_session, course.id)[0]
    assert participation_stats_service.build(db_session, ligne) is None


def test_a_passive_source_leaves_the_lap_count_mark_alone(db_session, patch_scraper):
    """Only the active source says how the course is ranked."""
    other_url = "https://autre.test/epreuve"
    patch_scraper([_result("1", "UN", total_time="02:00:20", ranked_by_laps=True)])
    import_service.import_event(db_session, URL, _settings())
    course = course_repository.get_latest_by_source_url(db_session, URL)

    patch_scraper([_result("1", "UN", total_time="02:00:20", source_url=other_url)])
    import_service.import_event(db_session, other_url, _settings())
    db_session.refresh(course)
    assert [source.url for source in course.sources if not source.is_active] == [other_url]
    assert course.ranked_by_laps is True

    patch_scraper([_result("1", "UN", total_time="02:00:20")])
    import_service.import_event(db_session, URL, _settings(), force=True)
    db_session.refresh(course)
    assert course.ranked_by_laps is False


@pytest.mark.parametrize(("ranked_by_laps", "issues"), [(False, {"ranks_against_times": 1}), (True, {})])
def test_import_compares_ranks_with_times_unless_laps_make_the_rank(db_session, patch_scraper, ranked_by_laps, issues):
    """#2163: the second is an hour faster than the first."""
    patch_scraper([
        _result("1", "UN", rank_overall=1, total_time="03:00:00", ranked_by_laps=ranked_by_laps),
        _result("2", "DEUX", rank_overall=2, total_time="02:00:00", ranked_by_laps=ranked_by_laps),
    ])
    import_service.import_event(db_session, URL, _settings())
    assert course_repository.get_latest_by_source_url(db_session, URL).quality_issues == issues


def test_import_calcule_l_indice_de_fiabilite(db_session, patch_scraper):
    patch_scraper([_result("1", "DUPONT", rank_overall=1), _result("2", "MARTIN", rank_overall=2)])
    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    assert course.is_reliable is True
    assert course.quality_issues == {}


def test_import_denormalise_les_compteurs_de_participants(db_session, patch_scraper):
    """#623 — `_Persister.finalize` écrit `participation_count`/`tcn_count`,
    même patron que l'indice de fiabilité juste au-dessus : c'est ce qui
    permet à `GET /courses/events` de les lire sans plus jamais joindre
    `participations`."""
    patch_scraper([
        _result("1", "DUPONT", rank_overall=1, club="Triathlon Club Nantais"),
        _result("2", "MARTIN", rank_overall=2, club="ASPTT"),
    ])
    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    assert course.participation_count == 2
    assert course.tcn_count == 1


def test_import_denormalise_exclut_une_participation_en_attente_preexistante(
    db_session, patch_scraper
):
    """Une saisie manuelle en attente (#270) sur la même épreuve, préexistante
    à l'import, n'entre dans aucun des deux compteurs — sa seule sortie est
    `admin_actions.validate_participation`, jamais un import."""
    course = course_repository.get_or_create(
        db_session, name="Triathlon de Nantes", event_date=date(2026, 5, 16),
        event_type="triathlon-m", source_url=URL, provider="klikego",
    )
    athlete = athlete_repository.get_or_create(
        db_session, nom="ATTENTE", prenom="Léa", club="Triathlon Club Nantais"
    )
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number="99",
        club="Triathlon Club Nantais", is_pending_validation=True,
    )
    db_session.flush()
    patch_scraper([_result("1", "DUPONT", rank_overall=1, club="ASPTT")])

    # `force=True` : `get_or_create` ci-dessus vient de poser `scraped_at` à
    # maintenant (défaut du modèle), donc la course est déjà « fraîche » —
    # sans lui, `cached_result` court-circuiterait le scrape entièrement.
    import_service.import_event(db_session, URL, _settings(), force=True)

    db_session.refresh(course)
    assert course.participation_count == 1
    assert course.tcn_count == 0


def test_import_signale_une_course_suspecte(db_session, patch_scraper):
    # Dossard 1 en double dans la source → la 2e ligne est jetée, jamais persistée.
    # « DQ » est hors de la nomenclature finisher/DNF/DNS/DSQ.
    patch_scraper(
        [
            _result("1", "DUPONT", rank_overall=1),
            _result("1", "MARTIN"),
            _result("3", "DURAND", status="DQ", total_time=""),
        ]
    )
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 2, "updated": 0, "skipped": 1, "reconciled": 0}

    course = course_repository.get_latest_by_source_url(db_session, URL)
    assert course.is_reliable is False
    assert course.quality_issues == {
        quality.ANOMALY_DUPLICATE_BIB: 1,
        quality.ANOMALY_UNKNOWN_STATUS: 1,
    }


def test_reimport_apres_cache_ne_compte_pas_les_dossards_deja_en_base(
    db_session, patch_scraper
):
    """Un dossard déjà persisté est un skip bénin (dédoublonné par dossard), pas
    un doublon de la source."""
    patch_scraper([_result("1", "DUPONT", rank_overall=1)])
    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    course.scraped_at = utcnow() - timedelta(days=40)  # force l'expiration du cache
    db_session.commit()  # expiration visible sous le verrou d'URL (#1024)

    patch_scraper([_result("1", "DUPONT", rank_overall=1), _result("2", "MARTIN", rank_overall=2)])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 1, "updated": 0, "skipped": 1, "reconciled": 0}

    db_session.refresh(course)
    assert course.is_reliable is True
    assert course.quality_issues == {}


def _expire_cache(db_session, url=URL):
    """Vieillit la course pour forcer un vrai re-scraping au prochain import."""
    from datetime import timedelta

    from app.core.time import utcnow
    from app.repositories import course_repository

    course = course_repository.get_latest_by_source_url(db_session, url)
    course.scraped_at = utcnow() - timedelta(days=40)
    db_session.commit()  # expiration visible sous le verrou d'URL (#1024)


# ── Participations sans dossard — le dédoublonnage ne peut pas s'appuyer sur le bib
#
# Certains chronométreurs n'attribuent pas de dossard (Sportinnovation : 5 599
# participations sans bib, dont des finishers). Le repli se fait sur l'athlète,
# en multiset : la même personne peut légitimement figurer plusieurs fois dans
# la source (257 cas réels), et ces occurrences doivent survivre au réimport.

def test_import_sans_dossard_cree_les_participations_et_le_reimport_est_idempotent(
    db_session, patch_scraper
):
    """Le bug : sans dossard, chaque réimport recréait les participations."""
    patch_scraper([_result("", "CASROUGE", "Patrice"), _result("", "HOCHET", "Joséphine")])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 2, "updated": 0, "skipped": 0, "reconciled": 0}
    _expire_cache(db_session)

    patch_scraper([_result("", "CASROUGE", "Patrice"), _result("", "HOCHET", "Joséphine")])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 0, "updated": 0, "skipped": 2, "reconciled": 0}
    assert len(participation_repository.list_participations(db_session, page_size=100)) == 2


@pytest.mark.parametrize(
    ("occurrences", "imported", "total"),
    [
        pytest.param(2, 0, 2, id="meme-nombre-d-homonymes"),
        pytest.param(3, 1, 3, id="une-occurrence-supplementaire"),
    ],
)
def test_import_sans_dossard_conserve_les_homonymes_au_reimport(
    db_session, patch_scraper, occurrences, imported, total
):
    """Deux lignes pour le même athlète sans dossard → deux participations.

    Au réimport, ni doublon ni perte : les 2 homonymes restent 2, et une 3e
    ligne gagnée par la source donne une seule création."""
    patch_scraper([_result("", "LACOTTE", "Anais"), _result("", "LACOTTE", "Anais")])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 2, "updated": 0, "skipped": 0, "reconciled": 0}
    _expire_cache(db_session)

    patch_scraper([_result("", "LACOTTE", "Anais") for _ in range(occurrences)])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": imported, "updated": 0, "skipped": 2, "reconciled": 0}
    assert len(participation_repository.list_participations(db_session, page_size=100)) == total


def test_reimport_melange_avec_et_sans_dossard(db_session, patch_scraper):
    """Les deux clés cohabitent sur une même course sans interférer."""
    patch_scraper([_result("1", "DUPONT"), _result("", "CASROUGE", "Patrice")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([
        _result("1", "DUPONT"),                  # skip par dossard
        _result("", "CASROUGE", "Patrice"),      # skip par athlète
        _result("2", "MARTIN"),                  # nouveau, avec dossard
        _result("", "HOCHET", "Joséphine"),      # nouveau, sans dossard
    ])
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out) == {"imported": 2, "updated": 0, "skipped": 2, "reconciled": 0}
    assert len(participation_repository.list_participations(db_session, page_size=100)) == 4


def test_reimport_sans_dossard_unique_met_a_jour(db_session, patch_scraper):
    """Un athlète sans dossard en un seul exemplaire est mis à jour."""
    patch_scraper([_result("", "CASROUGE", "Patrice", total_time="01:10:00")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("", "CASROUGE", "Patrice", total_time="01:09:30")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 0, "updated": 1, "skipped": 0, "reconciled": 0}

    parts = participation_repository.list_participations(db_session, page_size=100)
    assert len(parts) == 1
    assert parts[0].total_time == "01:09:30"


def test_reimport_sans_dossard_ambigu_ne_met_pas_a_jour(db_session, patch_scraper):
    """Deux exemplaires du même athlète sans dossard : appariement impossible → skip,
    aucune valeur réécrite (comportement multiset conservé)."""
    patch_scraper([
        _result("", "LACOTTE", "Anais", total_time="01:20:00"),
        _result("", "LACOTTE", "Anais", total_time="01:20:00"),
    ])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([
        _result("", "LACOTTE", "Anais", total_time="01:19:00"),
        _result("", "LACOTTE", "Anais", total_time="01:18:00"),
    ])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 0, "updated": 0, "skipped": 2, "reconciled": 0}

    times = sorted(
        p.total_time for p in participation_repository.list_participations(db_session, page_size=100)
    )
    assert times == ["01:20:00", "01:20:00"]  # inchangés : on ne devine pas l'appariement


def test_scraper_value_error_raises_a_domain_error(db_session, monkeypatch):
    def _raise(url, **kwargs):
        raise MissingResultsError("Course introuvable.")

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _raise)
    with pytest.raises(ResultsUnavailableError):
        import_service.import_event(db_session, URL, _settings())


@pytest.mark.parametrize("streaming", [False, True])
def test_a_dispatcher_returning_the_old_list_shape_is_not_reported_as_unsupported(
    db_session, monkeypatch, streaming
):
    """#1016 : le couple `(results, trace)` se déballe hors du `except ValueError`.
    Sans quoi un appelant resté sur l'ancienne forme passait pour un fournisseur
    non supporté, le seul diagnostic qu'il ne fallait pas donner."""
    from app.scrapers import registry

    monkeypatch.setattr(
        import_dispatch, "registry_scrape_event_all",
        lambda url, **kwargs: [_result("1", "A"), _result("2", "B"), _result("3", "C")],
    )
    if streaming:
        provider = registry.KlikegoProvider()
        monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)

    with pytest.raises(ValueError) as raised:
        if streaming:
            list(import_dispatch.scrape_all_streaming(URL, db_session, _settings(), use_cache_probe=False))
        else:
            import_dispatch.scrape_all(URL, db_session, _settings(), use_cache_probe=False)

    assert not isinstance(raised.value, ProviderNotSupportedError)


# --- Chemins d'échec non couverts jusqu'ici (#1068) ------------------------

T2AREA_URL = "https://fftri.t2area.com/resultats/1"


def _lever(exc):
    def _scrape(url, **kwargs):
        raise exc
    return _scrape


@pytest.mark.parametrize(
    ("exc", "message", "error_kind"),
    [
        pytest.param(RuntimeError("boom"), "Erreur lors de l'import : boom", "scraper", id="scrape-failure"),
        pytest.param(
            MissingResultsError("Course introuvable."), "Course introuvable.", "results_unavailable",
            id="value-error-is-results-unavailable",
        ),
    ],
)
def test_streaming_fanout_failure_ends_on_an_error_frame(
    db_session, monkeypatch, exc, message, error_kind
):
    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _lever(exc))

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1] == {"phase": "error", "message": message, "error_kind": error_kind}
    assert db_session.query(Course).count() == 0
    assert db_session.query(Participation).count() == 0


def test_streaming_invalid_url_is_tagged_invalid_url(db_session):
    phases = list(import_service.iter_import_event(db_session, "ftp://example.org/x", _settings()))

    assert phases[-1]["error_kind"] == "invalid_url"


def test_streaming_persistence_failure_is_tagged_persistence(db_session, patch_scraper, monkeypatch):
    patch_scraper([_result("1", "DUPONT")])

    def _lever_a_l_enregistrement(db, url, results):
        raise RuntimeError("disque plein")
        yield

    monkeypatch.setattr(import_persistence, "persist_steps", _lever_a_l_enregistrement)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["error_kind"] == "persistence"


def test_non_fanout_scraper_failure_is_wrapped_in_scraper_error(db_session, monkeypatch):
    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _lever(RuntimeError("boom")))

    with pytest.raises(ScraperError, match="Erreur lors de l'import : boom"):
        import_service.import_event(db_session, T2AREA_URL, _settings())


def test_import_event_rolls_back_when_persistence_fails(db_session, patch_scraper, monkeypatch):
    patch_scraper([_result("1", "DUPONT")])

    def _persister_puis_lever(db, url, results):
        vrai_persist(db, url, results)
        raise RuntimeError("disque plein")

    vrai_persist = import_persistence.persist_results
    monkeypatch.setattr(import_persistence, "persist_results", _persister_puis_lever)

    with pytest.raises(ScraperError, match="Erreur lors de l'enregistrement des résultats."):
        import_service.import_event(db_session, URL, _settings())

    assert db_session.query(Course).count() == 0
    assert db_session.query(Participation).count() == 0
    # La Session reste utilisable après le rollback.
    monkeypatch.setattr(import_persistence, "persist_results", vrai_persist)
    out = import_service.import_event(db_session, URL, _settings())
    assert _counters(out)["imported"] == 1


def test_force_bypasse_le_cache_ttl(db_session, patch_scraper):
    """Avec force=True, on re-scrape même si la course est fraîche (cache non expiré)."""
    patch_scraper([_result("1", "DUPONT")])
    import_service.import_event(db_session, URL, _settings())

    # Course fraîche → sans force, le cache court-circuite le re-scraping.
    out = import_service.import_event(db_session, URL, _settings())
    assert out.get("cached") is True

    # Avec force=True → re-scrape malgré la fraîcheur ; le dossard 2 est nouveau.
    patch_scraper([_result("1", "DUPONT"), _result("2", "MARTIN")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 1, "updated": 0, "skipped": 1, "reconciled": 0}


def test_iter_import_event_force_bypasse_le_cache_ttl(db_session, patch_scraper):
    """Même garde que ci-dessus, mais sur le **générateur** — le chemin de prod.

    `rescrape-db` ne passe pas par `import_event` : `batch.run_batch` consomme
    `iter_import_event(force=True)`. C'est donc ici que se joue le bypass du
    cache TTL. Sans ce test, inverser la garde (`if not force:` → `if force:`)
    transformerait le rescrape en no-op silencieux sur toute course fraîche
    (bilan « Importées : 0 », indiscernable d'un rescrape sans nouveauté).
    """
    patch_scraper([_result("1", "DUPONT")])
    import_service.import_event(db_session, URL, _settings())

    # Course fraîche, sans force → le générateur court-circuite le scraping.
    phases = list(import_service.iter_import_event(db_session, URL, _settings()))
    assert [p["phase"] for p in phases] == ["done"]
    assert phases[-1]["cached"] is True

    # force=True → la phase `scraping` a bien lieu malgré la fraîcheur, et le
    # dossard 2 (nouveau) est importé : le cache n'a pas été consulté.
    patch_scraper([_result("1", "DUPONT"), _result("2", "MARTIN")])
    phases = list(
        import_service.iter_import_event(db_session, URL, _settings(), force=True)
    )
    assert "scraping" in [p["phase"] for p in phases]
    final = phases[-1]
    assert final["phase"] == "done"
    assert (final["imported"], final["skipped"]) == (1, 1)
    assert "cached" not in final
    assert len(participation_repository.list_participations(db_session, page_size=100)) == 2


def _patch_fanout_cache_probe_capture(monkeypatch):
    """Route un provider fan-out vers `registry_scrape_event_all` et capture le
    `cache_probe` qui lui est effectivement passé."""
    from app.scrapers import registry

    provider = registry.KlikegoProvider()
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)

    captured = {}

    def fake_scrape(url, *, cache_probe=None, on_heat_start=None, **kwargs):
        captured["cache_probe"] = cache_probe
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    return captured


@pytest.mark.parametrize("streaming", [False, True], ids=["import_event", "iter_import_event"])
@pytest.mark.parametrize("force", [True, False], ids=["force", "sans-force"])
def test_le_cache_probe_fan_out_n_est_desarme_que_par_force(db_session, monkeypatch, streaming, force):
    """#810 — `force=True` doit aussi désarmer `cache_probe` (cache **par heat**),
    pas seulement le cache TTL global (`cached_result`) ; sans `force`, il reste
    actif (contrôle négatif).

    Sans ça, `rescrape-db --url` sur une épreuve fan-out (Klikego, Wiclax,
    RaceResult…) scrapée il y a moins de 30 j saute silencieusement tous ses
    heats jugés frais : `updated: 0` alors qu'un rescrape a été explicitement
    demandé. Le générateur est le chemin réellement consommé par `rescrape-db`
    (`batch.run_batch` → `iter_import_event`) ; il passe par
    `import_dispatch.scrape_all_streaming(use_cache_probe=False)` (#118, R2).
    """
    captured = _patch_fanout_cache_probe_capture(monkeypatch)

    if streaming:
        list(import_service.iter_import_event(db_session, URL, _settings(), force=force))
    else:
        import_service.import_event(db_session, URL, _settings(), force=force)

    assert "cache_probe" in captured, "le dispatcher fan-out doit être invoqué"
    if force:
        assert captured["cache_probe"] is None
    else:
        assert captured["cache_probe"] is not None


# ── Garde-fou : une épreuve sans nom n'est jamais persistée ──────────────────


def test_import_refuses_event_without_name(db_session, patch_scraper):
    """Un scrape qui ne trouve pas le nom de l'épreuve échoue, sans rien écrire.

    Sans ce garde-fou, une course sans nom se retrouve en base (cas réel de la
    course 103, importée depuis une URL `coureur.jsp` sans slug) : illisible
    dans l'UI, et invisible à la recherche.
    """
    from app.core.exceptions import ScraperError

    patch_scraper([_result("1", "DUPONT", event_name=""), _result("2", "MARTIN", event_name="")])

    with pytest.raises(ScraperError):
        import_service.import_event(db_session, URL, _settings())

    assert course_repository.list_all(db_session, hide_pending_only=False) == []
    assert participation_repository.list_participations(db_session, page_size=100) == []


def test_iter_import_refuses_event_without_name(db_session, patch_scraper):
    """Même refus côté SSE : une phase `error` explicite, aucune course créée."""
    patch_scraper([_result("1", "DUPONT", event_name="")])

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["phase"] == "error"
    assert "nom" in phases[-1]["message"].lower()
    assert course_repository.list_all(db_session, hide_pending_only=False) == []


# ── Réconciliation d'identité au re-scrape (issue #66) ───────────────────────

def test_dossard_connu_athlete_divergent_est_reconcilie(db_session, patch_scraper):
    """La graphie fautive stockée est réassignée vers la graphie corrigée."""
    patch_scraper([_result("1", "BERRE", "Audrey LE")])
    import_service.import_event(db_session, URL, _settings())

    # Même dossard, identité corrigée. force=True : re-scrape malgré le cache frais.
    patch_scraper([_result("1", "LE BERRE", "Audrey")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)

    assert out["reconciled"] == 1
    assert out["imported"] == 0
    parts = participation_repository.list_participations(db_session, page_size=100)
    assert len(parts) == 1
    assert (parts[0].athlete.nom, parts[0].athlete.prenom) == ("LE BERRE", "Audrey")


def test_dossard_connu_meme_athlete_reste_un_skip(db_session, patch_scraper):
    """Identité inchangée : aucune réassignation, `skipped` comme aujourd'hui."""
    patch_scraper([_result("1", "LE BERRE", "Audrey")])
    import_service.import_event(db_session, URL, _settings())

    patch_scraper([_result("1", "LE BERRE", "Audrey")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)

    assert out["reconciled"] == 0
    assert out["skipped"] == 1


def test_reconciliation_fusionne_vers_un_athlete_existant(db_session, patch_scraper):
    """La cible corrigée existe déjà (autre course) → fusion, pas de création."""
    from app.repositories import athlete_repository

    # La graphie fautive, sur l'épreuve à re-scraper.
    patch_scraper([_result("1", "BERRE", "Audrey LE")])
    import_service.import_event(db_session, URL, _settings())
    # La graphie correcte existe déjà, portée par une autre épreuve.
    url2 = "https://www.klikego.com/resultats/event/999"
    patch_scraper([_result("7", "LE BERRE", "Audrey", event_name="Autre Tri")])
    import_service.import_event(db_session, url2, _settings())

    nb_athletes = len(athlete_repository.search(db_session, page_size=500, hide_pending_only=False))

    # Re-scrape de la 1re épreuve : la graphie fautive fusionne vers l'existante.
    patch_scraper([_result("1", "LE BERRE", "Audrey")])
    phases = list(import_service.iter_import_event(db_session, URL, _settings(), force=True))
    done = phases[-1]

    assert done["reconciled"] == 1
    assert done["reassignments"][0].fusion is True
    assert done["reassignments"][0].ancien == "BERRE | Audrey LE"
    assert done["reassignments"][0].nouveau == "LE BERRE | Audrey"
    # Aucun athlète créé : fusion, pas renommage.
    assert len(athlete_repository.search(db_session, page_size=500, hide_pending_only=False)) == nb_athletes


def test_reconciliation_ne_vide_jamais_le_prenom_ni_ne_cree_d_orphelin(db_session, patch_scraper):
    """Garde des ambigus : une correction qui viderait le prénom est refusée, et
    cette réconciliation refusée ne crée aucune fiche d'athlète orpheline.

    Sur le chemin web/SSE (`persist=True`), rien ne balaie les orphelins avant
    le prochain `rescrape-db` : résoudre l'athlète corrigé *avant* la garde
    laissait donc une fiche « LOLA BERGE |  » commitée et vide en base.
    """
    from app.repositories import athlete_repository

    # Prénom stocké en majuscules par un fournisseur à champs séparés.
    patch_scraper([_result("1", "BERGE", "LOLA")])
    import_service.import_event(db_session, URL, _settings())
    nb_athletes = len(athlete_repository.search(db_session, page_size=500, hide_pending_only=False))

    # Le re-scrape produirait ("LOLA BERGE", "") — destruction du prénom.
    patch_scraper([_result("1", "LOLA BERGE", "")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)

    assert out["reconciled"] == 0
    assert out["skipped"] == 1
    parts = participation_repository.list_participations(db_session, page_size=100)
    assert (parts[0].athlete.nom, parts[0].athlete.prenom) == ("BERGE", "LOLA")
    assert len(athlete_repository.search(db_session, page_size=500, hide_pending_only=False)) == nb_athletes
    assert athlete_repository.get_by_identity_keys(db_session, "LOLA BERGE", "") is None


def test_reconciliation_dossard_en_double_ne_compte_qu_une_fois(db_session, patch_scraper):
    """Anti double-comptage : 2 lignes source pour un dossard préexistant réconcilié
    → 1 seule réconciliation, quoi qu'il arrive aux valeurs.

    Les deux `skipped` sont sur l'autre axe (valeurs) : la 1re ligne n'a rien à
    corriger, la 2e est une contradiction de la source — même dossard, deux
    lignes dans un même scrape — donc perdue et comptée en anomalie de fiabilité.
    """
    patch_scraper([_result("1", "BERRE", "Audrey LE")])
    import_service.import_event(db_session, URL, _settings())

    # Re-scrape : la graphie corrigée apparaît deux fois pour le même dossard.
    patch_scraper([_result("1", "LE BERRE", "Audrey"), _result("1", "LE BERRE", "Audrey")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)

    assert out["reconciled"] == 1
    assert out["skipped"] == 2
    parts = participation_repository.list_participations(db_session, page_size=100)
    assert len(parts) == 1
    assert (parts[0].athlete.nom, parts[0].athlete.prenom) == ("LE BERRE", "Audrey")
    course = course_repository.get_latest_by_source_url(db_session, URL)
    assert course.quality_issues == {quality.ANOMALY_DUPLICATE_BIB: 1}


def test_reconciliation_renommage_a_le_flag_fusion_false(db_session, patch_scraper):
    """Renommage (cible corrigée créée, pas préexistante) → fusion is False."""
    patch_scraper([_result("1", "BERRE", "Audrey LE")])
    import_service.import_event(db_session, URL, _settings())

    patch_scraper([_result("1", "LE BERRE", "Audrey")])
    phases = list(import_service.iter_import_event(db_session, URL, _settings(), force=True))
    done = phases[-1]

    assert done["reconciled"] == 1
    assert done["reassignments"][0].fusion is False
    assert done["reassignments"][0].ancien == "BERRE | Audrey LE"
    assert done["reassignments"][0].nouveau == "LE BERRE | Audrey"


@pytest.mark.parametrize("streaming", [False, True], ids=["import_event", "iter_import_event"])
def test_persist_false_scrape_mais_n_ecrit_rien(db_session, patch_scraper, streaming):
    """Dry-run : le scrape a lieu, les compteurs sont calculés, la transaction est
    annulée et rien n'est persisté."""
    patch_scraper([_result("1", "DUPONT"), _result("2", "MARTIN")])

    if streaming:
        out = list(import_service.iter_import_event(db_session, URL, _settings(), persist=False))[-1]
        assert out["phase"] == "done"
    else:
        out = import_service.import_event(db_session, URL, _settings(), persist=False)

    assert out["imported"] == 2  # calculé
    db_session.expire_all()
    assert participation_repository.list_participations(db_session, page_size=100) == []
    assert course_repository.list_all(db_session, hide_pending_only=False) == []


# ── Upsert prudent par dossard — un réimport corrige les lignes existantes au
# lieu de les ignorer (fusion prudente : la source n'écrase que ses valeurs
# non vides).


def test_reimport_rafraichit_un_temps_corrige(db_session, patch_scraper):
    """Un temps corrigé à la source met à jour la participation existante."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00", rank_overall=5)])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="01:58:30", rank_overall=3)])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 0, "updated": 1, "skipped": 0, "reconciled": 0}

    parts = participation_repository.list_participations(db_session, page_size=100)
    assert len(parts) == 1
    assert parts[0].total_time == "01:58:30"
    assert parts[0].rank_overall == 3


def test_reimport_valeur_vide_n_ecrase_pas(db_session, patch_scraper):
    """Une valeur vide venue de la source ne remplace jamais une valeur en base."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    # Source temporairement amputée du temps total.
    patch_scraper([_result("1", "DUPONT", total_time="")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 0, "updated": 0, "skipped": 1, "reconciled": 0}

    parts = participation_repository.list_participations(db_session, page_size=100)
    assert parts[0].total_time == "01:59:00"  # survit
    assert parts[0].status == "finisher"       # re-dérivé du temps FUSIONNÉ


def test_reimport_ligne_identique_compte_en_skipped(db_session, patch_scraper):
    """Une ligne inchangée ne déclenche aucun UPDATE : elle compte en skipped."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00", rank_overall=2)])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="01:59:00", rank_overall=2)])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 0, "updated": 0, "skipped": 1, "reconciled": 0}


def test_is_empty_distingue_false_et_zero_des_valeurs_vides():
    """`False` et `0` ne sont pas « vides » : ils peuvent corriger une valeur en base."""
    assert import_fields._is_empty(None) is True
    assert import_fields._is_empty("") is True
    assert import_fields._is_empty({}) is True
    assert import_fields._is_empty(False) is False
    assert import_fields._is_empty(0) is False


def test_merge_fields_ecrit_false_sur_true_et_ignore_vide_et_cles():
    """Champ non vide et différent → retenu ; `is_relay=False` corrige un `True` ;
    valeur vide ignorée ; clé d'appariement jamais réécrite."""
    existing = SimpleNamespace(is_relay=True, total_time="01:00:00", bib_number="1")
    changes = import_fields.merge_fields(
        existing, {"is_relay": False, "total_time": "", "bib_number": "9"}
    )
    assert changes == {"is_relay": False}


def test_rescrape_replaces_raw_data_even_when_the_source_line_has_none(db_session, patch_scraper):
    """#1200 : la clé de formule `choose([STATUS]+1;[RANK…` survivait au rescrape.
    Lue comme rang depuis #968, elle ne sort plus en extra : `raw_data` scrapé vaut
    `{}`, et « vide n'écrase pas » gardait la ligne brute d'avant."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00", raw_data={"choose([STATUS]+1;[RANK1p])": "3"})])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="01:59:00", raw_data={})])
    import_service.import_event(db_session, URL, _settings(), force=True)

    (ligne,) = participation_repository.list_participations(db_session, page_size=100)
    assert not ligne.raw_data


def test_reimport_statut_explicite_ecrase(db_session, patch_scraper):
    """Un statut affirmé par le scraper écrase celui en base."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="01:59:00", status="DSQ")])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 0, "updated": 1, "skipped": 0, "reconciled": 0}
    assert participation_repository.list_participations(db_session, page_size=100)[0].status == "DSQ"


@pytest.mark.parametrize("status", ["DNS", "DNF", "DSQ"])
def test_reimport_explicit_non_finisher_clears_rank_and_time(db_session, patch_scraper, status):
    """#962: scrapers empty rank and time on an explicit non-finisher; a rescrape
    must carry that over instead of keeping the previous import's values."""
    patch_scraper([_result(
        "1", "DUPONT", total_time="01:59:00", rank_overall=5, rank_category=2,
        rank_gender=4, swim_time="00:30:00",
    )])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="", status=status)])
    import_service.import_event(db_session, URL, _settings(), force=True)

    part = participation_repository.list_participations(db_session, page_size=100)[0]
    assert part.status == status
    assert (part.rank_overall, part.rank_category, part.rank_gender) == (None, None, None)
    assert part.total_time is None
    if status == "DNS":
        assert not part.splits
    else:
        assert part.splits


def test_rescrape_clears_an_unreadable_total_stored_by_an_older_import(db_session, patch_scraper):
    """#969: a label stored as a finisher's total (`Abandon`) is not a value that
    "empty does not overwrite" should protect."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00")])
    import_service.import_event(db_session, URL, _settings())
    part = participation_repository.list_participations(db_session, page_size=100)[0]
    part.total_time = "Abandon"
    db_session.commit()
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="")])
    import_service.import_event(db_session, URL, _settings(), force=True)

    part = participation_repository.list_participations(db_session, page_size=100)[0]
    assert part.total_time is None
    assert part.status == "DNF"


def test_reimport_ajoute_un_nouveau_dossard_et_met_a_jour_l_ancien(db_session, patch_scraper):
    """Mélange : dossard connu corrigé (updated) + dossard neuf (imported)."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([
        _result("1", "DUPONT", total_time="01:58:00"),  # updated
        _result("2", "MARTIN", total_time="02:05:00"),  # imported
    ])
    out = import_service.import_event(db_session, URL, _settings(), force=True)
    assert _counters(out) == {"imported": 1, "updated": 1, "skipped": 0, "reconciled": 0}


def test_iter_import_event_expose_updated(db_session, patch_scraper):
    """Les phases `saving` et `done` du générateur SSE portent `updated`."""
    patch_scraper([_result("1", "DUPONT", total_time="01:59:00")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_result("1", "DUPONT", total_time="01:58:00")])
    phases = list(import_service.iter_import_event(db_session, URL, _settings(), force=True))

    saving = [p for p in phases if p["phase"] == "saving"]
    assert saving and all("updated" in p for p in saving)
    done = phases[-1]
    assert done["phase"] == "done"
    assert (done["imported"], done["updated"], done["skipped"]) == (0, 1, 0)


def test_iter_import_event_accuse_de_commit_perdu_confirme_en_base(db_session, patch_scraper, monkeypatch):
    """#704 : un `commit()` qui aboutit côté serveur mais dont l'accusé de
    réception se perd (connexion recyclée en prod) ne doit pas annoncer
    `error` — les données sont bel et bien écrites, une phase `done` fidèle
    doit sortir plutôt qu'un faux échec qui pousse à ré-importer."""
    patch_scraper([_result("1", "DUPONT")])
    original_commit = db_session.commit

    def _commit_puis_accuse_perdu():
        original_commit()
        raise RuntimeError("connexion recyclée après commit abouti")

    monkeypatch.setattr(db_session, "commit", _commit_puis_accuse_perdu)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    done = phases[-1]
    assert done["phase"] == "done"
    assert done["imported"] == 1
    assert course_repository.get_latest_by_source_url(db_session, URL) is not None


@pytest.mark.parametrize("streaming", [True, False], ids=["iter_import_event", "import_event"])
def test_deadlock_est_rejoue(db_session, patch_scraper, monkeypatch, streaming):
    """#771 : un deadlock Postgres (concurrence `rescrape-db` entre chronométreurs,
    #690) ne doit pas perdre l'épreuve entière — rien n'a été commité, un
    nouvel essai suffit. #980 : le chemin bloquant (`import_event`, CLI et
    fallback) partage le rejeu du flux SSE au lieu d'échouer au premier deadlock."""
    monkeypatch.setattr(deadlock.time, "sleep", lambda *_: None)
    patch_scraper([_result("1", "DUPONT")])
    original_commit = db_session.commit
    appels: list[int] = []

    def _commit_deadlock_puis_ok():
        appels.append(1)
        if len(appels) == 1:
            raise OperationalError(
                "UPDATE athletes ...", {}, psycopg.errors.DeadlockDetected("deadlock detected")
            )
        original_commit()

    monkeypatch.setattr(db_session, "commit", _commit_deadlock_puis_ok)

    if streaming:
        out = list(import_service.iter_import_event(db_session, URL, _settings()))[-1]
        assert out["phase"] == "done"
    else:
        out = import_service.import_event(db_session, URL, _settings())

    assert out["imported"] == 1
    assert len(appels) == 2
    assert course_repository.get_latest_by_source_url(db_session, URL) is not None


def test_athlete_club_and_gender_updates_are_applied_once_in_id_order(
    db_session, patch_scraper, monkeypatch
):
    """#980 : les UPDATE `athletes` partaient au fil des tranches, dans l'ordre
    du chronométreur, et deux imports concurrents se croisaient en deadlock.
    Ils sont accumulés, puis appliqués une seule fois, triés par id."""
    patch_scraper([
        _result("1", "ZED", prenom="Zoe", club="ASPTT NANTES"),
        _result("2", "ALPHA", prenom="Al", club="ASPTT NANTES"),
    ])
    import_service.import_event(db_session, URL, _settings())
    zed = athlete_repository.get_by_identity_keys(db_session, "ZED", "Zoe")
    alpha = athlete_repository.get_by_identity_keys(db_session, "ALPHA", "Al")
    course = course_repository.get_latest_by_source_url(db_session, URL)
    course.scraped_at = utcnow() - timedelta(days=40)
    db_session.commit()

    appliques = []
    original = athlete_repository.apply_updates

    def _espion(db, updates):
        appliques.append([athlete.id for athlete, _ in updates])
        original(db, updates)

    monkeypatch.setattr(athlete_repository, "apply_updates", _espion)
    patch_scraper([
        _result("1", "ZED", prenom="Zoe", club="TRI CLUB REZE", gender="F"),
        _result("2", "ALPHA", prenom="Al", club="TRI CLUB REZE", gender="M"),
    ])
    import_service.import_event(db_session, URL, _settings())

    assert appliques == [sorted([zed.id, alpha.id])]
    db_session.expire_all()
    assert (zed.club, zed.gender) == ("TRI CLUB REZE", "F")
    assert (alpha.club, alpha.gender) == ("TRI CLUB REZE", "M")


def test_iter_import_event_deadlock_persistant_reste_une_erreur(
    db_session, patch_scraper, monkeypatch,
):
    """#771 : au-delà de `_DEADLOCK_MAX_ATTEMPTS`, un deadlock qui persiste
    reste une erreur — pas de ré-essai infini, l'épreuve échoue proprement."""
    monkeypatch.setattr(deadlock.time, "sleep", lambda *_: None)
    patch_scraper([_result("1", "DUPONT")])
    appels: list[int] = []

    def _commit_deadlock_toujours():
        appels.append(1)
        raise OperationalError("UPDATE athletes ...", {}, psycopg.errors.DeadlockDetected("deadlock detected"))

    monkeypatch.setattr(db_session, "commit", _commit_deadlock_toujours)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["phase"] == "error"
    assert len(appels) == deadlock.MAX_ATTEMPTS
    assert course_repository.get_latest_by_source_url(db_session, URL) is None


def test_iter_import_event_erreur_non_deadlock_n_est_pas_rejouee(
    db_session, patch_scraper, monkeypatch,
):
    """#771 : seul un deadlock Postgres (`40P01`) déclenche un ré-essai — toute
    autre erreur reste traitée en un seul essai, comme avant #771."""
    patch_scraper([_result("1", "DUPONT")])
    appels: list[int] = []

    def _commit_erreur_non_deadlock():
        appels.append(1)
        raise OperationalError(
            "UPDATE athletes ...", {}, psycopg.errors.UniqueViolation("duplicate key")
        )

    monkeypatch.setattr(db_session, "commit", _commit_erreur_non_deadlock)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["phase"] == "error"
    assert len(appels) == 1


def test_iter_import_event_commit_reellement_echoue_reste_une_erreur(db_session, patch_scraper, monkeypatch):
    """Garde-fou du fix #704 : une vraie panne de commit, où rien n'atteint la
    base, doit continuer à annoncer `error` — la re-vérification ne doit pas
    transformer tout échec de commit en faux succès."""
    patch_scraper([_result("1", "DUPONT")])

    def _commit_echoue_vraiment():
        raise RuntimeError("connexion perdue avant tout commit")

    monkeypatch.setattr(db_session, "commit", _commit_echoue_vraiment)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["phase"] == "error"
    assert course_repository.get_latest_by_source_url(db_session, URL) is None


def test_iter_import_event_failure_before_commit_is_never_confirmed(
    db_session, patch_scraper, monkeypatch,
):
    """A statement cancelled before COMMIT wrote nothing: a concurrent import of
    the same course must not turn it into `done` through `_confirm_committed`."""
    patch_scraper([_result("1", "DUPONT")])
    original = import_service.import_persistence.persist_steps

    def _cancelled_after_the_writes(*args, **kwargs):
        yield from original(*args, **kwargs)
        raise RuntimeError("canceling statement due to statement timeout")

    monkeypatch.setattr(import_service.import_persistence, "persist_steps", _cancelled_after_the_writes)
    monkeypatch.setattr(import_service, "_confirm_committed", lambda *args: True)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["phase"] == "error"


def test_iter_import_event_re_verification_qui_echoue_reste_une_erreur(
    db_session, patch_scraper, monkeypatch,
):
    """Garde-fou du fix #704 : si la re-vérification post-commit échoue à son
    tour (connexion vraiment perdue, pas seulement un accusé égaré), le flux
    SSE doit quand même terminer sur une phase `error` explicite — jamais une
    exception non gérée qui laisse le front bloqué sur `saving`."""
    patch_scraper([_result("1", "DUPONT")])

    def _commit_echoue_vraiment():
        raise RuntimeError("connexion perdue avant tout commit")

    def _get_echoue(db, course_id):
        raise RuntimeError("connexion aussi perdue pour la re-vérification")

    monkeypatch.setattr(db_session, "commit", _commit_echoue_vraiment)
    monkeypatch.setattr(import_service.course_repository, "get", _get_echoue)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert phases[-1]["phase"] == "error"


def test_import_event_expose_les_courses_touchees(db_session, patch_scraper):
    """`import_event` renvoie `courses: [{id, name, event_type, is_relay}]` pour
    câbler les boutons « Voir les résultats » du front (#135), avec `is_relay`
    ajouté (#195) pour distinguer indiv et relais dans le sélecteur.

    Sur le court-circuit cache, `courses` porte la course représentative :
    le front peut proposer le même bouton même quand rien n'a été ré-importé.
    """
    patch_scraper([_result("1", "DUPONT")])
    out = import_service.import_event(db_session, URL, _settings())

    assert len(out["courses"]) == 1
    course = out["courses"][0]
    assert set(course) == {"id", "name", "event_type", "is_relay"}
    assert course["event_type"] == "triathlon-m"
    assert course["is_relay"] is False
    assert isinstance(course["id"], int) and course["id"] > 0

    out = import_service.import_event(db_session, URL, _settings())
    assert out["cached"] is True
    assert len(out["courses"]) == 1
    assert out["courses"][0]["id"] == course["id"]


def test_cached_return_porte_toutes_les_heats(db_session, patch_scraper):
    """Sur une URL multi-heats (Wiclax, Klikego…), le chemin cache doit
    remonter **toutes** les courses créées, pas la seule représentative de
    `get_latest_by_source_url` — sinon le sélecteur du front (#135)
    n'offrirait qu'un accès à une seule course, et `skipped` compterait les
    participants d'une seule heat au lieu du total (bandeau doublon
    mensonger).
    """
    patch_scraper([
        _result("1", "DUPONT", event_name="Triathlon S", event_type="triathlon-s"),
        _result("2", "MARTIN", event_name="Triathlon S", event_type="triathlon-s"),
        _result("10", "DURAND", event_name="Triathlon M", event_type="triathlon-m"),
    ])
    first = import_service.import_event(db_session, URL, _settings())
    assert len(first["courses"]) == 2  # deux heats bien créées

    out = import_service.import_event(db_session, URL, _settings())
    assert out["cached"] is True
    # Toutes les heats sont rendues au sélecteur, dans l'ordre `scraped_at desc`.
    assert {c["name"] for c in out["courses"]} == {"Triathlon S", "Triathlon M"}
    # `skipped` = somme sur toutes les heats, pas une seule.
    assert out["skipped"] == 3


def test_cached_skipped_compte_les_participations_sans_dossard(db_session, patch_scraper):
    """Le `skipped` du cache TTL compte **toutes** les participations, avec ou
    sans dossard — pas seulement celles portant un bib."""
    patch_scraper([_result("1", "DUPONT"), _result(None, "SANSBIB")])
    first = import_service.import_event(db_session, URL, _settings())
    assert first["imported"] == 2

    out = import_service.import_event(db_session, URL, _settings())
    assert out["cached"] is True
    assert out["skipped"] == 2


# ── Validation d'URL — seule garde du batch CLI, qui n'a pas de schéma Pydantic (#49)


_DOUBLY_ENCODED = "https://www.chronosmetron.wiclax-results.com/Triathlon%2520de%2520Veign%C3%A9%25202024/"
_ENCODED_ONCE = "https://www.chronosmetron.wiclax-results.com/Triathlon%20de%20Veign%C3%A9%202024/"


@pytest.mark.parametrize(("url", "expected"), [
    pytest.param("https://www.klikego.com/resultats/x/1", "https://www.klikego.com/resultats/x/1", id="https"),
    pytest.param("http://www.timepulse.fr/resultats/3090", "http://www.timepulse.fr/resultats/3090", id="http"),
    pytest.param(
        "  https://www.klikego.com/resultats/x/1  ", "https://www.klikego.com/resultats/x/1",
        id="espaces-toleres",
    ),
    # `source_url` est la clé du cache TTL : une réécriture ici la ferait dériver.
    pytest.param(
        "https://www.prolivesport.fr/index.php?chap=event&race=Triathlon%20M",
        "https://www.prolivesport.fr/index.php?chap=event&race=Triathlon%20M",
        id="ne-reecrit-pas-l-url",
    ),
    # #1225 : un copier-coller d'URL déjà encodée donne `%2520` et un 404.
    pytest.param(_DOUBLY_ENCODED, _ENCODED_ONCE, id="decode-un-chemin-doublement-encode"),
    pytest.param(_ENCODED_ONCE, _ENCODED_ONCE, id="chemin-encode-une-fois-inchange"),
])
def test_validate_url_accepte_et_rend_l_url_attendue(url, expected):
    from app.services.import_dispatch import validate_url

    assert validate_url(url) == expected


@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "gopher://169.254.169.254/",
    "ftp://interne.local/",
    "javascript:alert(1)",
    "httpfoo://exemple.fr/",   # `startswith('http')` laissait passer ceci
    "https:///resultats",      # schéma correct, host vide
    "/resultats/x/1",          # relatif : aucun host
    "pas-une-url",
    "",
    None,
    "https://[oops/x",         # host IPv6 malformé : `urlparse` lève `ValueError`
])
def test_validate_url_refuse_tout_le_reste(url):
    from app.core.exceptions import InvalidUrlError
    from app.services.import_dispatch import validate_url

    with pytest.raises(InvalidUrlError):
        validate_url(url)


# ── Fan-out counters — SSE `done` étendu (issue #156, FR-008) ────────────────


def test_scrape_all_streaming_cache_probe_utilise_une_session_dediee_au_thread(
    db_session, monkeypatch,
):
    """#566 point 1 — `cache_probe` ne doit jamais toucher la Session de l'appelant.

    Elle s'exécute sur le thread de travail, indépendant du cycle de vie de
    `db_session` (possédée par le générateur SSE, fermable par l'appelant à
    tout moment sur déconnexion). Une Session dédiée, ouverte et fermée dans
    le thread, élimine l'usage concurrent d'un objet non thread-safe.
    """
    from app.scrapers import registry

    provider = registry.KlikegoProvider()
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)

    class _FakeThreadSession:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    thread_sessions = []

    def fake_session_local():
        session = _FakeThreadSession()
        thread_sessions.append(session)
        return session

    monkeypatch.setattr(import_dispatch, "SessionLocal", fake_session_local)

    captured = {}

    def fake_scrape(url, *, cache_probe=None, on_heat_start=None, **kwargs):
        captured["cache_probe"] = cache_probe
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)

    gen = import_dispatch.scrape_all_streaming(URL, db_session, _settings())
    list(gen)  # draine les yields intermédiaires, ignore (results, trace)

    assert captured["cache_probe"] is not None
    assert len(thread_sessions) == 1, "une seule Session dédiée doit être ouverte"
    assert thread_sessions[0].closed, "la Session du thread doit être fermée à la fin du scrape"


def _fake_klikego_provider(
    monkeypatch, enumerated: int, cached: int, failures: list[dict], cached_urls=(),
):
    """Fait que `registry.get_provider(url)` rend un KlikegoProvider, et que la
    doublure de scrape **déjà posée** rende cette trace avec ses résultats."""
    from app.scrapers import registry

    provider = registry.KlikegoProvider()
    trace = FanoutTrace(
        heats_enumerated=enumerated,
        heats_cached=cached,
        failures=list(failures),
        cached_urls=list(cached_urls),
    )
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)
    scrape = import_dispatch.registry_scrape_event_all
    monkeypatch.setattr(
        import_dispatch, "registry_scrape_event_all",
        lambda url, **kwargs: (scrape(url, **kwargs)[0], trace),
    )
    return provider


def test_iter_import_event_exposes_fanout_counters(db_session, patch_scraper, monkeypatch):
    """SSE `done` porte les 5 clés FR-008 avec l'invariant enumerated = imported + cached + failed."""
    # 8 heats à la source, 2 en cache TTL, 1 en échec → 5 imported (5 ScrapedResult)
    patch_scraper([
        _result(str(i), f"NOM{i}") for i in range(1, 6)
    ])
    _fake_klikego_provider(monkeypatch, enumerated=8, cached=2, failures=[
        {"heat_slug": "triathlon-xs-relais", "reason": "boom"}
    ])

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))
    done = phases[-1]

    assert done["phase"] == "done"
    assert done["heats_enumerated"] == 8
    assert done["heats_cached"] == 2
    assert done["heats_failed"] == 1
    assert done["heats_imported"] == 5
    assert done["failures"] == [{"heat_slug": "triathlon-xs-relais", "reason": "boom"}]
    # Invariant explicite
    assert done["heats_enumerated"] == done["heats_imported"] + done["heats_cached"] + done["heats_failed"]


def test_iter_import_event_zero_results_still_carries_counters(db_session, patch_scraper, monkeypatch):
    """Un scrape qui rend 0 ScrapedResult (aucun heat OK) porte quand même les compteurs."""
    patch_scraper([])
    _fake_klikego_provider(monkeypatch, enumerated=3, cached=0, failures=[
        {"heat_slug": "a", "reason": "boom-a"},
        {"heat_slug": "b", "reason": "boom-b"},
        {"heat_slug": "c", "reason": "boom-c"},
    ])

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))
    done = phases[-1]

    assert done["phase"] == "done"
    assert done["heats_enumerated"] == 3
    assert done["heats_failed"] == 3
    assert done["heats_imported"] == 0
    assert done["heats_cached"] == 0
    assert len(done["failures"]) == 3


def test_import_event_returns_fanout_counters(db_session, patch_scraper, monkeypatch):
    """Le retour sync de `import_event()` porte les mêmes 5 clés (parité avec SSE)."""
    patch_scraper([_result("1", "DUPONT")])
    _fake_klikego_provider(monkeypatch, enumerated=1, cached=0, failures=[])

    out = import_service.import_event(db_session, URL, _settings())

    assert out["heats_enumerated"] == 1
    assert out["heats_imported"] == 1
    assert out["heats_cached"] == 0
    assert out["heats_failed"] == 0
    assert out["failures"] == []


def test_iter_import_event_done_liste_les_courses_cachees_du_fanout(
    db_session, patch_scraper, monkeypatch,
):
    """Fan-out avec heats cachés : le SSE `done` remonte les courses des heats
    re-scrapés **et** des heats sautés.

    Sans ce complément, un ré-import sur un événement partiellement caché
    ferait perdre au sélecteur de fin d'import (#135) l'accès aux heats déjà
    en base — l'opérateur y verrait « 3 courses importées » alors que
    l'événement en compte 5, et n'aurait aucun bouton vers les 2 heats cachés.
    """
    # 1er passage : 3 heats, tous scrapés → 3 courses en base.
    patch_scraper([
        _result("1", "A", event_name="Mesquer", event_type="triathlon-s",
                source_url=URL + "?heat=triathlon-s-indiv"),
        _result("2", "B", event_name="Mesquer", event_type="triathlon-xs",
                source_url=URL + "?heat=triathlon-xs-indiv"),
        _result("3", "C", event_name="Mesquer", event_type="swimrun-s",
                source_url=URL + "?heat=swim-run-s-duo"),
    ])
    _fake_klikego_provider(monkeypatch, enumerated=3, cached=0, failures=[])
    import_service.import_event(db_session, URL, _settings())

    # 2e passage : cache_probe rend 2 heats frais → 1 seul re-scrapé, mais le
    # `done` doit lister les 3 courses.
    patch_scraper([
        _result("2", "B", event_name="Mesquer", event_type="triathlon-xs",
                source_url=URL + "?heat=triathlon-xs-indiv"),
    ])
    _fake_klikego_provider(
        monkeypatch, enumerated=3, cached=2, failures=[],
        cached_urls=[URL + "?heat=triathlon-s-indiv", URL + "?heat=swim-run-s-duo"],
    )

    phases = list(import_service.iter_import_event(db_session, URL, _settings(), force=True))
    done = phases[-1]

    assert done["phase"] == "done"
    assert len(done["courses"]) == 3, (
        f"Attendu 3 courses (1 re-scrapée + 2 cachées), obtenu {done['courses']}"
    )
    event_types = {c["event_type"] for c in done["courses"]}
    assert event_types == {"triathlon-s", "triathlon-xs", "swimrun-s"}


def test_iter_import_event_streame_les_evenements_de_scraping_par_heat(
    db_session, monkeypatch,
):
    """Fan-out Klikego : le SSE émet un `scraping` par heat avec heat_index/total.

    Sans ces yields intermédiaires, la phase `scraping` reste figée 30-40 s sur
    « Récupération des participants… » — l'opérateur croit que la requête est
    bloquée. Le contrat vérifié ici : chaque heat non caché fait remonter un
    event `scraping` avec heat_index 1..N et heats_total = N, dans l'ordre.
    """
    # 3 heats à scraper. `registry_scrape_event_all` invoque `on_heat_start`
    # dans un ordre déterministe avant de retourner le résultat.
    def fake_scrape(url, *, cache_probe=None, on_heat_start=None, **kwargs):
        if on_heat_start is not None:
            on_heat_start("triathlon-s-indiv", "Triathlon S", 1, 3)
            on_heat_start("swim-run-m-duo", "SwimRun M duo", 2, 3)
            on_heat_start("triathlon-xs-indiv", "Triathlon XS", 3, 3)
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    _fake_klikego_provider(monkeypatch, enumerated=3, cached=0, failures=[])

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    scraping = [p for p in phases if p["phase"] == "scraping"]
    # 1 event d'ouverture (message initial) + 3 events par heat.
    assert len(scraping) == 4
    assert scraping[0].get("message"), "premier event = message générique"
    per_heat = scraping[1:]
    assert [p["heat_index"] for p in per_heat] == [1, 2, 3]
    assert all(p["heats_total"] == 3 for p in per_heat)
    assert [p["heat_slug"] for p in per_heat] == [
        "triathlon-s-indiv", "swim-run-m-duo", "triathlon-xs-indiv",
    ]
    assert [p["heat_label"] for p in per_heat] == [
        "Triathlon S", "SwimRun M duo", "Triathlon XS",
    ]


def test_iter_import_event_streame_la_progression_de_detail_phase_c(
    db_session, monkeypatch,
):
    """`on_detail_progress` (#583) émet des events `scraping` porteurs de
    `detail_done`/`detail_total`, en plus des events par heat.

    Sans eux, un heat de 250 participants restait figé plusieurs minutes entre
    deux events `on_heat_start`.
    """
    def fake_scrape(url, *, cache_probe=None, on_heat_start=None, on_detail_progress=None):
        if on_heat_start is not None:
            on_heat_start("triathlon-s-indiv", "Triathlon S", 1, 1)
        if on_detail_progress is not None:
            on_detail_progress("triathlon-s-indiv", "Triathlon S", 1, 1, 10, 50)
            on_detail_progress("triathlon-s-indiv", "Triathlon S", 1, 1, 50, 50)
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    _fake_klikego_provider(monkeypatch, enumerated=1, cached=0, failures=[])

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    scraping = [p for p in phases if p["phase"] == "scraping"]
    detail_events = [p for p in scraping if "detail_done" in p]
    assert [e["detail_done"] for e in detail_events] == [10, 50]
    assert all(e["detail_total"] == 50 for e in detail_events)
    assert all(e["heat_slug"] == "triathlon-s-indiv" for e in detail_events)
    assert all(e["heat_index"] == 1 and e["heats_total"] == 1 for e in detail_events)


def test_iter_import_event_single_heat_streame_la_progression_de_detail(
    db_session, monkeypatch,
):
    """`single_heat=True` garde la progression de la phase C (#698).

    L'ancienne branche appelait `scrape_all` directement : le flux SSE restait
    muet entre « Récupération des participants… » et la phase `saving`, alors
    qu'un seul heat Klikego peut compter ~250 finishers et que la phase C est
    justement la partie lente (#583).
    """
    def fake_scrape(url, *, single_heat=False, on_detail_progress=None, **kwargs):
        assert single_heat is True
        assert kwargs.get("cache_probe") is None, "une sous-unité demandée ne se saute pas"
        on_detail_progress("triathlon-s", "triathlon-s", 1, 1, 10, 40)
        on_detail_progress("triathlon-s", "triathlon-s", 1, 1, 40, 40)
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    _fake_klikego_provider(monkeypatch, enumerated=1, cached=0, failures=[])

    phases = list(
        import_service.iter_import_event(db_session, URL, _settings(), single_heat=True)
    )

    scraping = [p for p in phases if p["phase"] == "scraping"]
    detail_events = [p for p in scraping if "detail_done" in p]
    assert [e["detail_done"] for e in detail_events] == [10, 40]
    assert all(e["detail_total"] == 40 for e in detail_events)
    assert all(e["heat_index"] == 1 and e["heats_total"] == 1 for e in detail_events)
    assert phases[-1]["phase"] == "done"


def test_iter_import_event_single_heat_hors_klikego_reste_un_seul_event(
    db_session, monkeypatch,
):
    """Un fan-out sans phase C à rapporter garde le chemin bloquant (#698).

    Wiclax n'accepte pas `on_detail_progress` dans sa signature : le lui passer
    lèverait. Il n'y a rien à streamer, donc un seul event `scraping` — mais le
    couple `(results, trace)` doit rester identique au chemin nominal.
    """
    from app.scrapers import registry

    captured = {}

    def fake_scrape(url, *, single_heat=False, cache_probe=None, on_heat_start=None):
        captured["single_heat"] = single_heat
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    provider = registry.WiclaxProvider()
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)

    phases = list(
        import_service.iter_import_event(db_session, URL, _settings(), single_heat=True)
    )

    assert captured["single_heat"] is True
    assert len([p for p in phases if p["phase"] == "scraping"]) == 1
    assert phases[-1]["phase"] == "done"


def test_scrape_all_streaming_wiring_on_detail_progress_seulement_pour_klikego(
    db_session, monkeypatch,
):
    """`on_detail_progress` n'est câblé que pour Klikego (#583).

    C'est le seul fournisseur dont la phase C par participant justifie une
    notification par lot ; un autre fan-out (`FanoutProvider.scrape_event_all`,
    ex. Wiclax) ne l'accepte pas dans sa signature — le lui passer lèverait.
    """
    from app.scrapers import registry

    captured = {}

    def fake_scrape(url, *, cache_probe=None, on_heat_start=None):
        # Signature stricte : lèverait un TypeError si on_detail_progress
        # était passé, comme le vrai `FanoutProvider.scrape_event_all`.
        captured["called"] = True
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    provider = registry.WiclaxProvider()
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)

    phases = list(import_service.iter_import_event(db_session, URL, _settings()))

    assert captured.get("called") is True
    assert phases[-1]["phase"] == "done"


def test_iter_import_event_scraping_non_klikego_reste_un_seul_event(
    db_session, patch_scraper, monkeypatch,
):
    """Provider non-fan-out : un seul event `scraping`, pas de progression par heat.

    Un Wiclax, TimePulse, ou n'importe quel provider mono-course garde le
    comportement historique — le streaming par heat est spécifique à Klikego.
    """
    patch_scraper([_result("1", "DUPONT")])
    # `get_provider` retourne None pour une URL non-Klikego → chemin non-fan-out.
    non_klikego_url = "https://www.timepulse.fr/course/42/classement"
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: None)

    phases = list(
        import_service.iter_import_event(db_session, non_klikego_url, _settings())
    )

    scraping = [p for p in phases if p["phase"] == "scraping"]
    assert len(scraping) == 1
    assert "heat_index" not in scraping[0]


# ── Persist par lot (#706) ───────────────────────────────────────────────────


def _queries_for_persist(db_session, *, n: int, marker: str) -> list[str]:
    """Persiste `n` lignes neuves sur une course dédiée à `marker`, et renvoie
    le texte de toutes les requêtes SQL émises — même patron que
    `test_course_merge.py::test_the_query_count_does_not_grow_with_the_number_of_results`.
    """
    results = [
        _result(
            str(i), f"NOM{marker}{i}",
            event_name=f"Triathlon {marker}", source_url=f"https://www.klikego.com/{marker}",
        )
        for i in range(n)
    ]
    queries: list[str] = []

    def _record(conn, cursor, statement, *rest):
        queries.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        import_persistence.persist_results(db_session, f"https://www.klikego.com/{marker}", results)
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    return queries


def test_persist_results_la_lecture_des_athletes_ne_croit_pas_lineairement(db_session):
    """FR-001, FR-006 — la résolution (lecture) des athlètes est bornée par le
    nombre de tranches, pas par le nombre de lignes.

    Ce test porte sur les `SELECT ... FROM athletes`, pas sur le total brut de
    requêtes : sur SQLite, un flush portant plusieurs `INSERT` neufs n'est pas
    compilé en une seule instruction (contrairement à Postgres via
    `insertmanyvalues`, cf. `research.md`) — chaque ligne créée reste une
    requête distincte, et `get_or_create_course` (hors périmètre de #706, cf.
    `spec.md` § Assumptions) en ajoute une par ligne. Aucun de ces deux
    éléments n'est concerné par cette feature ; seule la lecture l'est, et
    c'est elle qui doit rester plate."""
    small = _queries_for_persist(db_session, n=10, marker="petitelect")
    big = _queries_for_persist(db_session, n=1200, marker="grandelect")

    def _select_athletes(queries: list[str]) -> list[str]:
        return [
            q for q in queries
            if q.strip().upper().startswith("SELECT") and "FROM ATHLETES" in q.upper()
        ]

    assert len(_select_athletes(big)) <= len(_select_athletes(small)) + 4, (
        f"{len(_select_athletes(small))} SELECT athletes pour 10 lignes, "
        f"{len(_select_athletes(big))} pour 1200 : la résolution semble encore "
        "émettre un SELECT par ligne plutôt que par tranche"
    )


def test_resolve_pending_appelle_les_fonctions_de_lot_par_tranche_pas_par_ligne(
    db_session, monkeypatch,
):
    """FR-001, FR-002, FR-006 — vérifie directement, via des espions sur les
    fonctions de repository, que `_Persister` les appelle un nombre de fois
    borné par le nombre de tranches (≈500 lignes), jamais une fois par ligne.

    Complète le test précédent : celui-ci isole le comportement du code de
    `_Persister` (l'objet de cette feature) de ce que SQLAlchemy/le dialecte
    font ensuite du SQL — une garantie qui tient quel que soit le dialecte,
    contrairement au comptage brut de requêtes SQL.
    """
    calls: Counter[str] = Counter()
    original_get_by_identity_keys = athlete_repository.get_by_identity_keys_batch
    original_create_athletes = athlete_repository.create_batch
    original_create_participations = participation_repository.create_batch

    def _spy_get_by_identity_keys(db, paires):
        calls["get_by_identity_keys_batch"] += 1
        return original_get_by_identity_keys(db, paires)

    def _spy_create_athletes(db, fields):
        calls["athlete_create_batch"] += 1
        return original_create_athletes(db, fields)

    def _spy_create_participations(db, fields):
        calls["participation_create_batch"] += 1
        return original_create_participations(db, fields)

    monkeypatch.setattr(athlete_repository, "get_by_identity_keys_batch", _spy_get_by_identity_keys)
    monkeypatch.setattr(athlete_repository, "create_batch", _spy_create_athletes)
    monkeypatch.setattr(participation_repository, "create_batch", _spy_create_participations)

    results = [_result(str(i), f"LOT{i}") for i in range(1200)]
    import_persistence.persist_results(db_session, "https://www.klikego.com/lot706", results)

    # 1200 lignes / tranche de ~500 → 3 tranches (500, 500, 200) : quelques
    # appels seulement, jamais 1200.
    assert calls["get_by_identity_keys_batch"] <= 5
    assert calls["athlete_create_batch"] <= 5
    assert calls["participation_create_batch"] <= 5


def _reimport_with_changed_times(db_session, *, n: int, marker: str, locked: bool = False) -> list[str]:
    """Importe `n` lignes, puis les réimporte toutes avec un temps changé ;
    rend le texte des requêtes du seul réimport. `locked` : fiches choisies par
    un admin, mises à jour dès `add`, hors de toute tranche."""
    url = f"https://www.klikego.com/{marker}"

    def _rows(total_time: str) -> list[ScrapedResult]:
        return [
            _result(
                str(i), f"NOM{marker}{i}", event_name=f"Triathlon {marker}",
                source_url=url, total_time=total_time,
            )
            for i in range(n)
        ]

    import_persistence.persist_results(db_session, url, _rows("01:59:00"))
    if locked:
        for row in db_session.query(Participation).join(Course).filter(Course.name == f"Triathlon {marker}"):
            participation_repository.update(db_session, row, athlete_locked=True)
    queries: list[str] = []

    def _record(conn, cursor, statement, *rest):
        queries.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        outcome = import_persistence.persist_results(db_session, url, _rows("02:01:00"))
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    assert outcome["updated"] == n
    return queries


@pytest.mark.parametrize("locked", [False, True])
def test_reimport_updates_are_batched_not_one_statement_per_row(db_session, monkeypatch, locked):
    """#1503 : un réimport dont toutes les lignes changent n'émet pas un
    UPDATE par participation, et les valeurs arrivent bien en base, flushées
    avant que le recalcul du verdict du club ne les relise."""
    original_recompute = tcn_count_repository.recompute_counts_for_tcn

    def _recompute_on_flushed_rows(db, **kwargs):
        assert not [o for o in db.dirty if isinstance(o, Participation)]
        return original_recompute(db, **kwargs)

    monkeypatch.setattr(tcn_count_repository, "recompute_counts_for_tcn", _recompute_on_flushed_rows)

    def _updates(queries: list[str]) -> int:
        return sum(q.strip().upper().startswith("UPDATE PARTICIPATIONS") for q in queries)

    small = _reimport_with_changed_times(db_session, n=50, marker="maj1503a", locked=locked)
    big = _reimport_with_changed_times(db_session, n=200, marker="maj1503b", locked=locked)

    assert _updates(big) == _updates(small), (
        f"{_updates(small)} UPDATE pour 50 lignes, {_updates(big)} pour 200"
    )
    db_session.expire_all()
    stored = db_session.query(Participation.total_time).join(Course).filter(
        Course.name == "Triathlon maj1503b"
    ).all()
    assert [t for (t,) in stored] == ["02:01:00"] * 200


def test_finalize_ne_recharge_plus_les_participations_d_une_deuxieme_fois(db_session):
    """FR-003 — `_index_course` charge déjà les participations de la course ;
    `finalize()` ne doit plus émettre un second `SELECT ... FROM participations`
    pour la même course."""
    queries = _queries_for_persist(db_session, n=5, marker="finalize")

    reloads = [
        q for q in queries
        if q.strip().upper().startswith("SELECT PARTICIPATIONS.ID") and "FROM PARTICIPATIONS" in q.upper()
    ]
    # Le SELECT du recalcul du verdict (#1206) ne charge pas de lignes : exclu.
    assert len(reloads) == 1, (
        f"{len(reloads)} requêtes SELECT...FROM participations pour une course : "
        "finalize() semble encore recharger une deuxième fois"
    )


def test_import_volumineux_produit_les_memes_compteurs_que_ligne_a_ligne(db_session, patch_scraper):
    """FR-004 — un scrape qui franchit une frontière de tranche (> 500 lignes)
    et mêle dossard déjà connu (chemin `_reconcile`), dossard neuf et sans
    dossard produit les mêmes compteurs que le comportement ligne à ligne."""
    premiers = [_result(str(i), f"CONNU{i}") for i in range(520)]
    patch_scraper(premiers)
    premier_import = import_service.import_event(db_session, URL, _settings())
    assert _counters(premier_import) == {
        "imported": 520, "updated": 0, "skipped": 0, "reconciled": 0,
    }

    _expire_cache(db_session)

    # Réimport : les 520 premiers dossards sont déjà connus (chemin
    # `_reconcile`), 520 nouveaux dossards neufs, et 10 lignes sans dossard —
    # de quoi franchir une frontière de tranche sur les trois chemins de
    # résolution à la fois.
    reimport = [_result(str(i), f"CONNU{i}") for i in range(520)]
    reimport += [_result(str(500 + i), f"NEUF{i}") for i in range(520, 1040)]
    reimport += [_result("", f"SANSDOSSARD{i}") for i in range(10)]
    patch_scraper(reimport)

    out = import_service.import_event(db_session, URL, _settings())

    # 520 dossards déjà connus (identiques → skip), 520 dossards neufs +
    # 10 lignes sans dossard, toutes nouvelles → imported.
    assert _counters(out) == {
        "imported": 530, "updated": 0, "skipped": 520, "reconciled": 0,
    }


def test_deux_lignes_du_meme_scrape_pour_le_meme_athlete_neuf_ne_creent_qu_une_fiche(
    db_session, patch_scraper,
):
    """Edge case de `spec.md` — collision intra-lot : deux lignes du même
    scrape désignent le même athlète neuf (même nom/prénom), sans dossard.
    Le comportement ligne à ligne crée deux participations pour un seul
    athlète (cf. `test_import_sans_dossard_conserve_les_homonymes_au_reimport`) — FR-004
    exige que la résolution par lot produise exactement le même résultat, et
    surtout **pas** deux fiches `Athlete` distinctes pour la même identité."""
    patch_scraper(
        [
            _result("", "COLLISION", prenom="Ada"),
            _result("", "COLLISION", prenom="Ada"),
        ]
    )

    out = import_service.import_event(db_session, URL, _settings())

    assert _counters(out) == {"imported": 2, "updated": 0, "skipped": 0, "reconciled": 0}
    athletes = athlete_repository.search(db_session, name="Collision", hide_pending_only=False)
    assert len(athletes) == 1


def test_deux_reconciliations_du_meme_scrape_vers_la_meme_identite_neuve_font_deux_fiches(
    db_session, patch_scraper,
):
    """Edge case le plus risqué de la mise en lot (#706) : deux dossards
    distincts, déjà connus sous deux graphies fautives différentes, sont
    corrigés dans le même scrape vers la **même** identité neuve — un cas de
    collision sur le chemin `_reconcile`, pas sur le chemin dossard neuf déjà
    couvert ci-dessus.

    Depuis #967, deux dossards d'une épreuve individuelle sont deux personnes :
    la première ligne crée la fiche corrigée, la seconde une fiche d'homonyme.
    Les deux sont des créations (`fusion=False`), jamais une fusion sur une
    fiche qui porterait alors les deux dossards (FR-008)."""
    patch_scraper(
        [_result("1", "BERRE", "Audrey LE"), _result("2", "BERR", "Audrey LE")]
    )
    import_service.import_event(db_session, URL, _settings())

    patch_scraper(
        [_result("1", "LE BERRE", "Audrey"), _result("2", "LE BERRE", "Audrey")]
    )
    phases = list(import_service.iter_import_event(db_session, URL, _settings(), force=True))
    done = phases[-1]

    assert done["reconciled"] == 2
    assert len(done["homonyms_created"]) == 1
    by_ancien = {r.ancien: r for r in done["reassignments"]}
    assert by_ancien["BERRE | Audrey LE"].fusion is False
    assert by_ancien["BERR | Audrey LE"].fusion is False
    assert by_ancien["BERRE | Audrey LE"].nouveau == "LE BERRE | Audrey"
    assert by_ancien["BERR | Audrey LE"].nouveau == "LE BERRE | Audrey"

    # Deux fiches de même identité : la principale et son homonyme, une
    # participation chacune.
    cible = athlete_repository.get_by_identity_keys(db_session, "LE BERRE", "Audrey")
    assert cible is not None
    course = course_repository.get_latest_by_source_url(db_session, URL)
    rows = participation_repository.list_for_course(db_session, course.id)
    assert sorted((row.athlete.last_name_key, row.athlete.homonym_rank) for row in rows) == [
        ("leberre", 0), ("leberre", 1),
    ]
    assert cible.id in {row.athlete_id for row in rows}


# ── Relais attribué à ses équipiers (#894) : le rescrape ne défait rien ──────
#
# `_Persister` est le point d'écriture unique des trois entrées (rescrape d'une
# épreuve, `rescrape-db`, import web SSE) : le couvrir ici couvre les trois.


def _relais_attribue(db_session, patch_scraper, monkeypatch, bib, nom, prenom=""):
    # Importé sans découpage (avant #895), puis composé à la main : c'est la
    # composition posée par un administrateur que le rescrape doit garder.
    _import_before_895(
        db_session, patch_scraper, monkeypatch,
        [_result(bib, nom, prenom, is_relay=True, event_type="triathlon-s")],
    )
    course = course_repository.get_latest_by_source_url(db_session, URL)
    (ligne,) = participation_repository.list_for_course(db_session, course.id)
    jean = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    paul = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    auteur = user_repository.create(db_session, email="admin@exemple.fr")
    db_session.flush()
    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )
    db_session.commit()
    _expire_cache(db_session)
    return course, ligne, jean, paul


def _composition_intacte(db_session, course, ligne, jean, paul):
    rows = participation_repository.list_for_course(db_session, course.id)
    assert [row.id for row in rows] == [ligne.id]
    assert rows[0].athlete_id == jean.id
    assert [a.id for a in rows[0].teammates] == [jean.id, paul.id]


@pytest.mark.parametrize("bib", ["7", ""], ids=["avec-dossard", "sans-dossard"])
def test_rescrape_garde_la_composition_d_un_relais_attribue(db_session, patch_scraper, monkeypatch, bib):
    course, ligne, jean, paul = _relais_attribue(
        db_session, patch_scraper, monkeypatch, bib, "DUPONT Jean / MARTIN Paul"
    )

    patch_scraper([
        _result(bib, "DUPONT Jean / MARTIN Paul", "", is_relay=True, event_type="triathlon-s")
    ])
    import_service.import_event(db_session, URL, _settings())

    _composition_intacte(db_session, course, ligne, jean, paul)
    assert athlete_repository.get_by_identity_keys(db_session, "DUPONT Jean / MARTIN Paul", "") is None


@pytest.mark.parametrize(
    ("nom", "prenom", "nom_rescrape", "prenom_rescrape"),
    [
        pytest.param("DUPONT JEAN / MARTIN", "PAUL", "DUPONT JEAN / MARTIN", "PAUL", id="nom-decoupe"),
        pytest.param(
            "DUPONT Jean / MARTIN Paul", "", "dupont jean /  MARTIN paul", "", id="casse-et-espaces"
        ),
        pytest.param("DUPONT Jéan & MARTIN Paul", "", "DUPONT Jean & MARTIN Paul", "", id="accents"),
    ],
)
def test_rescrape_sans_dossard_apparie_par_le_nom_d_equipe(
    db_session, patch_scraper, monkeypatch, nom, prenom, nom_rescrape, prenom_rescrape
):
    course, ligne, jean, paul = _relais_attribue(db_session, patch_scraper, monkeypatch, "", nom, prenom)

    patch_scraper([
        _result("", nom_rescrape, prenom_rescrape, is_relay=True, event_type="triathlon-s")
    ])
    import_service.import_event(db_session, URL, _settings())

    _composition_intacte(db_session, course, ligne, jean, paul)


def test_rescrape_avec_dossard_ne_reconcilie_pas_un_relais_attribue(
    db_session, patch_scraper, monkeypatch
):
    # Nom d'équipe découpé en nom + prénom (timepulse) : `_reconcile_blocked`,
    # qui ne protège que d'un prénom vidé, laisserait passer la réconciliation.
    course, ligne, jean, paul = _relais_attribue(
        db_session, patch_scraper, monkeypatch, "7", "DUPONT JEAN / MARTIN", "PAUL"
    )

    patch_scraper([
        _result("7", "DUPONT JEAN / MARTIN", "PAUL", is_relay=True, event_type="triathlon-s")
    ])
    import_service.import_event(db_session, URL, _settings())

    _composition_intacte(db_session, course, ligne, jean, paul)
    assert athlete_repository.get_by_identity_keys(db_session, "DUPONT JEAN / MARTIN", "PAUL") is None


def test_rescrape_met_a_jour_les_valeurs_d_un_relais_attribue(
    db_session, patch_scraper, monkeypatch
):
    course, ligne, jean, paul = _relais_attribue(
        db_session, patch_scraper, monkeypatch, "7", "DUPONT Jean / MARTIN Paul"
    )

    patch_scraper([
        _result(
            "7", "DUPONT Jean / MARTIN Paul", "", is_relay=True, event_type="triathlon-s",
            total_time="01:45:00",
        )
    ])
    import_service.import_event(db_session, URL, _settings())

    assert participation_repository.get(db_session, ligne.id).total_time == "01:45:00"


# ── Relais nommés découpés à l'import (#895) ──────────────────────────────────


def _relay(bib, nom, prenom, **kw) -> ScrapedResult:
    return _result(bib, nom, prenom, is_relay=True, event_type="triathlon-s", **kw)


def _only_relay_row(db_session, url=URL):
    course = course_repository.get_latest_by_source_url(db_session, url)
    (row,) = participation_repository.list_for_course(db_session, course.id)
    return row


def _names(athletes):
    return [(athlete.nom, athlete.prenom) for athlete in athletes]


def test_import_splits_parallel_lists_relay(db_session, patch_scraper):
    patch_scraper([_relay("7", "CANNIOU/OLIVIER", "Cedric/Leclerc")])

    out = import_service.import_event(db_session, URL, _settings())

    row = _only_relay_row(db_session)
    assert _names(row.teammates) == [("CANNIOU", "Cedric"), ("OLIVIER", "Leclerc")]
    assert row.athlete_id == row.teammates[0].id
    assert row.team_name == "CANNIOU/OLIVIER Cedric/Leclerc"
    assert athlete_repository.get_by_identity_keys(
        db_session, "CANNIOU/OLIVIER", "Cedric/Leclerc") is None
    assert out["imported"] == 1


def test_import_attaches_teammates_published_by_the_source(db_session, patch_scraper):
    """#1220 : Wiclax publie les équipiers à part ; l'équipe garde son nom."""
    patch_scraper([_relay("1", "PEPIFOLIES SQUAD", "", teammates=(("CATINON", "Nicolas"), ("PEPIN", "Lea")))])

    import_service.import_event(db_session, URL, _settings())

    row = _only_relay_row(db_session)
    assert _names(row.teammates) == [("CATINON", "Nicolas"), ("PEPIN", "Lea")]
    assert row.team_name == "PEPIFOLIES SQUAD"
    assert athlete_repository.get_by_identity_keys(db_session, "PEPIFOLIES SQUAD", "") is None


def test_import_splits_a_wiclax_team_whose_twin_repeats_a_teammate(db_session, patch_scraper):
    """#1283, Relais S 431 : l'équipier de deux relais, dédoublonné par le scraper,
    ne fait plus refuser le découpage (FR-010)."""
    from app.scrapers.wiclax import _attach_teammates

    team = _relay("431", "LES MOUETTES", "")
    team.raw_data["d"] = "431"
    members = [
        _result("", nom, prenom, raw_data={"d": f"431{rank}"})
        for rank, (nom, prenom) in enumerate(
            [("L'APPARTIEN", "Jean-Pierre"), ("DURAND", "Anne"), ("L APPARTIEN", "JEAN PIERRE")], start=1
        )
    ]
    _attach_teammates([team], members)
    patch_scraper([team])

    import_service.import_event(db_session, URL, _settings())

    row = _only_relay_row(db_session)
    assert _names(row.teammates) == [("L'APPARTIEN", "Jean-Pierre"), ("DURAND", "Anne")]
    assert row.team_name == "LES MOUETTES"


def test_import_split_reuses_existing_athlete_without_touching_clubs(db_session, patch_scraper):
    existing = athlete_repository.get_or_create(
        db_session, nom="MASSONNEAU", prenom="Pierre", club="TRI CLUB"
    )
    db_session.commit()
    patch_scraper([_relay("", "MASSONNEAU PIERRE", "/ BESANCON FABIEN .", club="TEAM TCC")])

    import_service.import_event(db_session, URL, _settings())

    row = _only_relay_row(db_session)
    first, second = row.teammates
    assert first.id == existing.id
    assert first.club == "TRI CLUB"
    assert (second.nom, second.prenom, second.gender, second.club) == (
        "BESANCON", "FABIEN", "", None
    )
    assert row.club == "TEAM TCC"
    assert athlete_repository.get_by_identity_keys(
        db_session, "MASSONNEAU PIERRE", "/ BESANCON FABIEN .") is None


def test_composed_relay_does_not_freeze_the_first_teammate_club(db_session, patch_scraper):
    """#1153: the composed row carries the team club, which says nothing of the
    first teammate's own club, so its date must not block an older solo race."""
    patch_scraper([_relay("7", "CANNIOU/OLIVIER", "Cedric/Leclerc", club="TEAM TCC")])
    import_service.import_event(db_session, URL, _settings())

    patch_scraper([
        _result(
            "3", "CANNIOU", prenom="Cedric", club="TRIATHLON CLUB NANTAIS",
            source_url=_OLD_URL, event_name="Triathlon d'antan", event_date=date(2024, 5, 4),
        )
    ])
    import_service.import_event(db_session, _OLD_URL, _settings())

    first = _only_relay_row(db_session).teammates[0]
    assert (first.nom, first.prenom, first.club) == ("CANNIOU", "Cedric", "TRIATHLON CLUB NANTAIS")


def test_import_split_finds_an_existing_athlete_published_firstname_first(
    db_session, patch_scraper
):
    """All-caps « PRÉNOM NOM » reads as « NOM PRÉNOM »: the existing fiche decides the order."""
    existing = athlete_repository.get_or_create(
        db_session, nom="KERMARREC", prenom="Lucie", club="TRIATHLON CLUB NANTAIS"
    )
    db_session.commit()
    patch_scraper([_relay("13", "LUCIE KERMARREC", "/ FANNY LERAY .")])

    import_service.import_event(db_session, URL, _settings())

    first, second = _only_relay_row(db_session).teammates
    assert first.id == existing.id
    assert (second.nom, second.prenom) == ("FANNY", "LERAY")
    assert athlete_repository.get_by_identity_keys(db_session, "LUCIE", "KERMARREC") is None


@pytest.mark.parametrize("tranche", [500, 1], ids=["un-lot", "tranche-unitaire"])
def test_import_splits_several_relays_in_one_batch(db_session, patch_scraper, monkeypatch, tranche):
    monkeypatch.setattr(import_persistence, "_CHUNK_SIZE", tranche)
    patch_scraper([
        _relay("7", "CANNIOU/OLIVIER", "Cedric/Leclerc"),
        _relay("", "MASSONNEAU PIERRE", "/ BESANCON FABIEN ."),
        _result("12", "DURAND", "Luc", event_name="Course individuelle"),
    ])

    import_service.import_event(db_session, URL, _settings())

    relay_course = course_repository.get_by_identity(
        db_session, "Triathlon de Nantes", date(2026, 5, 16), "triathlon-s", True
    )
    rows = participation_repository.list_for_course(db_session, relay_course.id)
    assert sorted(_names(row.teammates) for row in rows) == [
        [("CANNIOU", "Cedric"), ("OLIVIER", "Leclerc")],
        [("MASSONNEAU", "PIERRE"), ("BESANCON", "FABIEN")],
    ]
    solo = athlete_repository.get_by_identity_keys(db_session, "DURAND", "Luc")
    (solo_row,) = solo.participations
    assert solo_row.teammates == [] and solo_row.team_name is None


def test_import_keeps_group_names_as_team_athletes(db_session, patch_scraper):
    patch_scraper([
        _relay("1", "TEAM GV", "."),
        _relay("2", "LES BARBAPAPAS", "Alex et Margot"),
        _relay("3", "MARTIN JEAN PIERRE", "/ DUPONT PAUL ."),
    ])

    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    rows = participation_repository.list_for_course(db_session, course.id)
    assert sorted((row.athlete.nom, row.athlete.prenom) for row in rows) == [
        ("LES BARBAPAPAS", "Alex et Margot"), ("MARTIN JEAN PIERRE", "/ DUPONT PAUL ."),
        ("TEAM GV", "."),
    ]
    assert all(row.teammates == [] and row.team_name is None for row in rows)

    group = next(row for row in rows if row.athlete.nom == "TEAM GV")
    jean = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    paul = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    admin = user_repository.create(db_session, email="admin@exemple.fr")
    db_session.flush()
    admin_actions.set_teammates(
        db_session, participation_id=group.id, teammates=[jean.id, paul.id], user_id=admin.id
    )
    assert _names(group.teammates) == [("DUPONT", "Jean"), ("MARTIN", "Paul")]


def test_import_does_not_split_when_a_teammate_already_races_on_the_course(
    db_session, patch_scraper
):
    patch_scraper([_relay("1", "DUPONT", "Jean")])
    import_service.import_event(db_session, URL, _settings())
    _expire_cache(db_session)

    patch_scraper([_relay("1", "DUPONT", "Jean"), _relay("2", "DUPONT Jean / MARTIN Paul", "")])
    out = import_service.import_event(db_session, URL, _settings())

    assert out["imported"] == 1
    team = athlete_repository.get_by_identity_keys(db_session, "DUPONT Jean / MARTIN Paul", "")
    (row,) = team.participations
    assert row.teammates == []
    assert athlete_repository.get_by_identity_keys(db_session, "MARTIN", "Paul") is None


def test_import_does_not_split_two_lines_sharing_a_new_teammate(db_session, patch_scraper):
    patch_scraper([
        _relay("1", "DUPONT Jean / MARTIN Paul", ""),
        _relay("2", "DURAND Luc / MARTIN Paul", ""),
    ])

    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    rows = {
        row.bib_number: row
        for row in participation_repository.list_for_course(db_session, course.id)
    }
    assert _names(rows["1"].teammates) == [("DUPONT", "Jean"), ("MARTIN", "Paul")]
    assert rows["2"].teammates == []
    assert (rows["2"].athlete.nom, rows["2"].athlete.prenom) == ("DURAND Luc / MARTIN Paul", "")


def test_import_never_splits_outside_relays(db_session, patch_scraper, monkeypatch):
    def forbidden(_published):
        raise AssertionError("split_relay_teammates appelée hors relais")

    monkeypatch.setattr(import_fields, "split_relay_teammates", forbidden)
    patch_scraper([
        _result("1", "CHAIGNEAU BENJAMIN", "/ LENOIR-LEDOUX CHRISTELLE ."),
        _result("2", "LES PATATALO", "Gaelle et Laure"),
        _result("3", "DUBOIS-HERRY", "Anne-Sophie"),
    ])

    import_service.import_event(db_session, URL, _settings())

    course = course_repository.get_latest_by_source_url(db_session, URL)
    rows = participation_repository.list_for_course(db_session, course.id)
    assert sorted((row.athlete.nom, row.athlete.prenom) for row in rows) == [
        ("CHAIGNEAU BENJAMIN", "/ LENOIR-LEDOUX CHRISTELLE ."),
        ("DUBOIS-HERRY", "Anne-Sophie"),
        ("LES PATATALO", "Gaelle et Laure"),
    ]
    assert all(row.teammates == [] and row.team_name is None for row in rows)


def test_import_keeps_hyphenated_teammate_names(db_session, patch_scraper):
    patch_scraper([_relay("7", "PINSON/ROCHEFORT-CUNIN", "Eric/Emmanuel")])

    import_service.import_event(db_session, URL, _settings())

    assert _names(_only_relay_row(db_session).teammates) == [
        ("PINSON", "Eric"), ("ROCHEFORT-CUNIN", "Emmanuel"),
    ]


def _import_before_895(db_session, patch_scraper, monkeypatch, results):
    """État d'une épreuve importée avant #895 : relais portés par leur fiche d'équipe."""
    with monkeypatch.context() as patch:
        patch.setattr(import_fields, "split_relay_teammates", lambda _published: None)
        patch_scraper(results)
        import_service.import_event(db_session, URL, _settings())
    db_session.commit()
    _expire_cache(db_session)


@pytest.mark.parametrize("bib", ["7", ""], ids=["avec-dossard", "sans-dossard"])
def test_rescrape_splits_a_relay_imported_before_895(db_session, patch_scraper, monkeypatch, bib):
    line = _relay(bib, "MASSONNEAU PIERRE", "/ BESANCON FABIEN .")
    _import_before_895(db_session, patch_scraper, monkeypatch, [line])
    before = _only_relay_row(db_session)
    team_id = before.athlete_id

    patch_scraper([line])
    out = import_service.import_event(db_session, URL, _settings())

    row = _only_relay_row(db_session)
    assert row.id == before.id
    assert _names(row.teammates) == [("MASSONNEAU", "PIERRE"), ("BESANCON", "FABIEN")]
    assert row.athlete_id == row.teammates[0].id
    assert row.team_name == "MASSONNEAU PIERRE / BESANCON FABIEN ."
    assert athlete_repository.get(db_session, team_id) is None
    assert (out["imported"], out["updated"]) == (0, 1)


@pytest.mark.parametrize("bib", ["400", ""], ids=["avec-dossard", "sans-dossard"])
def test_rescrape_splits_a_duo_whose_name_carries_a_particle(db_session, patch_scraper, monkeypatch, bib):
    # Épreuve 400 (#1237) : la source coupe « LE TULZO NICOLAS / LE TULZO ROXANE . » au « / ».
    duo = _relay(bib, "LE TULZO NICOLAS", "/ LE TULZO ROXANE .", total_time="01:12:34")
    solo = _relay("12", "DURAND", "Luc")
    _import_before_895(db_session, patch_scraper, monkeypatch, [duo, solo])
    course = course_repository.get_latest_by_source_url(db_session, URL)
    before = next(
        row for row in participation_repository.list_for_course(db_session, course.id)
        if row.athlete.nom == "LE TULZO NICOLAS"
    )
    before_id, team_id = before.id, before.athlete_id

    patch_scraper([duo, solo])
    import_service.import_event(db_session, URL, _settings())

    rows = participation_repository.list_for_course(db_session, course.id)
    assert len(rows) == 2
    row = next(row for row in rows if row.id == before_id)
    assert _names(row.teammates) == [("LE TULZO", "NICOLAS"), ("LE TULZO", "ROXANE")]
    assert row.team_name == "LE TULZO NICOLAS / LE TULZO ROXANE ."
    assert row.total_time == "01:12:34"
    assert athlete_repository.get(db_session, team_id) is None
    single = next(row for row in rows if row.id != before_id)
    assert (single.athlete.nom, single.athlete.prenom, single.teammates) == ("DURAND", "Luc", [])


def test_rescrape_splits_a_solo_row_carried_by_its_first_teammate(db_session, patch_scraper):
    """#1254, épreuve 963 : importée en solo (une ligne par dossard, rattachée au
    premier équipier), puis rescrapée en duo avec ses deux équipiers."""
    patch_scraper([_relay("7", "DUPONT", "Jean")])
    import_service.import_event(db_session, URL, _settings())
    db_session.commit()
    _expire_cache(db_session)
    before = _only_relay_row(db_session)

    patch_scraper([_relay(
        "7", "DUPONT Jean / MARTIN Paul", "", teammates=(("DUPONT", "Jean"), ("MARTIN", "Paul")),
    )])
    out = import_service.import_event(db_session, URL, _settings())

    row = _only_relay_row(db_session)
    assert row.id == before.id
    assert _names(row.teammates) == [("DUPONT", "Jean"), ("MARTIN", "Paul")]
    assert row.athlete_id == before.athlete_id
    assert (out["imported"], out["updated"]) == (0, 1)


def test_rescrape_keeps_a_team_athlete_that_still_has_other_results(
    db_session, patch_scraper, monkeypatch
):
    line = _relay("7", "MASSONNEAU PIERRE", "/ BESANCON FABIEN .")
    _import_before_895(db_session, patch_scraper, monkeypatch, [line])
    team_id = _only_relay_row(db_session).athlete_id
    other = course_repository.get_or_create(
        db_session, name="Autre relais", event_date=date(2026, 6, 1), event_type="triathlon-s"
    )
    participation_repository.create(
        db_session, athlete_id=team_id, course_id=other.id, bib_number="3", is_relay=True
    )
    db_session.commit()

    patch_scraper([line])
    import_service.import_event(db_session, URL, _settings())

    team = athlete_repository.get(db_session, team_id)
    assert [p.course_id for p in team.participations] == [other.id]


def test_rescrape_of_split_relays_is_idempotent(db_session, patch_scraper):
    from app.models.athlete import Athlete

    lines = [
        _relay("7", "CANNIOU/OLIVIER", "Cedric/Leclerc"),
        _relay("", "MASSONNEAU PIERRE", "/ BESANCON FABIEN ."),
    ]
    patch_scraper(lines)
    import_service.import_event(db_session, URL, _settings())
    course = course_repository.get_latest_by_source_url(db_session, URL)

    def snapshot():
        rows = participation_repository.list_for_course(db_session, course.id)
        return sorted((row.id, row.athlete_id, tuple(a.id for a in row.teammates)) for row in rows)

    first = snapshot()
    athletes = db_session.query(Athlete).count()
    for _ in range(2):
        _expire_cache(db_session)
        patch_scraper(lines)
        out = import_service.import_event(db_session, URL, _settings())
        assert out["imported"] == 0
        assert snapshot() == first
        assert db_session.query(Athlete).count() == athletes


def test_rescrape_keeps_a_composition_set_by_an_admin(db_session, patch_scraper):
    line = _relay("7", "DUPONT Jean / MARTIN Paul", "")
    patch_scraper([line])
    import_service.import_event(db_session, URL, _settings())
    row = _only_relay_row(db_session)
    jean, paul = row.teammates
    luc = athlete_repository.get_or_create(db_session, nom="DURAND", prenom="Luc")
    admin = user_repository.create(db_session, email="admin@exemple.fr")
    db_session.flush()
    admin_actions.set_teammates(
        db_session, participation_id=row.id, teammates=[paul.id, jean.id, luc.id],
        user_id=admin.id,
    )
    db_session.commit()
    _expire_cache(db_session)

    patch_scraper([line])
    import_service.import_event(db_session, URL, _settings())

    assert [a.id for a in _only_relay_row(db_session).teammates] == [paul.id, jean.id, luc.id]


# ── Retours de revue (#895) ───────────────────────────────────────────────────


def _relay_rows(db_session):
    course = course_repository.get_latest_by_source_url(db_session, URL)
    return participation_repository.list_for_course(db_session, course.id)


def test_rescrape_does_not_duplicate_a_team_with_several_bibless_rows(
    db_session, patch_scraper, monkeypatch
):
    lines = [
        _relay("", "DUPONT Jean / MARTIN Paul", "", total_time="01:00:00"),
        _relay("", "DUPONT Jean / MARTIN Paul", "", total_time="01:10:00"),
    ]
    _import_before_895(db_session, patch_scraper, monkeypatch, lines)

    patch_scraper(lines)
    out = import_service.import_event(db_session, URL, _settings())

    assert len(_relay_rows(db_session)) == 2
    assert out["imported"] == 0


def test_split_fallback_keeps_the_reconcile_guard(db_session, patch_scraper, monkeypatch):
    # #66 : une correction qui viderait le prénom ne réconcilie jamais, même quand
    # le découpage retombe sur le chemin d'avant #895 (MARTIN PAUL déjà présent).
    _import_before_895(db_session, patch_scraper, monkeypatch, [
        _relay("7", "DUPONT JEAN", "/ MARTIN PAUL"), _relay("8", "MARTIN", "PAUL"),
    ])

    patch_scraper([_relay("7", "DUPONT JEAN / MARTIN PAUL", ""), _relay("8", "MARTIN", "PAUL")])
    out = import_service.import_event(db_session, URL, _settings())

    assert out["reconciled"] == 0
    # Les deux graphies d'une équipe partagent une clé depuis #1192 : la fiche
    # retrouvée est celle d'origine, prénom intact.
    equipe = athlete_repository.get_by_identity_keys(db_session, "DUPONT JEAN / MARTIN PAUL", "")
    assert (equipe.nom, equipe.prenom) == ("DUPONT JEAN", "/ MARTIN PAUL")


def test_guard_holds_when_the_individual_line_comes_in_a_later_tranche(
    db_session, patch_scraper, monkeypatch
):
    monkeypatch.setattr(import_persistence, "_CHUNK_SIZE", 1)
    patch_scraper([_relay("1", "DUPONT Jean / MARTIN Paul", ""), _relay("2", "DUPONT", "Jean")])

    import_service.import_event(db_session, URL, _settings())

    jean = athlete_repository.get_by_identity_keys(db_session, "DUPONT", "Jean")
    rows = _relay_rows(db_session)
    assert [row.bib_number for row in rows if jean.id in {row.athlete_id, *(a.id for a in row.teammates)}] == ["2"]


def test_resplit_purges_the_team_athlete_even_without_field_change(
    db_session, patch_scraper, monkeypatch
):
    line = _relay("7", "DUPONT Jean / MARTIN Paul", "")
    _import_before_895(db_session, patch_scraper, monkeypatch, [line])
    (row,) = _relay_rows(db_session)
    # `reassign_participation` vide une composition mais garde `team_name`.
    row.team_name = "DUPONT Jean / MARTIN Paul"
    team_id = row.athlete_id
    db_session.commit()

    patch_scraper([line])
    import_service.import_event(db_session, URL, _settings())
    db_session.expire_all()

    assert athlete_repository.get(db_session, team_id) is None


# ── Revue de la PR parapluie #1001 ────────────────────────────────────────────


def _compose(db_session, participation, *names):
    athletes = [athlete_repository.get_or_create(db_session, nom=nom, prenom=prenom)
                for nom, prenom in names]
    admins = user_repository.find_by_email(db_session, "admin@exemple.fr")
    admin = admins[0] if admins else user_repository.create(db_session, email="admin@exemple.fr")
    db_session.flush()
    admin_actions.set_teammates(
        db_session, participation_id=participation.id,
        teammates=[athlete.id for athlete in athletes], user_id=admin.id,
    )


@pytest.mark.parametrize("order", [1, -1], ids=["meme-ordre", "ordre-inverse"])
def test_rescrape_does_not_cross_two_composed_relays_with_the_same_team_name(
    db_session, patch_scraper, order
):
    lines = [
        _relay("", "LES COPAINS", "", total_time="01:00:00"),
        _relay("", "LES COPAINS", "", total_time="01:10:00"),
    ]
    patch_scraper(lines)
    import_service.import_event(db_session, URL, _settings())
    first, second = sorted(_relay_rows(db_session), key=lambda row: row.total_time)
    _compose(db_session, first, ("DUPONT", "Jean"), ("MARTIN", "Paul"))
    _compose(db_session, second, ("DURAND", "Luc"), ("PETIT", "Marc"))
    db_session.commit()
    _expire_cache(db_session)

    patch_scraper(lines[::order])
    import_service.import_event(db_session, URL, _settings())

    rows = {row.id: row for row in _relay_rows(db_session)}
    assert set(rows) == {first.id, second.id}
    assert rows[first.id].total_time == "01:00:00"
    assert rows[second.id].total_time == "01:10:00"
    assert athlete_repository.get_by_identity_keys(db_session, "LES COPAINS", "") is None


def test_rescrape_finds_a_composed_relay_whose_course_only_is_a_relay(db_session, patch_scraper):
    # Heat klikego : l'épreuve est retrouvée par son URL (règle R, #289) même après
    # que l'admin l'a marquée relais, alors que la ligne publiée ne l'est pas.
    heat_url = "https://www.klikego.com/resultats/mesquer/1677015306084-12?heat=duo"
    line = _result("", "LES COPAINS", "", event_type="triathlon-s", source_url=heat_url)
    patch_scraper([line])
    import_service.import_event(db_session, heat_url, _settings())
    course = course_repository.get_latest_by_source_url(db_session, heat_url)
    (row,) = participation_repository.list_for_course(db_session, course.id)
    course.is_relay = True
    db_session.flush()
    _compose(db_session, row, ("DUPONT", "Jean"), ("MARTIN", "Paul"))
    db_session.commit()
    _expire_cache(db_session, heat_url)

    patch_scraper([line])
    out = import_service.import_event(db_session, heat_url, _settings())

    assert [r.id for r in participation_repository.list_for_course(db_session, course.id)] == [
        row.id
    ]
    assert out["imported"] == 0
    assert athlete_repository.get_by_identity_keys(db_session, "LES COPAINS", "") is None


_HEAT_URL = "https://www.klikego.com/resultats/frenchman/1677015306084-12?heat=duo"


def _import_heat(db_session, patch_scraper, *, streaming=False, **kw):
    patch_scraper([_result("12", "DUPONT", source_url=_HEAT_URL, **kw)])
    if streaming:
        return list(import_service.iter_import_event(db_session, _HEAT_URL, _settings()))
    return import_service.import_event(db_session, _HEAT_URL, _settings())


def _imported_heat(db_session, patch_scraper, event_date):
    _import_heat(db_session, patch_scraper, event_date=event_date)
    course = course_repository.get_latest_by_source_url(db_session, _HEAT_URL)
    db_session.commit()
    _expire_cache(db_session, _HEAT_URL)
    return course


@pytest.mark.parametrize("streaming", [False, True])
def test_rescrape_redates_a_reconciled_course_from_its_per_heat_date(
    db_session, patch_scraper, streaming
):
    # #972 : la date par heat de `live5/index.jsp` corrige une épreuve importée
    # à la date d'événement, que la règle R retrouve sans jamais la redater.
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))

    _import_heat(
        db_session, patch_scraper, streaming=streaming,
        event_date=date(2026, 5, 15), heat_dated=True,
    )

    assert course_repository.get_latest_by_source_url(db_session, _HEAT_URL).id == course.id
    assert course.event_date == date(2026, 5, 15)


def test_redated_course_is_still_reclassified_in_the_same_rescrape(db_session, patch_scraper):
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))

    _import_heat(
        db_session, patch_scraper,
        event_date=date(2026, 5, 15), heat_dated=True, event_type="triathlon-s",
    )

    assert course.event_type == "triathlon-s"


def test_rescrape_without_per_heat_date_keeps_the_course_date(db_session, patch_scraper):
    # `--single-heat` et un heat absent de l'index retombent sur la date
    # d'événement : elle ne fait pas foi, elle ne réécrit rien.
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 15))

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 13))

    assert course.event_date == date(2026, 5, 15)


def test_redate_skips_a_date_whose_identity_is_already_taken(db_session, patch_scraper):
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))
    course_repository.get_or_create(
        db_session, name=course.name, event_date=date(2026, 5, 15),
        event_type=course.event_type, source_url="https://www.klikego.com/autre",
        provider="klikego", is_relay=course.is_relay,
    )
    db_session.commit()

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 15), heat_dated=True)

    assert course.event_date == date(2026, 5, 13)


def test_redate_keeps_a_date_corrected_by_an_admin(db_session, patch_scraper):
    # #1896
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))
    admin = user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin")
    admin_actions.update_course(
        db_session, course_id=course.id, fields={"event_date": date(2026, 5, 16)}, user_id=admin.id
    )
    db_session.commit()

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 15), heat_dated=True)

    assert course.event_date == date(2026, 5, 16)


@pytest.mark.parametrize(
    ("corrections", "expected"),
    [
        ([{"name": "Frenchman duo"}], date(2026, 5, 15)),
        ([{"event_date": date(2026, 5, 16)}, {"name": "Frenchman duo"}], date(2026, 5, 16)),
    ],
    ids=["renamed_only", "redated_then_renamed"],
)
def test_redate_is_blocked_by_a_date_correction_only(db_session, patch_scraper, corrections, expected):
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))
    admin = user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin")
    for fields in corrections:
        admin_actions.update_course(db_session, course_id=course.id, fields=fields, user_id=admin.id)
    db_session.commit()

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 15), heat_dated=True)

    assert course.event_date == expected


def test_rescrape_turns_a_reconciled_course_into_a_relay(db_session, patch_scraper):
    # #1263 : un heat de duos importé en solo, que la règle R retrouve sans
    # jamais réécrire son `is_relay`.
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 13), is_relay=True)

    assert db_session.query(Course.id, Course.is_relay).all() == [(course.id, True)]


def test_relay_rescrape_skips_an_identity_already_taken(db_session, patch_scraper):
    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))
    course_repository.get_or_create(
        db_session, name=course.name, event_date=course.event_date,
        event_type=course.event_type, source_url="https://www.klikego.com/autre",
        provider="klikego", is_relay=True,
    )
    db_session.commit()

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 13), is_relay=True)

    assert course.is_relay is False


def test_relay_rescrape_keeps_an_admin_identity_correction(db_session, patch_scraper):
    from app.repositories import admin_action_log_repository, user_repository

    course = _imported_heat(db_session, patch_scraper, date(2026, 5, 13))
    admin = user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin")
    admin_action_log_repository.create(
        db_session, user_id=admin.id, action="course.update", entity_type="course",
        entity_id=course.id, payload={},
    )
    db_session.commit()

    _import_heat(db_session, patch_scraper, event_date=date(2026, 5, 13), is_relay=True)

    assert course.is_relay is False


# ── Aucune transaction de lecture tenue pendant le scrape (#1015) ────────────


def _patch_fanout_transaction_capture(monkeypatch, db):
    from app.scrapers import registry

    provider = registry.KlikegoProvider()
    monkeypatch.setattr(import_dispatch.registry, "get_provider", lambda url: provider)
    captured = {}

    def fake_scrape(url, **kwargs):
        captured["in_transaction"] = db.in_transaction()
        return [_result("1", "DUPONT")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", fake_scrape)
    return captured


@pytest.mark.parametrize("streaming", [True, False], ids=["iter_import_event", "import_event"])
def test_import_releases_the_cache_read_transaction_before_scraping(db_session, monkeypatch, streaming):
    captured = _patch_fanout_transaction_capture(monkeypatch, db_session)

    if streaming:
        list(import_service.iter_import_event(db_session, URL, _settings()))
    else:
        import_service.import_event(db_session, URL, _settings())

    assert captured["in_transaction"] is False


def test_cache_probe_ends_its_read_transaction_after_each_heat(db_session):
    probe = import_dispatch._make_cache_probe(db_session, _settings())

    probe("https://www.klikego.com/resultats/inconnu/1")

    assert db_session.in_transaction() is False


@pytest.mark.parametrize(
    ("url", "exc", "error_kind", "message"),
    [
        (
            "https://example.org/resultats", ValueError("Aucun provider ne reconnaît cette URL : x"),
            "unsupported_provider", "Aucun fournisseur de chronométrage ne reconnaît cette adresse.",
        ),
        (
            "https://www.klikego.com/x", UnhandledUrlError("Forme d'adresse non gérée."),
            "unsupported_url", "Forme d'adresse non gérée.",
        ),
        (
            "https://www.klikego.com/x", MissingResultsError("Course introuvable."),
            "results_unavailable", "Course introuvable.",
        ),
        (
            "https://www.klikego.com/x", ValueError("too many values to unpack"),
            "scraper", "Erreur lors de la lecture des résultats chez le chronométreur.",
        ),
        (
            "https://www.klikego.com/x", json.JSONDecodeError("Expecting value", "<html>", 0),
            "results_unavailable", "Résultats introuvables ou indisponibles chez le chronométreur.",
        ),
    ],
)
def test_value_error_cause_is_told_apart(db_session, monkeypatch, url, exc, error_kind, message):
    def boom(*args, **kwargs):
        raise exc

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", boom)

    phases = list(import_service.iter_import_event(db_session, url, get_settings()))
    assert phases[-1] == {"phase": "error", "message": message, "error_kind": error_kind}

    with pytest.raises(DomainError) as raised:
        import_service.import_event(db_session, url, get_settings())
    assert (raised.value.status_code, raised.value.error_kind) == (422, error_kind)


@pytest.mark.parametrize(
    "url",
    [
        "https://fftri.t2area.com/autre",
        "https://chronoplace.fr/autre",
        "https://www.sportinnovation.fr/autre",
    ],
)
def test_scraper_url_shape_refusal_is_unsupported_url(db_session, url):
    """Sans bouchon : le refus de forme des scrapers, avant tout réseau."""
    phases = list(import_service.iter_import_event(db_session, url, get_settings()))

    assert phases[-1]["error_kind"] == "unsupported_url"


def test_bare_value_error_is_logged_with_its_traceback(db_session, monkeypatch, caplog):
    bug = ValueError("too many values to unpack")

    def boom(*args, **kwargs):
        raise bug

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", boom)

    with caplog.at_level("WARNING", logger=import_dispatch.__name__):
        list(import_service.iter_import_event(db_session, URL, _settings()))

    assert [r.exc_info[1] for r in caplog.records if r.exc_info] == [bug]


def test_a_partial_import_keeps_its_counter_and_stays_expired(db_session, patch_scraper):
    """The counters are written after the club verdict, and before the expiry (#1910)."""
    rows = [_result("1", "PREMIER"), _result("2", "SECOND")]
    rows[0].missed_heats = [("s", URL + "&heat=s")]
    patch_scraper(rows)

    course_id = import_service.import_event(db_session, URL, _settings())["courses"][0]["id"]

    db_session.expire_all()
    course = course_repository.get(db_session, course_id)
    assert (course.participation_count, course.scraped_at) == (2, course_repository.EXPIRED)


def test_a_source_switch_keeps_the_counter_of_the_course(db_session, patch_scraper):
    patch_scraper([_result("1", "PREMIER")])
    course_id = import_service.import_event(db_session, URL, _settings())["courses"][0]["id"]
    source = course_source_repository.add(
        db_session, course=course_repository.get(db_session, course_id), url=URL + "&heat=s", provider="klikego"
    )
    user_id = user_repository.create(db_session, email="admin@exemple.fr", display_name="Admin").id
    db_session.commit()
    patch_scraper([_result("1", "PREMIER"), _result("2", "SECOND")])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course_id, source_id=source.id, user_id=user_id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done", events[-1]
    db_session.expire_all()
    assert course_repository.get(db_session, course_id).participation_count == 2

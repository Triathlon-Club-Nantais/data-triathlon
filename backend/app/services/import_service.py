"""Orchestration de l'import d'une épreuve entière (#1186).

`import_event` (bloquant) et `iter_import_event` (générateur SSE) enchaînent le
cache TTL et le scrape (`import_dispatch`), le verrou d'URL (#1024), puis la
persistance (`import_persistence`) dans une transaction qu'ils commitent ou
annulent, avec reprise sur deadlock.
"""
import logging
from collections.abc import Iterator
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    DeferralFailedError,
    DomainError,
    ImportAlreadyRunningError,
    ImportDeferredError,
    ImportTooLargeError,
    InvalidUrlError,
    PersistenceError,
    ProviderNotSupportedError,
    ScraperError,
)
from app.core.time import utcnow
from app.repositories import course_repository, lock_repository
from app.services import import_dispatch, import_persistence, large_import
from app.services.deadlock import deadlock_retries
from app.services.scrape_marker import scraping

logger = logging.getLogger(__name__)


def import_event(
    db: Session, url: str, settings: Settings, force: bool = False, persist: bool = True,
    *, single_heat: bool = False, caller: large_import.Caller | None = None,
) -> dict:
    """Import complet (bloquant). Renvoie {imported, updated, skipped, reconciled, [cached]}.

    Contrat stable : `updated`, `reconciled` et `passive_sources` (et `cached` à
    sa valeur par défaut) sont présents sur **tous** les chemins de retour — cache
    TTL frais et « aucun résultat » compris — pour éviter à l'appelant un accès
    conditionnel. `passive_sources` reste hors du schéma public `ImportResult`,
    même parti pris que `reconciled` : le front consomme le SSE.

    force=True saute le cache TTL (`import_dispatch.cached_result`) **et** `cache_probe` (#810) :
    le fan-out (Klikego, Wiclax, RaceResult…) sauterait sinon en silence tout
    heat scrapé il y a moins de 30 j, malgré le rescrape explicitement demandé.
    persist=False traverse tout le chemin de persistance (scrape, add, finalize)
    puis annule la transaction (dry-run) : rien n'est écrit.
    """
    url = import_dispatch.validate_url(url)
    if caller:
        url, single_heat = large_import.web_target(url, single_heat=single_heat)

    if not force:
        cached = import_dispatch.cached_result(db, url, settings)
        if cached is not None:
            return {**cached, **import_dispatch.fanout_counters(None)}
        # Relâche la lecture du cache : le scrape peut durer des minutes (#1015).
        db.rollback()

    if caller and (stored := large_import.ensure_not_pending(db, url, single_heat=single_heat)):
        return {**import_dispatch.stored_result(db, stored), **import_dispatch.fanout_counters(None)}
    with scraping(url, single_heat=single_heat):
        try:
            return _scrape_and_persist(
                db, url, settings, force=force, persist=persist, single_heat=single_heat,
                max_participants=large_import.MAX_WEB_PARTICIPANTS if caller else None,
            )
        except ImportTooLargeError:
            large_import.defer(db, url, settings, single_heat=single_heat, caller=caller)


def _scrape_and_persist(
    db: Session, url: str, settings: Settings, *, force: bool, persist: bool, single_heat: bool,
    max_participants: int | None,
) -> dict:
    results, trace = import_dispatch.scrape_all(
        url, db, settings, single_heat=single_heat, use_cache_probe=not force,
        max_participants=max_participants,
    )
    if not results:
        return {
            "imported": 0, "updated": 0, "skipped": 0, "reconciled": 0,
            "passive_sources": [], "ambiguous_identities": [], "homonyms_created": [],
            "courses": import_dispatch.merge_cached_courses(db, [], trace),
            **import_dispatch.fanout_counters(trace),
        }

    try:
        for attempt in deadlock_retries(db, label=url):
            with attempt:
                cached = _lock_url_and_recheck_cache(db, url, settings, force=force)
                if cached is not None:
                    db.rollback()
                    return {**cached, **import_dispatch.fanout_counters(trace)}
                outcome = import_persistence.persist_results(db, url, results)
                if persist:
                    db.commit()
                else:
                    db.rollback()  # dry-run : traverser la persistance, ne rien écrire
    except DomainError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Rollback de l'import %s", url)
        raise PersistenceError() from None

    return {
        **outcome,
        "courses": import_dispatch.merge_cached_courses(db, outcome["courses"], trace),
        **import_dispatch.fanout_counters(trace),
    }


def _confirm_committed(db: Session, courses: list[dict], since: datetime) -> bool:
    """Distingue un rollback réel d'un accusé de `commit()` perdu (#704).

    Un `db.rollback()` après un `COMMIT` qui a abouti côté serveur est sans
    effet : les données restent écrites. Re-vérifier en base — plutôt que se
    fier à l'exception seule — sépare ce cas de celui d'un commit qui a
    vraiment échoué, où `scraped_at` n'a jamais bougé.
    """
    if not courses:
        return False
    for c in courses:
        course = course_repository.get(db, c["id"])
        if course is None or course.scraped_at is None or course.scraped_at < since:
            return False
    return True


def _lock_url_and_recheck_cache(
    db: Session, url: str, settings: Settings, *, force: bool
) -> dict | None:
    """Sérialise les imports d'une même URL, entre processus (#1024).

    Rien ne les sérialisait : un import public (SSE) et `rescrape-db` (GitHub
    Actions) pouvaient écrire la même épreuve en même temps, en doublons ou en
    phase `error`. Le verrou consultatif est pris au début de la transaction de
    persistance, puis le cache TTL est **relu sous le verrou** : l'import qui
    attendait voit le commit de celui qui le précédait, et rend son résultat au
    lieu de réécrire. `force=True` ne relit pas : il demande de réécrire.

    La clé est l'URL **soumise**, même pour un fan-out (Klikego, #156) : deux
    imports du même événement s'excluent, ce qui est le cas mesuré.
    """
    lock_repository.lock_import_url(db, url)
    if force:
        return None
    return import_dispatch.cached_result(db, url, settings)


def _done_without_scrape(result: dict) -> dict:
    return {
        "phase": "done", "total": result["skipped"], "reassignments": [],
        **result, **import_dispatch.fanout_counters(None),
    }


def iter_import_event(
    db: Session, url: str, settings: Settings, force: bool = False, persist: bool = True,
    *, single_heat: bool = False, caller: large_import.Caller | None = None,
) -> Iterator[dict]:
    """
    Générateur de progression pour le SSE. Émet des dicts de phase :
      {phase: scraping} → {phase: saving, progress, total, imported, updated, skipped}
      → {phase: done, …}   (ou {phase: error, message, error_kind})

    `error_kind` (#1367) range l'échec pour l'analytics, sans le texte du
    message, qui peut citer une URL ou un nom : `invalid_url`,
    `unsupported_provider`, `unsupported_url`, `results_unavailable`, `scraper`,
    `persistence`, `already_running` (#2000), `deferred` ou `deferral_failed` (#2001).

    `caller` (posé par les routes d'import, jamais par la CLI) confie au batch une
    épreuve trop grande pour le process web (`large_import`).

    La phase `done` porte un contrat stable — `imported`, `updated`, `skipped`,
    `reconciled`, `reassignments`, `passive_sources`, `total`, `courses` — sur
    **tous** les chemins, y
    compris les court-circuits (cache TTL frais, aucun résultat), pour que le
    consommateur SSE / batch n'ait aucun champ conditionnel à gérer. `courses`
    reste **vide** si aucun résultat n'a été scrapé (aucune `Course` touchée).

    force=True saute le cache TTL (`import_dispatch.cached_result`) **et** `cache_probe` (#810) :
    `rescrape-db` (`batch.run_batch` → ce générateur) attend d'un rescrape forcé
    qu'il retraite vraiment un heat fan-out scrapé il y a moins de 30 j, pas
    qu'il le saute en silence.
    persist=False traverse tout le chemin de persistance (scrape, add, finalize)
    puis annule la transaction (dry-run) : rien n'est écrit.
    """
    try:
        url = import_dispatch.validate_url(url)
    except InvalidUrlError as exc:
        yield {"phase": "error", "message": exc.message, "error_kind": exc.error_kind}
        return
    if caller:
        url, single_heat = large_import.web_target(url, single_heat=single_heat)

    if not force:
        cached = import_dispatch.cached_result(db, url, settings)
        if cached is not None:
            yield _done_without_scrape(cached)
            return
        # Relâche la lecture du cache : le scrape peut durer des minutes (#1015).
        db.rollback()

    try:
        if caller and (stored := large_import.ensure_not_pending(db, url, single_heat=single_heat)):
            yield _done_without_scrape(import_dispatch.stored_result(db, stored))
            return
        with scraping(url, single_heat=single_heat):
            try:
                yield from _iter_scrape_and_persist(
                    db, url, settings, force=force, persist=persist, single_heat=single_heat,
                    max_participants=large_import.MAX_WEB_PARTICIPANTS if caller else None,
                )
            except ImportTooLargeError:
                large_import.defer(db, url, settings, single_heat=single_heat, caller=caller)
    except (ImportAlreadyRunningError, ImportDeferredError, DeferralFailedError) as exc:
        yield {"phase": "error", "message": exc.message, "error_kind": exc.error_kind}


def _iter_scrape_and_persist(
    db: Session, url: str, settings: Settings, *, force: bool, persist: bool, single_heat: bool,
    max_participants: int | None,
) -> Iterator[dict]:
    yield {"phase": "scraping", "message": "Récupération des participants…"}
    try:
        # Un seul chemin, fan-out comme mono-heat : `yield from` relaie les
        # événements intermédiaires et récupère `(results, trace)` en fin de
        # générateur. L'ancienne branche mono-heat appelait `import_dispatch.scrape_all`
        # directement et laissait donc le flux **muet** pendant tout le scrape,
        # y compris sur un heat Klikego de 250 finishers (revue finale #698).
        results, trace = yield from import_dispatch.scrape_all_streaming(
            url, db, settings, single_heat=single_heat, use_cache_probe=not force,
            max_participants=max_participants,
        )
    except (ProviderNotSupportedError, ScraperError) as exc:
        yield {"phase": "error", "message": exc.message, "error_kind": exc.error_kind}
        return

    total = len(results)
    if total == 0:
        yield {
            "phase": "done",
            "imported": 0,
            "updated": 0,
            "skipped": 0,
            "reconciled": 0,
            "reassignments": [],
            "passive_sources": [],
            "ambiguous_identities": [], "homonyms_created": [],
            "total": 0,
            "courses": import_dispatch.merge_cached_courses(db, [], trace),
            **import_dispatch.fanout_counters(trace),
        }
        return

    attempt_started_at = utcnow()
    persisted = None
    committing = False
    try:
        for attempt in deadlock_retries(db, label=url):
            with attempt:
                persisted = None
                committing = False
                yield {"phase": "saving", "total": total, "imported": 0, "updated": 0, "skipped": 0, "progress": 0}
                cached = _lock_url_and_recheck_cache(db, url, settings, force=force)
                if cached is not None:
                    db.rollback()
                    yield {
                        "phase": "done", "total": cached["skipped"], "reassignments": [],
                        **cached, **import_dispatch.fanout_counters(trace),
                    }
                    return
                for done, persisted in import_persistence.persist_steps(db, url, results):
                    if done and (done % 20 == 0 or done == total):
                        yield {
                            "phase": "saving",
                            "total": total,
                            "imported": persisted.imported,
                            "updated": persisted.updated,
                            "skipped": persisted.skipped,
                            "progress": done,
                        }
                if persist:
                    # Avant le drapeau : une écriture restée en attente qui échoue ici
                    # ne doit pas passer pour un échec du `COMMIT`.
                    db.flush()
                    committing = True
                    db.commit()
                else:
                    db.rollback()  # dry-run : traverser la persistance, ne rien écrire
    except Exception as exc:
        db.rollback()
        confirmed = False
        # Seul un `COMMIT` peut avoir abouti sans accusé : avant lui, rien n'est
        # écrit, et `scraped_at` peut venir d'un import concurrent.
        if committing:
            try:
                confirmed = _confirm_committed(
                    db, persisted.courses_summary(), attempt_started_at
                )
            except Exception:
                # La re-vérification elle-même peut échouer (connexion vraiment
                # perdue, pas seulement un accusé égaré) : on ne laisse jamais
                # cette panne secondaire faire disparaître la phase `error` que
                # le flux SSE doit toujours émettre.
                logger.exception("Échec de la re-vérification post-commit pour %s", url)
        if not confirmed:
            logger.error("Rollback de l'import streaming %s", url, exc_info=exc)
            yield {
                "phase": "error",
                "message": exc.message if isinstance(exc, DomainError) else "Erreur lors de l'enregistrement des résultats.",
                "error_kind": "persistence",
            }
            return
        logger.warning(
            "Accusé de commit perdu mais écriture confirmée en base pour %s", url, exc_info=exc
        )

    yield {
        "phase": "done",
        "imported": persisted.imported,
        "updated": persisted.updated,
        "skipped": persisted.skipped,
        "reconciled": persisted.reconciled,
        "challenges": persisted.challenges,
        "reassignments": persisted.reassignments,
        "passive_sources": persisted.passive_sources,
        "ambiguous_identities": persisted.ambiguous_identities,
        "homonyms_created": persisted.homonyms_created,
        "total": total,
        "courses": import_dispatch.merge_cached_courses(db, persisted.courses_summary(), trace),
        **import_dispatch.fanout_counters(trace),
    }

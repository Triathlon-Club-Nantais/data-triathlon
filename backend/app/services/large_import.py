"""Les imports trop gros pour le process web partent sur le batch (#2001).

Le serveur web a 0,15 CPU : un import y coûte, par participant Klikego, une page
de détail à lire et à analyser. Au-delà du seuil, l'épreuve est confiée au
workflow de batch (`rescrape-db --urls-from -`), seul à pouvoir la lire.
"""
import logging
import threading
import time
from datetime import datetime
from typing import NoReturn

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import DeferralFailedError, DomainError, ImportDeferredError
from app.core.time import utcnow
from app.repositories import course_repository
from app.scrapers import registry
from app.services import batch_runs

logger = logging.getLogger(__name__)

#: Participants cumulés de l'événement. Mesure du 25/12/2026 (#2001) : 12 à 32 ms de
#: CPU par participant sur un poste de développement (page de détail de 12 à 40 Ko),
#: soit environ 1,5 à 3,5 minutes à 0,15 CPU pour 1000. La mémoire n'est pas la limite
#: d'un import seul (228 Mo au pic pour 6000).
MAX_WEB_PARTICIPANTS = 1000

#: Une nouvelle soumission avant ce délai ne relance rien, sauf si le batch a écrit.
_PENDING_SECONDS = 30 * 60
#: Deux lancements plus rapprochés se croiseraient : la plateforme ne montre pas
#: aussitôt le premier à `ensure_idle`, et n'en garde qu'un en attente.
_SPACING_SECONDS = 60
#: Plafond par 24 h, tous visiteurs confondus : un anonyme ne doit pas tenir le
#: verrou des batches.
# shortcut: en mémoire, un redémarrage remet le compte et les attentes à zéro ;
# à persister si les redémarrages laissent le plafond fuir.
MAX_DAILY_DISPATCHES = 10
_DAY_SECONDS = 24 * 60 * 60
_dispatched: dict[tuple[str, str | None], tuple[float, datetime]] = {}
_launches: list[float] = []
_lock = threading.Lock()


def web_url(url: str, *, single_heat: bool) -> str:
    """L'adresse qu'un import du web lit, met en cache et transmet au batch.

    Chez Klikego, reconstruite depuis l'événement (et le heat) : la query saisie
    peut porter un nom recherché, et les courses sont rangées sous la forme canonique.
    """
    provider = registry.get_provider(url)
    if not isinstance(provider, registry.KlikegoProvider):
        return url
    return provider.canonical_url(url, single_heat=single_heat)


def _key(provider, url: str, *, single_heat: bool) -> tuple[str, str | None]:
    """L'identifiant d'événement, jamais le slug : il vient de l'appelant."""
    event_id, heat = provider.platform_identity(url)
    return event_id, (heat or None) if single_heat else None


def ensure_not_pending(db: Session, url: str, *, single_heat: bool) -> None:
    """Lève si cette épreuve est chez le batch et n'est pas encore en base."""
    provider = registry.get_provider(url)
    if not isinstance(provider, registry.KlikegoProvider):
        return
    event, heat = _key(provider, url, single_heat=single_heat)
    for key in ((event, None), (event, heat)):
        launched, since = _dispatched.get(key, (float("-inf"), None))
        if time.monotonic() - launched < _PENDING_SECONDS:
            written = course_repository.has_scrape_since(db, url, since)
            db.rollback()  # le scrape qui suit dure : pas de transaction ouverte (#1015)
            if not written:
                raise ImportDeferredError()


def defer(url: str, settings: Settings, *, single_heat: bool) -> NoReturn:
    """Lance l'import sur le batch. Lève toujours : `ImportDeferredError` s'il est parti,
    `DeferralFailedError` sinon."""
    provider = registry.get_provider(url)
    heat_only = single_heat and provider.targets_single_heat(url)
    too_large = "Cette épreuve compte trop de participants pour être importée immédiatement"
    try:
        # Le workflow lit une URL par ligne : un blanc en ajouterait une seconde.
        if any(char.isspace() for char in url):
            raise DeferralFailedError(f"{too_large}, et son adresse contient des espaces.")
        with _lock:
            now = time.monotonic()
            recent = [launched for launched in _launches if now - launched < _DAY_SECONDS]
            if len(recent) >= MAX_DAILY_DISPATCHES:
                raise DeferralFailedError(
                    f"{too_large}, et la limite quotidienne de ces imports est atteinte. "
                    "Réessayez demain ou demandez à un administrateur du club de l'ajouter."
                )
            if recent and now - recent[-1] < _SPACING_SECONDS:
                raise batch_runs.BatchAlreadyRunningError()
            # La plateforme ne garde qu'un lancement en attente : un second l'annulerait en silence.
            batch_runs.ensure_idle(settings)
            since = utcnow()
            batch_runs.dispatch_batch(
                settings, mode="urls", urls=[url], single_heat=heat_only,
                correlation_prefix=batch_runs.VISITOR_PREFIX,
            )
            _launches[:] = [*recent, now]
            _dispatched[_key(provider, url, single_heat=heat_only)] = (now, since)
    except batch_runs.BatchNotConfiguredError:
        logger.warning("Large import refused, batch dispatch not configured: %s", url)
        raise DeferralFailedError(
            f"{too_large}. Demandez à un administrateur du club de l'ajouter."
        ) from None
    except batch_runs.BatchAlreadyRunningError:
        raise DeferralFailedError(
            f"{too_large}, et un autre traitement est en cours. Soumettez-la à nouveau dans une heure."
        ) from None
    except DeferralFailedError:
        raise
    except DomainError as exc:
        logger.error("Large import dispatch failed for %s: %s", url, exc.message)
        raise DeferralFailedError(
            f"{too_large}, et son import différé n'a pas pu être lancé. Réessayez plus tard."
        ) from exc
    logger.info("Large import dispatched to the batch workflow: %s", url)
    raise ImportDeferredError()

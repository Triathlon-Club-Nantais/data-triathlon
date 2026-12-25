"""Les imports trop gros pour le process web partent sur le batch (#2001).

Le serveur web a 0,15 CPU : un import y coûte, par participant Klikego, une page
de détail à lire et à analyser. Au-delà du seuil, l'épreuve est confiée au
workflow de batch (`rescrape-db --urls-from -`), seul à pouvoir la lire.
"""
import logging
import time
from typing import NoReturn

from app.core.config import Settings
from app.core.exceptions import DeferralFailedError, DomainError, ImportDeferredError
from app.scrapers import registry
from app.services import batch_runs
from app.services.scrape_marker import event_key

logger = logging.getLogger(__name__)

#: Participants cumulés de l'événement. Mesure du 25/12/2026 (#2001) : 12 à 32 ms de
#: CPU par participant sur un poste de développement (page de détail de 12 à 40 Ko),
#: soit environ 1,5 à 3,5 minutes à 0,15 CPU pour 1000. La mémoire n'est pas la limite
#: d'un import seul (228 Mo au pic pour 6000).
MAX_WEB_PARTICIPANTS = 1000

#: Une nouvelle soumission avant ce délai ne relance rien. En mémoire : après un
#: redémarrage, `ensure_idle` refuse encore tant que le batch tourne.
_PENDING_SECONDS = 30 * 60
_dispatched: dict[tuple[str, str | None], float] = {}


def ensure_not_pending(url: str, *, single_heat: bool) -> None:
    """Lève si cette épreuve a déjà été confiée au batch : rien à relire chez le chronométreur."""
    event, heat = event_key(url, single_heat)
    for key in ((event, None), (event, heat)):
        if time.monotonic() - _dispatched.get(key, float("-inf")) < _PENDING_SECONDS:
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
        # La plateforme ne garde qu'un lancement en attente : un second l'annulerait en silence.
        batch_runs.ensure_idle(settings)
        batch_runs.dispatch_batch(settings, mode="urls", urls=[url], single_heat=heat_only)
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
    _dispatched[event_key(url, heat_only)] = time.monotonic()
    logger.info("Large import dispatched to the batch workflow: %s", url)
    raise ImportDeferredError()

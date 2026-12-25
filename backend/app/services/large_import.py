"""Les imports trop gros pour le process web partent sur le batch (#2001).

Le serveur web a 0,15 CPU : un import y coûte, par participant Klikego, une page
de détail à lire et à analyser. Au-delà du seuil, l'épreuve est confiée au
workflow de batch (`rescrape-db --urls-from -`), seul à pouvoir la lire.
"""
import logging
import re
import threading
import time
from typing import NamedTuple, NoReturn

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    DeferralFailedError,
    DomainError,
    ImportDeferredError,
    ImportUpdatingError,
)
from app.models.course import Course
from app.repositories import course_repository
from app.scrapers import registry
from app.services import batch_runs

logger = logging.getLogger(__name__)

#: Participants cumulés de l'événement. Mesure du 25/12/2026 (#2001) : 12 à 32 ms de
#: CPU par participant sur un poste de développement (page de détail de 12 à 40 Ko),
#: soit environ 1,5 à 3,5 minutes à 0,15 CPU pour 1000. La mémoire n'est pas la limite
#: d'un import seul (228 Mo au pic pour 6000).
MAX_WEB_PARTICIPANTS = 1000

#: Tant que rien n'est en base, une nouvelle soumission avant ce délai ne relance rien.
_PENDING_SECONDS = 30 * 60
#: Une épreuve déjà en base est rendue telle quelle avant ce délai : le jour de la course,
#: le cache de 10 minutes relancerait sinon un batch à chaque soumission.
_UPDATE_SPACING_SECONDS = 60 * 60
#: Deux lancements plus rapprochés se croiseraient : la plateforme ne montre pas
#: aussitôt le premier à `ensure_idle`, et n'en garde qu'un en attente.
_SPACING_SECONDS = 60
#: Plafonds de lancements par 24 h glissantes : un anonyme ne doit pas tenir le verrou
#: des batches. Le total du site compte tous les lancements, les deux publics confondus,
#: et le refus tombe plus tôt pour un visiteur que pour un adhérent.
# shortcut: en mémoire, un redémarrage remet le compte et les attentes à zéro ;
# à persister si les redémarrages laissent le plafond fuir.
VISITOR_DAILY_DISPATCHES = 2
MEMBER_DAILY_DISPATCHES = 5
VISITOR_SITE_DAILY_DISPATCHES = 10
MEMBER_SITE_DAILY_DISPATCHES = 25
_DAY_SECONDS = 24 * 60 * 60
_dispatched: dict[tuple[str, str | None], float] = {}
_launches: list[tuple[float, str]] = []
_lock = threading.Lock()


class Caller(NamedTuple):
    """Qui demande un import, pour son quota : le compte d'un adhérent, sinon l'adresse IP."""

    key: str
    member: bool = False
    signed_in: bool = False


def _quota_refusal(caller: Caller, recent: list[tuple[float, str]]) -> str | None:
    """La limite que ce demandeur a atteinte, ou `None`."""
    site = MEMBER_SITE_DAILY_DISPATCHES if caller.member else VISITOR_SITE_DAILY_DISPATCHES
    own = MEMBER_DAILY_DISPATCHES if caller.member else VISITOR_DAILY_DISPATCHES
    if len(recent) >= site:
        reached = f"la limite du site ({site} de ces imports par 24 heures) est atteinte"
    elif sum(key == caller.key for _, key in recent) >= own:
        scope = "votre compte" if caller.member else "votre connexion internet"
        reached = f"la limite de {own} de ces imports par 24 heures pour {scope} est atteinte"
    else:
        return None
    # Se connecter n'aide qu'un anonyme, et tant qu'un adhérent peut encore lancer.
    login = not caller.signed_in and len(recent) < MEMBER_SITE_DAILY_DISPATCHES
    return (
        f"{reached}. " + ("Connectez-vous avec votre compte adhérent, réessayez" if login else "Réessayez")
        + " demain ou demandez à un administrateur du club de l'ajouter."
    )


def web_target(url: str, *, single_heat: bool) -> tuple[str, bool]:
    """L'adresse et la portée qu'un import du web lit, met en cache et transmet au batch.

    Chez Klikego, reconstruite depuis l'événement (et le heat) : la query saisie
    peut porter un nom recherché, et les courses sont rangées sous la forme canonique.
    Sans heat dans l'adresse, c'est l'événement qui est importé.
    """
    provider = registry.get_provider(url)
    if not isinstance(provider, registry.KlikegoProvider):
        return url, single_heat
    url = provider.canonical_url(url, single_heat=single_heat)
    return url, single_heat and provider.targets_single_heat(url)


def _key(provider, url: str, *, single_heat: bool) -> tuple[str, str | None]:
    """L'identifiant d'événement, jamais le slug : il vient de l'appelant."""
    event_id, heat = provider.platform_identity(url)
    return event_id, (heat or None) if single_heat else None


def ensure_not_pending(db: Session, url: str, *, single_heat: bool) -> list[Course] | None:
    """Pour une épreuve confiée récemment au batch : ses courses en base, à rendre sans
    relancer. Lève s'il n'y en a pas encore et que le lancement est en attente."""
    provider = registry.get_provider(url)
    if not isinstance(provider, registry.KlikegoProvider):
        return None
    event, heat = _key(provider, url, single_heat=single_heat)
    age = min(
        time.monotonic() - _dispatched.get(key, float("-inf"))
        for key in ((event, None), (event, heat))
    )
    if age >= _UPDATE_SPACING_SECONDS:
        return None
    if stored := course_repository.list_by_event_url(db, url):
        return stored
    db.rollback()  # le scrape qui suit dure : pas de transaction ouverte (#1015)
    if age < _PENDING_SECONDS:
        raise ImportDeferredError()
    return None


def defer(
    db: Session, url: str, settings: Settings, *, single_heat: bool, caller: Caller,
) -> NoReturn:
    """Lance l'import sur le batch. Lève toujours : `ImportDeferredError` s'il est parti
    (`ImportUpdatingError` si l'épreuve est déjà en base), `DeferralFailedError` sinon."""
    provider = registry.get_provider(url)
    too_large = "Cette épreuve compte trop de participants pour être importée immédiatement"
    try:
        # L'adresse part dans le journal public du workflow : pas de texte libre, et pas
        # de blanc, qui ajouterait une seconde URL.
        if not re.fullmatch(r"[A-Za-z0-9._/:?=-]+", url):
            raise DeferralFailedError(
                f"{too_large}, et son adresse contient des caractères inattendus. "
                "Demandez à un administrateur du club de l'ajouter."
            )
        with _lock:
            now = time.monotonic()
            recent = [(at, key) for at, key in _launches if now - at < _DAY_SECONDS]
            if refusal := _quota_refusal(caller, recent):
                raise DeferralFailedError(f"{too_large}, et {refusal}")
            if recent and now - recent[-1][0] < _SPACING_SECONDS:
                raise batch_runs.BatchAlreadyRunningError()
            # La plateforme ne garde qu'un lancement en attente : un second l'annulerait en silence.
            batch_runs.ensure_idle(settings)
            batch_runs.dispatch_batch(
                settings, mode="urls", urls=[url], single_heat=single_heat,
                correlation_prefix=batch_runs.VISITOR_PREFIX,
            )
            _launches[:] = [*recent, (now, caller.key)]
            _dispatched[_key(provider, url, single_heat=single_heat)] = now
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
    if course_repository.list_by_event_url(db, url):
        raise ImportUpdatingError()
    raise ImportDeferredError()

"""PostHog analytics client — initialisation unique, instance partagée.

Usage dans les routes :
    from app.core.analytics import posthog_client, capture_event

    # Capture simple (utilisateur authentifié)
    capture_event("batch_launched", distinct_id=str(user.id), properties={"mode": mode})

    # Capture anonyme (visiteur non connecté)
    capture_event("feedback_submitted", distinct_id="anonymous", properties={...})

L'instance ``posthog_client`` peut être ``None`` si la clé n'est pas configurée.
Toutes les fonctions ci-dessous vérifient cette condition avant d'agir.
"""
import atexit
import logging
from contextvars import ContextVar
from typing import TYPE_CHECKING

from starlette.requests import ClientDisconnect, Request
from starlette.types import ASGIApp, Receive, Scope, Send

if TYPE_CHECKING:
    from posthog import Posthog

logger = logging.getLogger(__name__)

#: Instance partagée — ``None`` jusqu'à l'appel de ``init_posthog()``.
posthog_client: "Posthog | None" = None

#: `distinct_id` des événements émis sans utilisateur authentifié. Volontairement
#: partagé entre tous les visiteurs anonymes : ces événements n'ont pas de
#: granularité par personne à préserver (feedback anonyme, scrape système), et
#: PostHog fusionnerait de toute façon toute paire d'ids anonymes qui s'identifie
#: plus tard sur le même utilisateur. Un seul littéral évite qu'un futur site
#: d'appel en invente un second et fragmente les métriques agrégées.
ANONYMOUS_DISTINCT_ID = "anonymous"

#: Cookie technique posé par le front (`frontend/lib/analytics-consent.ts`) : le
#: choix du navigateur sur la mesure détaillée (#1359). Seul `granted` vaut accord.
ANALYTICS_CONSENT_COOKIE = "tcn_analytics_consent"

# Faux hors requête (tâche de fond, CLI) : aucun accord n'y est connu.
_consent_granted: ContextVar[bool] = ContextVar("analytics_consent_granted", default=False)


def has_consent(request: Request) -> bool:
    return request.cookies.get(ANALYTICS_CONSENT_COOKIE) == "granted"


class AnalyticsConsentMiddleware:
    """Lit le choix du navigateur une fois par requête, pour que `capture_event`
    et `set_person_properties` le respectent sans que chaque route s'en charge."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = _consent_granted.set(has_consent(Request(scope)))
        try:
            await self.app(scope, receive, send)
        finally:
            _consent_granted.reset(token)


def _capture_exception(exc: Exception) -> None:
    """Type et pile seulement (#1932) : un message recopie ses valeurs (SQLAlchemy
    y met les paramètres de la requête), et les causes chaînées aussi."""
    if posthog_client is None:
        return
    try:
        kind = type(exc)
        bare = type(kind.__name__, (Exception,), {"__module__": kind.__module__})()
        posthog_client.capture_exception(
            bare.with_traceback(exc.__traceback__),
            distinct_id=ANONYMOUS_DISTINCT_ID,
            properties={"$process_person_profile": False},
        )
    except Exception:
        logger.exception("PostHog exception capture failed")


class ErrorTrackingMiddleware:
    """Signale l'exception qu'aucun handler n'a traitée, puis la relance : la
    réponse 500 reste celle de Starlette. L'autocapture du SDK ne la voit pas."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await self.app(scope, receive, send)
        except ClientDisconnect:  # le navigateur est parti : pas une panne
            raise
        except Exception as exc:
            _capture_exception(exc)
            raise


def init_posthog(token: str, host: str, debug: bool = False) -> None:
    """Initialise le client PostHog. Appelé dans le lifespan FastAPI.

    Un token vide signifie « pas de PostHog » : la fonction retourne sans
    rien faire. En mode debug (développement), un avertissement nomme ce
    qui manque plutôt que de rater les captures en silence.
    """
    global posthog_client

    if not token:
        if debug:
            logger.warning(
                "PostHog is disabled: POSTHOG_PROJECT_TOKEN is not set, events will "
                "be silently dropped. This warning stops once the variable is set."
            )
        return

    # Décision explicite : l'autocapture des exceptions est activée pour ce qui
    # échappe hors requête (hooks `sys` et `threading`). Elle envoie trace et
    # message au cloud EU : risque résiduel d'un message portant une donnée.
    # Les requêtes passent par `ErrorTrackingMiddleware`, sans message (#1932).
    # `project_api_key` et non `api_key` : le SDK nomme ainsi le **paramètre**
    # du constructeur, alors qu'il expose la valeur sous l'attribut `api_key` —
    # asymétrie qui a coûté un démarrage en production (`TypeError` dans le
    # lifespan, application startup failed). Un test tient désormais ce nom.
    from posthog import Posthog  # 60 ms no instance without a token has to pay (#2132)

    posthog_client = Posthog(
        project_api_key=token,
        host=host,
        enable_exception_autocapture=True,
        capture_exception_code_variables=False,
        debug=debug,
    )
    atexit.register(posthog_client.shutdown)
    logger.info("PostHog analytics initialised (host: %s)", host)


def shutdown_posthog() -> None:
    """Vide la file d'attente au shutdown du serveur."""
    if posthog_client is not None:
        posthog_client.shutdown()


def capture_event(
    event: str,
    *,
    distinct_id: str,
    properties: dict | None = None,
    consent: bool | None = None,
) -> None:
    """Capture un événement si le client est initialisé.

    Sans accord du navigateur, l'événement part sous `ANONYMOUS_DISTINCT_ID`,
    quel que soit le `distinct_id` demandé (#1359). `consent` ne se passe que
    depuis un thread hors requête, avec l'accord lu dans celle-ci.
    Ne lève jamais : un échec PostHog ne doit pas casser la réponse HTTP.
    """
    if posthog_client is None:
        return
    if not (_consent_granted.get() if consent is None else consent):
        distinct_id = ANONYMOUS_DISTINCT_ID
    if distinct_id == ANONYMOUS_DISTINCT_ID:
        # Sans quoi PostHog cumule tous les anonymes en une seule personne (#1865).
        properties = {**(properties or {}), "$process_person_profile": False}
    try:
        posthog_client.capture(
            distinct_id=distinct_id,
            event=event,
            properties=properties or {},
        )
    except Exception:
        logger.exception("PostHog capture failed for event %r", event)


def set_person_properties(distinct_id: str, properties: dict) -> None:
    """Envoie des propriétés de personne (sans PII dans les événements).

    Utiliser pour associer des métadonnées non-PII à un utilisateur. Sans
    accord du navigateur, rien ne part : pas de fiche personne (#1359).
    """
    if posthog_client is None or not _consent_granted.get():
        return
    try:
        posthog_client.set(distinct_id=distinct_id, properties=properties)
    except Exception:
        logger.exception("PostHog set failed for distinct_id %r", distinct_id)

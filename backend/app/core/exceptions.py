"""
Exceptions domaine et handlers FastAPI associés.

Les services lèvent ces exceptions métier ; les handlers les convertissent en
réponses HTTP JSON cohérentes. Les routers n'ont plus à manipuler `HTTPException`
pour les cas métier.
"""
import logging

import psycopg.errors
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

logger = logging.getLogger(__name__)


class DomainError(Exception):
    """Base de toutes les erreurs métier."""

    status_code: int = 400
    message: str = "Erreur"
    #: Discriminant lisible par machine, sérialisé en `code` quand il est posé :
    #: deux refus au même statut que le front doit traiter différemment (#877).
    code: str | None = None
    #: Cause d'un import raté, publiée en `error_kind` à l'analytics (#1367).
    error_kind: str = "unexpected"

    def __init__(
        self, message: str | None = None, *, headers: dict[str, str] | None = None, extra: dict | None = None
    ):
        if message:
            self.message = message
        # Champs additifs du corps de réponse, pour un front qui doit agir sur
        # le refus (la fiche en conflit d'un renommage, #908).
        self.extra = extra or {}
        # Une erreur peut devoir porter des en-têtes de réponse : le 401 de
        # `/auth/me` doit rester `no-store`, et il sort d'ici, pas du endpoint —
        # donc hors de portée de la dépendance de router qui les pose (#114).
        self.headers = headers or {}
        super().__init__(self.message)


class InvalidUrlError(DomainError):
    status_code = 400
    message = "URL invalide"
    error_kind = "invalid_url"


class ProviderNotSupportedError(DomainError):
    status_code = 422
    message = "Fournisseur de chronométrage non supporté"
    error_kind = "unsupported_provider"


class ScraperError(DomainError):
    status_code = 422
    message = "Erreur lors du scraping"
    error_kind = "scraper"


class PersistenceError(ScraperError):
    """Les résultats ont été lus mais pas enregistrés."""

    message = "Erreur lors de l'enregistrement des résultats."
    error_kind = "persistence"


class UnsupportedUrlError(ScraperError):
    message = "Cette forme d'adresse n'est pas prise en charge."
    error_kind = "unsupported_url"


class ResultsUnavailableError(ScraperError):
    message = "Résultats introuvables ou indisponibles chez le chronométreur."
    error_kind = "results_unavailable"


class ImportAlreadyRunningError(DomainError):
    """L'épreuve est déjà en cours de scrape dans ce process (#2000)."""

    status_code = 409
    message = "Un import de cette épreuve est déjà en cours. Réessayez dans quelques minutes."
    error_kind = "already_running"


class ImportTooLargeError(DomainError):
    """Signal interne : l'épreuve dépasse ce que le process web importe (#2001)."""


class ImportDeferredError(DomainError):
    """L'épreuve est confiée à un traitement séparé (#2001)."""

    status_code = 409
    message = (
        "Cette épreuve compte beaucoup de participants : son import est lancé à part. "
        "Elle apparaîtra dans la page Résultats, à la saison de sa date, inutile de la soumettre à nouveau."
    )
    error_kind = "deferred"


class ImportUpdatingError(ImportDeferredError):
    """L'épreuve est déjà en base, et sa mise à jour est confiée à ce traitement."""

    message = "Sa mise à jour est en cours, les résultats actuels restent consultables."
    error_kind = "updating"


class DeferralFailedError(DomainError):
    """Épreuve trop grande pour le process web, et le traitement séparé n'a pas pu partir."""

    status_code = 503
    error_kind = "deferral_failed"


class BlockedTargetError(DomainError):
    """Destination réseau refusée par le garde de `core/http` (SSRF, #101).

    Ne dérive **pas** de `ValueError` : `import_dispatch.scrape_all` attrape
    `ValueError` pour dire « fournisseur, URL ou résultats non exploitables », et
    une destination refusée s'y afficherait comme tel. Elle tombe donc
    dans le `except Exception` qui suit, et ressort en `ScraperError` avec sa
    cause — visible dans le détail des épreuves en erreur des bilans CLI.
    """

    status_code = 422
    message = "Destination réseau refusée"


class AuthUnavailableError(DomainError):
    """L'authentification n'est pas configurée sur cette installation (#114).

    503 et non 500 : ce n'est pas une panne, c'est une absence de configuration
    — un déploiement sans secrets OAuth est un état légitime, où le site public
    reste intégralement fonctionnel (FR-036).
    """

    status_code = 503
    message = "L'authentification n'est pas configurée sur ce site."


class InvalidCspReportError(DomainError):
    status_code = 400
    message = "Rapport CSP illisible."


class CspReportTooLargeError(DomainError):
    status_code = 413
    message = "Rapport CSP trop volumineux."


class TooManyRequestsError(DomainError):
    """Limitation de débit dépassée (#267, FR-011)."""

    status_code = 429
    message = "Trop de signalements envoyés récemment, réessayez plus tard."


class NotFoundError(DomainError):
    status_code = 404
    message = "Ressource introuvable"


class DuplicateError(DomainError):
    status_code = 409
    message = "Cette ressource existe déjà"


class LastClubLabelError(DomainError):
    """Retrait du dernier libellé reconnu comme libellé du club (#95).

    409 et non 400 : la demande est bien formée, c'est l'état de la ressource
    qui s'y oppose. Sans aucun libellé, plus rien n'est compté comme résultat du
    club et tous les compteurs du club tombent à zéro — sans erreur, sans trace,
    et en ressemblant à un tableau de bord légitimement vide.
    """

    status_code = 409
    message = (
        "Au moins un libellé de club doit rester : sans lui, aucun résultat "
        "ne serait compté comme résultat du club."
    )


class LastClearClubLabelError(DomainError):
    """Bascule en ambigu du dernier libellé de club non ambigu (#1206).

    Même raison que `LastClubLabelError` : plus aucun libellé ne ferait compter
    un résultat par lui seul, et les compteurs du club s'effondreraient sans erreur.
    """

    status_code = 409
    message = (
        "Au moins un libellé de club doit rester non ambigu : sans lui, aucun "
        "résultat ne compterait pour le club par son seul libellé."
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Branche les handlers d'exceptions domaine sur l'application FastAPI."""

    @app.exception_handler(DomainError)
    async def _domain_error(request: Request, exc: DomainError):
        content = {**exc.extra, "detail": exc.message}
        if exc.code:
            content["code"] = exc.code
        return JSONResponse(
            status_code=exc.status_code,
            content=content,
            headers=exc.headers or None,
        )

    @app.exception_handler(OperationalError)
    async def _lock_conflict(request: Request, exc: OperationalError):
        """Deux écritures se croisent (#2000) : un interblocage ou une attente
        expirée s'annule sans rien écrire, et se réessaie. Tout le reste reste un 500."""
        if not isinstance(exc.orig, (psycopg.errors.DeadlockDetected, psycopg.errors.LockNotAvailable)):
            raise exc
        logger.warning("Lock conflict on %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=409,
            # `code` : des écrans donnent un autre sens à un 409 métier.
            content={
                "detail": "Une autre opération est en cours sur ces données. Réessayez dans un instant.",
                "code": "lock_conflict",
            },
        )

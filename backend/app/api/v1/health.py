"""Endpoints d'infra : santé de l'API/base, et version du backend."""
import logging

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.database import get_db, ping
from app.version import app_version

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Renvoie l'état de l'API et de la base de données.

    Base injoignable → 503, pas 200 : le keep-warm et toute supervision ne
    lisent que le statut HTTP, et sans base aucune page de lecture ne répond
    (#1070).
    """
    try:
        ping(db)
    except Exception as exc:
        logger.warning("Health check DB échoué : %s", exc)
        return JSONResponse(status_code=503, content={"status": "degraded", "database": False})

    return {"status": "ok", "database": True}


@router.get("/version")
def version(response: Response) -> dict:
    """Version du backend en cours d'exécution (#134).

    Utilisé par le front pour afficher un footer et détecter les mismatches
    front/back (rollback partiel, redéploiement dissocié). Volontairement
    non authentifié : la donnée n'est pas sensible et un utilisateur qui
    remonte un bug doit pouvoir la voir sans être connecté.
    """
    # Ne change qu'au déploiement : le pied de page la redemandait à chaque chargement (#2011).
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"version": app_version()}

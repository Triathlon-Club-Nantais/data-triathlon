"""
Configuration du logging applicatif.

Appeler `setup_logging()` une fois au démarrage — c'est le rôle du point d'entrée
du process (API web, CLI), jamais celui d'un module importé. Chaque module obtient
ensuite son logger via `logging.getLogger(__name__)`.

Le flux de sortie est paramétrable : l'API web garde stdout (agrégé par Render),
tandis que la CLI doit impérativement router ses logs sur **stderr** — stdout y est
réservé au rapport et à la ligne `--json`, qui doivent rester parsables (`| jq`).
"""
import logging
import re
import sys
from dataclasses import dataclass
from typing import TextIO

from app.core.config import get_settings


@dataclass
class _State:
    """Garde-fou d'idempotence de `setup_logging`.

    Parti pris : l'état d'un module tient dans un objet nommé plutôt que dans
    un scalaire réaffecté par `global`. Ici, la
    seule lecture du drapeau **précède** son écriture dans la même fonction,
    motif qu'aucune analyse intra-procédurale ne relie — CodeQL tenait
    l'écriture pour inutilisée (`py/unused-global-variable`) alors qu'elle est
    tout le mécanisme.
    """

    configured: bool = False


_state = _State()


#: Le `DETAIL` de PostgreSQL recopie les valeurs de la ligne refusée, noms
#: compris. Celui d'un interblocage (`Process … waits for`) n'en porte pas.
_ROW_DETAIL = re.compile(r"^DETAIL:(?!\s*Process ).*$", re.MULTILINE)


class _RedactingFormatter(logging.Formatter):
    def formatException(self, ei) -> str:  # noqa: N802, nom imposé par logging
        return _ROW_DETAIL.sub("DETAIL: [masqué]", super().formatException(ei))


def setup_logging(stream: TextIO | None = None) -> None:
    """Configure le root logger selon les réglages (niveau, format).

    `stream` : flux de sortie des logs (défaut `sys.stdout`, comportement
    historique de l'API web). La CLI passe `sys.stderr` — cf. `app/cli/__init__.py`.
    """
    if _state.configured:
        return

    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    if settings.log_json:
        fmt = (
            '{"time":"%(asctime)s","level":"%(levelname)s",'
            '"logger":"%(name)s","message":"%(message)s"}'
        )
    else:
        fmt = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
    handler.setFormatter(_RedactingFormatter(fmt))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    _state.configured = True

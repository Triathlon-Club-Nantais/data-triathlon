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
#: compris. Celui d'un interblocage (`Process … waits for`) n'en porte pas. Une valeur
#: peut contenir des retours à la ligne : masqué jusqu'à ce qui suit le bloc.
_ROW_DETAIL = re.compile(
    r"^DETAIL:(?!\s*Process ).*?(?=\n(?:HINT:|CONTEXT:|\[SQL:|\(Background|Traceback |\s*\n)|\Z)",
    re.MULTILINE | re.DOTALL,
)


def redact(text: str) -> str:
    """Texte d'une erreur SQL sans la ligne que PostgreSQL y recopie."""
    return _ROW_DETAIL.sub("DETAIL: [masqué]", text)


class _RedactingFormatter(logging.Formatter):
    """Passe la sortie entière (message et trace) par `redact` ; `inner` garde le format d'un autre."""

    def __init__(self, fmt: str | None = None, inner: logging.Formatter | None = None) -> None:
        super().__init__(fmt)
        self._inner = inner

    def format(self, record: logging.LogRecord) -> str:
        return redact(self._inner.format(record) if self._inner else super().format(record))


def _drop_query_string(record: logging.LogRecord) -> bool:
    """La query d'un appel porte les noms cherchés : le journal d'accès garde le chemin seul."""
    args = record.args
    # La forme d'uvicorn : (client, méthode, chemin avec query, version HTTP, statut).
    if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
        record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
    return True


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

    # Uvicorn a son propre handler et ne propage pas : une erreur 500 y passe seule.
    for uvicorn_handler in logging.getLogger("uvicorn").handlers:
        uvicorn_handler.setFormatter(_RedactingFormatter(inner=uvicorn_handler.formatter))
    logging.getLogger("uvicorn.access").addFilter(_drop_query_string)

    _state.configured = True

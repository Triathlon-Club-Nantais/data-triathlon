"""Épreuves en cours de scrape dans ce process (#2000).

Le verrou d'URL (#1024) se prend à la persistance, après le scrape : il évite la
double écriture, pas le double scrape. Le marqueur vit en mémoire, exprès : il
disparaît avec le process, donc ne reste jamais posé après un plantage. Il ne
voit ni la CLI de batch ni un second worker, que le verrou d'URL couvre toujours.
"""
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.exceptions import ImportAlreadyRunningError
from app.services.sheet_source import normalize_url

_running: set[str] = set()
_guard = threading.Lock()


def _event_key(url: str) -> str:
    """Ni le fragment ni la recherche (`search=`) ne changent l'épreuve scrapée."""
    parts = urlsplit(normalize_url(url))
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "search"]
    return urlunsplit(parts._replace(query=urlencode(query)))


@contextmanager
def scraping(url: str) -> Iterator[None]:
    """Marque l'épreuve le temps de l'import, scrape et écriture compris : avant le
    `commit`, le cache TTL ne retiendrait pas une seconde soumission."""
    key = _event_key(url)
    with _guard:
        if key in _running:
            raise ImportAlreadyRunningError()
        _running.add(key)
    try:
        yield
    finally:
        with _guard:
            _running.discard(key)

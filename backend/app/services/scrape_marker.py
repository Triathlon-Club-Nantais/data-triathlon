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

#: `(événement, heat)` ; `heat` à `None` désigne l'événement entier.
_running: set[tuple[str, str | None]] = set()
_guard = threading.Lock()


#: Les autres champs du formulaire de recherche Klikego, que le scraper ne lit pas.
_KLIKEGO_FORM = {"city", "category", "sexe"}


def _event_key(url: str, single_heat: bool) -> tuple[str, str | None]:
    """Ni le fragment ni la recherche ne changent l'épreuve scrapée. Chez Klikego,
    `heat=` non plus, sauf import d'un seul heat (#156)."""
    parts = urlsplit(normalize_url(url))
    klikego = (parts.hostname or "").endswith("klikego.com")
    ignored = {"search"} | (_KLIKEGO_FORM | {"heat"} if klikego else set())
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    heat = (dict(pairs).get("heat") or None) if klikego and single_heat else None
    query = [(k, v) for k, v in pairs if k not in ignored]
    return urlunsplit(parts._replace(query=urlencode(query))), heat


@contextmanager
def scraping(url: str, *, single_heat: bool = False) -> Iterator[None]:
    """Marque l'épreuve le temps de l'import, scrape et écriture compris : avant le
    `commit`, le cache TTL ne retiendrait pas une seconde soumission.

    Deux heats seuls d'un même événement passent ensemble ; l'événement entier
    les contient tous."""
    event, heat = key = _event_key(url, single_heat)
    with _guard:
        if any(e == event and (h is None or heat is None or h == heat) for e, h in _running):
            raise ImportAlreadyRunningError()
        _running.add(key)
    try:
        yield
    finally:
        with _guard:
            _running.discard(key)

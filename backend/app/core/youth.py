"""Épreuves jeunes, exclues de l'import (#881).

Un import d'événement ramène tous ses heats, y compris ceux des enfants, dont
les résultats nominatifs n'ont rien à faire dans l'outil (RGPD). Décision du
30/09 : on ignore tout ce qui va **jusqu'à Minime inclus** (Baby athlé, Éveil,
Mini-poussin, Poussin, Pupille, Benjamin, Minime, ou un heat « jeunes » ou
« enfants ») ; cadets et juniors restent importés.

Deux signaux, un seul suffit : le nom du heat (mot jeune, tranche d'âge ou
année de naissance, #1255), qui qualifie toutes ses lignes,
et la catégorie de la ligne, pour un heat mixte ou muet. Dans un nom d'épreuve,
« parents-enfants » (et ses variantes) et « pour les enfants » ne comptent pas :
duos familiaux et courses caritatives classent des adultes (#2168). Les autres
signaux du même nom, et la catégorie, comptent toujours, et un âge ou une année de
naissance d'enfant dans le nom (« de 6 à 9 ans ») garde la tournure comme signal.
"""
import re
from datetime import date

from app.core.text import deaccent

# Mot entier : « Minimoys » n'est pas une catégorie. `mini-poussin` se découpe en
# « mini » et « poussin », le second suffit.
_YOUTH_WORD_RE = re.compile(
    r"(?:mini)?poussin(?:e)?s?|pupilles?|benjamin(?:e)?s?|minimes?|jeunes?|enfants?|kids?|avenir"
)
# « 6-9 ans », « 6/9 ans » : une tranche qui finit à Minime (15 ans) au plus (#1255).
_AGE_RANGE_RE = re.compile(r"\b\d{1,2}\s*[-/]\s*(\d{1,2})\s*ans\b")
_YOUTH_MAX_AGE = 15
# « nés 2014-2017 », « nées en 2016 » : la première année de naissance suffit.
_BIRTH_YEAR_RE = re.compile(r"\bnee?s?\s+(?:en\s+)?(\d{4})\b")
_WORD_SPLIT_RE = re.compile(r"[^a-z0-9]+")
# Un duo familial ou une course caritative compte des adultes, et l'anonymisation est
# irréversible : ces tournures du nom d'épreuve ne le rendent pas jeune à elles seules.
_NOT_YOUTH_WORDING_RE = re.compile(
    r"\bparents?(?:\s*[-‐‑–—/]\s*|\s+(?:et\s+)?)enfants?\b|\bpour\s+les\s+enfants\b"
)
# Un âge ou une année de naissance d'enfant, sous n'importe quelle forme : « enfants »
# peut alors être le seul signal de la course, et la tournure n'est pas écartée.
# 16 seulement sous « U » ou « moins de » : « 16 ans et plus » écarte les Minimes.
_CHILD_AGE_HINT_RE = re.compile(
    r"\bu(?:1[0-6]|\d)\b|\bmoins\s+de\s+(?:1[0-6]|\d)\s*ans\b|\b(?:1[0-5]|\d)\s*ans?\b"
)
_YEAR_RE = re.compile(r"\b20\d\d\b")
# Codes FFTri/FFA : BB, EA, MP (ou MPO, Klikego, #1255), PO, PU, BE, MI, suivis ou non du sexe.
# `M1F` (master) ne s'y confond pas.
_YOUTH_CATEGORY_RE = re.compile(r"(?:BB|EA|MPO?|PO|PU|BE|MI)[HFMX]?")


def _has_youth_word(text: str, event_year: int | None = None) -> bool:
    text = (deaccent(text) or "").lower()
    if any(_YOUTH_WORD_RE.fullmatch(word) for word in _WORD_SPLIT_RE.split(text)):
        return True
    if any(int(top) <= _YOUTH_MAX_AGE for top in _AGE_RANGE_RE.findall(text)):
        return True
    return any(
        is_youth_birth_year(int(year), event_year or date.today().year) for year in _BIRTH_YEAR_RE.findall(text)
    )


def _hints_child_age(name: str, event_year: int) -> bool:
    # L'année de l'épreuve et la précédente sont une saison, pas une naissance d'enfant.
    if _CHILD_AGE_HINT_RE.search(name):
        return True
    return any(
        is_youth_birth_year(int(year), event_year) and int(year) < event_year - 1
        for year in _YEAR_RE.findall(name)
    )


def is_youth_birth_year(birth_year: int, event_year: int) -> bool:
    """Vrai si une personne née cette année là est au plus Minime l'année de l'épreuve."""
    return birth_year >= event_year - _YOUTH_MAX_AGE


def is_family_duo(event_name: str | None) -> bool:
    """Vrai si le nom annonce des parents avec leurs enfants : pas une épreuve jeune (#2168),
    mais un équipier peut être un enfant sans que rien d'autre ne le dise."""
    words = set(_WORD_SPLIT_RE.split((deaccent(event_name) or "").lower()))
    return not words.isdisjoint({"parent", "parents"}) and not words.isdisjoint({"enfant", "enfants"})


def is_youth(event_name: str | None, category: str | None, *, event_year: int | None = None) -> bool:
    """Vrai si la ligne appartient à une épreuve jeune, à ne pas importer.

    `event_year` date les années de naissance du libellé : « nés 2008 » désigne
    des minimes en 2022, plus en 2026. À défaut, l'année en cours.
    """
    # « MI H » s'écrit aussi avec une espace : le code se compare sans elle.
    code = "".join((category or "").split()).upper()
    if _YOUTH_CATEGORY_RE.fullmatch(code):
        return True
    name = (deaccent(event_name) or "").lower()
    if not _hints_child_age(name, event_year or date.today().year):
        name = _NOT_YOUTH_WORDING_RE.sub(" ", name)
    return _has_youth_word(name, event_year) or _has_youth_word(category or "", event_year)

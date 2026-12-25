"""
Appartenance au Triathlon Club Nantais — **définition unique**.

Le prédicat a longtemps existé en trois exemplaires divergents (ici, dans le
front, dans le scraper Breizh Chrono), le plus permissif faisant autorité sur les
compteurs : tout libellé contenant « nantais » était compté comme TCN, ce qui
ramassait les clubs d'athlétisme nantais (issue #76). Il n'y a plus qu'une
définition, et elle vit ici.

Le match se fait à l'**égalité** sur une forme normalisée, jamais en
sous-chaîne : « RACING CLUB NANTAIS » est un club nantais, pas le nôtre.

**La règle est ici ; la liste des libellés vit en base** et s'édite depuis le
panel admin (#95). `core/counter_scope.py` en porte l'image en mémoire, et c'est
la seule source que `is_tcn` et `tcn_clause` lisent — ce qui étend leur accord à
toute configuration, pas seulement à celle livrée.

**Ce qui devient configurable est l'ensemble des libellés, jamais la
normalisation.** La distinction n'est pas théorique : `_normalize_sql` est
compilée dans un index fonctionnel (cf. `CLUB_NORMALIZED_INDEX_EXPRESSION` en
bas de ce fichier), et la toucher sans migration de reconstruction périme cet
index en silence. Ajouter un libellé ne change pas l'expression indexée ;
changer la façon de comparer, si.
"""
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import column, func

from app.core import counter_scope
from app.core.text import strip_accents

#: Libellé canonique affiché quand on parle du club — utilisé côté serveur pour
#: fusionner les variantes scrapées dans « Top clubs » (issue #200). Le front
#: garde sa propre constante pour ne pas dépendre d'un round-trip API sur les
#: labels statiques (aria-label, meta, filtre) : deux définitions, même valeur.
TCN_CANONICAL_NAME = "Triathlon Club Nantais"

#: Valeur du paramètre d'API `scope` restreignant une réponse aux membres du club.
SCOPE_CLUB = "club"

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_club(club: str | None) -> str:
    """Forme comparable d'un libellé : minuscules, bords et espaces internes aplatis.

    Miroir Python de `_normalize_sql`. Les deux doivent rendre le même verdict —
    c'est ce que verrouille `tests/test_repositories/test_club_filter.py`.
    """
    return _WHITESPACE_RE.sub(" ", (club or "").strip()).lower()


def broad_club_key(club: str | None) -> str:
    """Clé de regroupement de « Top clubs » : sans accents, sans casse, sans
    rien d'autre que lettres et chiffres (#1110).

    Jamais en SQL : elle n'est pas indexée. Le filtre `club=` la résout en liste
    des graphies présentes sur l'épreuve (#1127).
    """
    return "".join(c for c in strip_accents(club).lower() if c.isalnum())


def is_tcn(club: str | None) -> bool:
    """Vrai si `club` est un libellé de la portée du club, ambigu compris.

    Ce verdict ne compte rien : un résultat compte pour le club selon
    `Participation.counts_for_tcn` (#1206).

    Déclarer une variante d'orthographe est le geste prévu, et il se fait depuis
    le panel admin — `python -m app.cli club-labels` sert à repérer celles qui
    manquent.
    """
    return normalize_club(club) in counter_scope.tcn_club_labels()


#: Une ville publiée à la place d'un club (« nantes (44100) », format
#: runnerbreizh et Klikego `club_ou_ville`) : un lieu, pas une appartenance.
_CITY_LABEL = re.compile(r"\(\s*\d{5}\s*\)\s*$")


_UNLICENSED_KEYS = frozenset({"nonlicencie", "nonlicenciee"})


def is_unlicensed(label: str | None) -> bool:
    """Whether a label says no club at all: empty, or « Non licencié »."""
    key = broad_club_key(label or "")
    return not key or key in _UNLICENSED_KEYS


def is_significant_club(label: str | None) -> bool:
    """Vrai si `label` désigne un club qui sépare deux personnes (#1209) :
    non vide, pas une ville, hors de la portée TCN (ambiguë comprise)."""
    normalized = normalize_club(label)
    return bool(normalized) and not _CITY_LABEL.search(normalized) and not is_tcn(label)


#: Une mention de sexe ou de licence individuelle de ligue publiée en colonne club.
_NO_CLUB_MENTION = re.compile(r"fem|mas|feminin|masculin|femmes?|hommes?|[fmh]|indiv[a-z]*ligue[a-z]*|liguepaysde(la)?loire")


def is_placeholder_club(label: str | None) -> bool:
    """Vrai si `label` ne nomme aucun club : ni lettre ni chiffre, sexe, licence individuelle (#2154).

    Pour la revue d'identité et l'import, un tel libellé vaut un club vide : il ne sépare pas deux
    personnes (#2164). L'anonymat des jeunes garde `is_significant_club`, où l'élargir laisserait
    un nom de jeune en clair."""
    key = broad_club_key(label)
    return not key or _NO_CLUB_MENTION.fullmatch(key) is not None


def canonical_club_key(label: str | None, aliases: Mapping[str, str]) -> str:
    """Clé de comparaison de deux clubs (#1209) : nom canonique des alias de club
    (`club_alias_repository.canonical_map`), puis `broad_club_key`. Tous les
    libellés de la portée TCN partagent la clé du nom canonique du club."""
    if is_tcn(label):
        return broad_club_key(TCN_CANONICAL_NAME)
    normalized = normalize_club(label)
    return broad_club_key(aliases.get(normalized, normalized))


@dataclass(frozen=True)
class ClubLabels:
    """Les libellés de la portée, séparés selon qu'ils suffisent ou non (#1206).

    `clear` : un résultat qui porte l'un d'eux compte pour le club.
    `ambiguous` : le libellé désigne aussi d'autres clubs (« TCN » est aussi le
    Triathlon Club Narbonne) ; il ne compte que si l'athlète est rattaché au club
    par ailleurs, ce que seule la base sait dire
    (`repositories/tcn_count_repository`).
    """

    clear: frozenset[str]
    ambiguous: frozenset[str]

    @classmethod
    def from_registry(cls) -> "ClubLabels":
        labels = counter_scope.tcn_club_labels()
        ambiguous = counter_scope.ambiguous_club_labels() & labels
        return cls(clear=labels - ambiguous, ambiguous=ambiguous)

    @classmethod
    def from_entries(cls, entries: Iterable[tuple[str, bool]]) -> "ClubLabels":
        """Depuis des couples `(valeur normalisée, ambiguë)` relus en base."""
        pairs = list(entries)
        return cls(
            clear=frozenset(value for value, ambiguous in pairs if not ambiguous),
            ambiguous=frozenset(value for value, ambiguous in pairs if ambiguous),
        )

    def counts_by_label(self, club: str | None) -> bool:
        """Le libellé suffit-il, à lui seul, à compter le résultat pour le club ?"""
        return normalize_club(club) in self.clear


def counts_by_label(club: str | None) -> bool:
    """`ClubLabels.counts_by_label` sur la configuration en vigueur.

    Seul lecteur : l'écouteur de `models/participation.py`, qui pose la valeur
    de départ de `counts_for_tcn` sans Session.
    """
    return ClubLabels.from_registry().counts_by_label(club)


def is_club_scope(scope: str | None) -> bool:
    """Vrai si le paramètre d'API `scope` demande la portée club."""
    return scope == SCOPE_CLUB


_SQL_WHITESPACE = ("\t", "\n", "\r", "\xa0")


def _normalize_sql(column):
    """Miroir SQL de `normalize_club`, portable SQLite (dev) et Postgres (prod).

    `\\s` et `str.strip()` couvrent, côté Python, la tabulation, les sauts de
    ligne et l'espace insécable — le HTML français en glisse via
    `get_text(strip=True)`. `trim`/`replace` SQL ne voient que l'espace 0x20 :
    ces blancs non-ASCII sont donc ramenés à l'espace ordinaire **avant** le
    `trim`, sans quoi le miroir diverge du Python (issue #76 inversée : un
    libellé compté TCN en Python mais exclu du filtre SQL).

    Trois `replace` imbriqués aplatissent ensuite jusqu'à huit espaces
    consécutifs. Au delà, le libellé sort du filtre : le pire cas est un
    oubli, jamais un faux positif — et `club-labels` le rendra visible.
    """
    expr = column
    for blank in _SQL_WHITESPACE:
        expr = func.replace(expr, blank, " ")
    expr = func.lower(func.trim(expr))
    for _ in range(3):
        expr = func.replace(expr, "  ", " ")
    return expr


def tcn_clause(column, labels: Iterable[str] | None = None):
    """Clause SQLAlchemy : `column` porte un libellé du club.

    `column` est passée en paramètre pour couvrir aussi bien `Participation.club`
    (le club inscrit sur la ligne de résultat) que `Athlete.club`. `labels`
    remplace le registre quand l'appelant tient une liste pas encore chargée,
    celle d'une transaction non commitée (#939).
    """
    if labels is None:
        labels = counter_scope.tcn_club_labels()
    return _normalize_sql(column).in_(sorted(labels))


#: Expression SQL de `_normalize_sql`, compilée en littéral DDL portable
#: SQLite/Postgres (issue #351) — `replace`/`lower`/`trim` compilent à
#: l'identique sur les deux moteurs, aucune branche `dialect.name` n'est donc
#: nécessaire ici, à la différence des extensions Postgres (`pg_trgm`,
#: `unaccent`). Source unique consommée par `Participation.__table_args__`
#: **et** par la migration qui pose l'index fonctionnel : un seul texte, pas
#: deux copies qui pourraient diverger silencieusement de `_normalize_sql`.
#: Le nom de colonne générique `"club"` convient à `Participation.club`, seule
#: colonne indexée par ce ticket (cf. issue #351, hors périmètre : `Athlete.club`).
#:
#: **Modifier `_normalize_sql` sans migration de reconstruction périme
#: silencieusement l'index existant.** L'index fonctionnel `ix_participations_
#: club_normalized` (migration `e9cdbf3a4866`) fige, à la construction, le texte
#: SQL compilé *au moment où cette migration a tourné* — dans le catalogue de la
#: base, pas dans ce fichier. Un environnement déjà migré qui voit `_normalize_sql`
#: changer garde l'**ancienne** expression indexée : les lectures via
#: `tcn_clause` restent correctes (elles recompilent la nouvelle expression à
#: chaque requête), mais l'index ne les sert plus — retour silencieux au
#: balayage complet que #351 corrigeait, sans erreur ni avertissement. Seul un
#: environnement reconstruit de zéro (`create_all`, ou `alembic upgrade head`
#: depuis une base vierge) obtient la nouvelle expression. Toute évolution de
#: `_normalize_sql` doit donc s'accompagner d'une nouvelle migration qui
#: `drop_index` puis `create_index` avec le texte à jour.
CLUB_NORMALIZED_INDEX_EXPRESSION: str = str(
    _normalize_sql(column("club")).compile(compile_kwargs={"literal_binds": True})
)

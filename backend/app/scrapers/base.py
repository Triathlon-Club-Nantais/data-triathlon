from dataclasses import dataclass, field
from datetime import date
from typing import Any

# Statuts sportifs d'une participation. Centralisés ici (couche la plus basse,
# importée par les scrapers ET par services/mapping) pour éviter les chaînes
# magiques disséminées.
STATUS_FINISHER = "finisher"
STATUS_DNF = "DNF"  # abandon (Did Not Finish)
STATUS_DNS = "DNS"  # non-partant (Did Not Start)
STATUS_DSQ = "DSQ"  # disqualifié


class UnhandledUrlError(ValueError):
    """Fournisseur reconnu, mais cette forme d'URL n'est pas gérée (#1869)."""


class MissingResultsError(ValueError):
    """Le fournisseur n'a pas, ou pas en entier, les résultats demandés (#1869).

    Son message est montré à l'utilisateur. Un `ValueError` nu dit au contraire
    que le scraper a échoué (bug, format inattendu).
    """


@dataclass
class ScrapedResult:
    source_url: str
    provider: str
    athlete_name: str = ""
    athlete_firstname: str = ""
    club: str = ""
    category: str = ""
    gender: str = ""
    bib_number: str = ""
    event_name: str = ""
    event_date: date | None = None
    # `event_date` lue pour ce heat précis (index live Klikego, #972), et non
    # la date d'événement en repli : elle seule redate une épreuve rapprochée.
    heat_dated: bool = False
    #: Courses de l'événement que ce scrape n'a pas pu lire, en `(nom, URL)` (#1910).
    missed_heats: frozenset[tuple[str, str]] = frozenset()
    event_type: str = ""
    rank_overall: int | None = None
    rank_category: int | None = None
    rank_gender: int | None = None
    total_time: str = ""
    # Slots positionnels génériques (5 max), ré-étiquetés par sport dans
    # `services/mapping.build_splits` (ex. duathlon → course1/course2). Le nommage
    # triathlon est conventionnel, pas une contrainte de sport.
    swim_time: str = ""
    t1_time: str = ""
    bike_time: str = ""
    t2_time: str = ""
    run_time: str = ""
    # Chemin générique optionnel : liste ordonnée de segments (label, temps). Si
    # renseigné, il prime sur les 5 slots positionnels et lève leur plafond de 5
    # (ex. swimrun multi-legs, étiquettes arbitraires).
    segments: list[tuple[str, str]] | None = None
    # Kilométrage de l'épreuve si connu/extrait. Sinon mapping l'extrait du nom.
    distance_km: float | None = None
    is_relay: bool = False
    #: `(nom, prénom)` des équipiers d'un relais quand la source les publie à part
    #: du nom d'équipe (Wiclax, #1220) ; sinon l'import les lit dans ce nom (#895).
    teammates: tuple[tuple[str, str], ...] | None = None
    #: Épreuve classée au nombre de tours sur une durée fixe (#993) : le temps
    #: ne mesure pas la performance et sort des statistiques de temps.
    ranked_by_laps: bool = False
    #: `(nom, date, type, relais)` publiés, retenus avant qu'une correction d'admin
    #: ou un rattrapage de lot ne les réécrive (`services/published_identity`, #1898).
    published_identity: tuple[str, date | None, str, bool] | None = None
    #: `(nom, relais)` qualifiés par la manche, quand l'adresse lue ne dit pas lequel des
    #: deux noms porte l'épreuve en base (`published_identity.name_heats`).
    heat_qualified: tuple[str, bool] | None = None
    # "" = le scraper ne se prononce pas → l'infra retombe sur l'heuristique.
    # Un scraper qui sait (prolivesport) le renseigne explicitement.
    status: str = ""
    # Saisie manuelle (#270) : nom de l'équipe si collective, lien de
    # vérification saisi par le déclarant. Toujours vides côté import.
    team_name: str = ""
    evidence_url: str = ""
    # Précision libre du format (« Autre » du formulaire manuel). Propriété de
    # l'épreuve, pas de la participation — cf. `Course.format_label`.
    format_label: str = ""
    # Résultat déclaré non encore vérifié par un bénévole (#270). `False` pour
    # tout import : c'est `POST /participations` qui le force à `True`.
    is_pending_validation: bool = False
    #: Rangs des lignes jeunes du même heat écartées à l'import (#881) : posés par
    #: l'import (#1222) pour que leurs places libres ne passent pas pour des trous.
    excluded_ranks: frozenset[int] = frozenset()
    #: Set by `services/youth_anonymity.mask` on another club youth (#1906).
    youth_masked: bool = False
    #: Club of each teammate, when the source publishes one per member (same order).
    teammate_clubs: tuple[str, ...] | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class FanoutTrace:
    """Compteurs de fan-out remontés par un scraper à sous-unités (#156, #195).

    **Une seule définition**, ici : quatre modules la redéclaraient à l'identique
    (klikego, wiclax, chronoplace, chronoweb) pendant que trois autres — oktime,
    sporthive, raceresult — empruntaient celle de klikego. Le contrat était donc
    partagé sans domicile, jusque dans `import_service`, annoté
    `registry.klikego.FanoutTrace`. Cinq champs, un seul endroit où les changer.

    Le vocabulaire « heat » est conventionnel : la sous-unité est un heat chez
    Klikego (`?heat=`), un parcours chez Wiclax (attribut `p` du `.clax`), une
    épreuve chez Chronoplace, un contest chez RaceResult, une race chez Chronoweb
    et Sporthive, une course chez ok-time. Le patron, lui, est le même partout.

    `heats_imported` est **laissé à 0 côté scraper** : `import_service` le dérive
    via l'invariant `enumerated = imported + cached + len(failures)`.

    `cached_urls` liste les sous-unités sautées parce que jugées fraîches par
    `cache_probe`. `import_service` les résout en `Course` déjà en base pour
    étoffer le sélecteur de fin d'import : sans elles, un ré-import sur un
    événement partiellement caché n'exposerait dans le `done` que les courses
    re-scrapées, et l'opérateur perdrait l'accès aux sous-unités déjà en cache.
    """
    heats_enumerated: int = 0
    heats_cached: int = 0
    heats_imported: int = 0
    failures: list[dict] = field(default_factory=list)
    cached_urls: list[str] = field(default_factory=list)

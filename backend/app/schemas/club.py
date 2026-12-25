"""Schémas Pydantic pour la synthèse club (#581)."""
from datetime import date

from pydantic import BaseModel, Field

from app.schemas.athlete import AthleteName


class ClubRosterEntry(BaseModel):
    """Un athlète du roster club, avec ses podiums ventilés par portée."""

    athlete_id: int
    prenom: str
    nom: str
    count: int
    podiums: int
    podiums_overall: int
    podiums_gender: int
    podiums_category: int


class ClubPodiumEntry(BaseModel):
    """Une participation podium, aplatie pour l'affichage (pas d'objet imbriqué)."""

    participation_id: int
    athlete_id: int
    athlete_name: str
    event_name: str
    event_type: str
    is_relay: bool
    event_date: str | None = None
    rank: int
    scope: str
    total_time: str | None = None
    # Équipiers d'un relais attribué (#894), « Prénom NOM » ; vide sinon.
    teammate_names: list[str] = []


class ClubPodiums(BaseModel):
    """Podiums du club, ventilés par mode de rang (miroir de `rank_counters`)."""

    scratch: list[ClubPodiumEntry]
    category: list[ClubPodiumEntry]
    gender: list[ClubPodiumEntry]
    all: list[ClubPodiumEntry]


class ClubPodiumTotals(BaseModel):
    """Taille de chaque mode de `ClubPodiums`, aperçu ou non (#1354)."""

    scratch: int
    category: int
    gender: int
    all: int


class DisciplinePodiumCounts(BaseModel):
    """Décompte de podiums d'une discipline, ventilé par mode de rang (#642)."""

    overall: int
    gender: int
    category: int
    all: int


class ClubComposition(BaseModel):
    """Répartition du club entier par genre et catégorie d'âge (#642)."""

    gender: dict[str, int]
    category: dict[str, int]


class ClubLicensees(BaseModel):
    """Licenciés de la saison en cours, et ceux qui ont couru au moins une fois (#1441)."""

    season: int
    total: int
    raced: int


class ClubSummary(BaseModel):
    roster: list[ClubRosterEntry]
    podiums: ClubPodiums
    # Additif (#1354) : sous `?podiums=preview`, `podiums` est tronqué et ces
    # totaux disent ce que la liste complète (`GET /club/podiums`) contient.
    podiums_totals: ClubPodiumTotals
    podiums_by_discipline: dict[str, DisciplinePodiumCounts]
    composition: ClubComposition
    # Additif (#1441) : `None` quand la saison en cours n'a aucun licencié.
    # Insensible à `federal_only` : une licence n'a pas de discipline.
    licensees: ClubLicensees | None = None


class ClubSeasonFigures(BaseModel):
    season: int
    participations: int
    events: int
    athletes: int
    # `None` : aucune liste de licenciés pour la saison.
    licensees_raced: int | None
    podiums: int
    by_type: dict[str, int]


class ClubSeasonPodium(BaseModel):
    event_name: str
    event_date: str
    rank: int
    scope: str
    names: list[str]


class ClubSeasonReport(BaseModel):
    """Bilan d'une saison et de la précédente (#1954)."""

    current: ClubSeasonFigures
    previous: ClubSeasonFigures
    # Saison demandée seule ; les podiums sans personne à nommer ne sont que comptés.
    podiums: list[ClubSeasonPodium]
    # Disciplines hors compteurs, telles que réglées en admin.
    excluded_disciplines: list[str]


class ClubOutingCourse(BaseModel):
    id: int
    name: str
    event_type: str
    tcn: int
    podiums: int


class ClubLastOuting(BaseModel):
    """Dernière sortie du club : la course la plus récente et sa veille (#1619)."""

    end_date: date
    events: int
    athletes: int
    podiums: int
    # Additif (#1660) : épreuves de la fenêtre portant un TCN, par `tcn` décroissant.
    courses: list[ClubOutingCourse]


class ClubRosterRank(BaseModel):
    """Rang exact d'un athlète dans le roster club, au-delà de l'aperçu de 12 (#641)."""

    rank: int
    total: int


class ClubBestTime(BaseModel):
    """Meilleur temps du club sur un format calibré, pour un genre (#1588).

    Un meilleur temps, jamais un record : deux M n'ont pas le même parcours."""

    participation_id: int
    course_id: int
    athlete_id: int
    athlete_name: str
    event_name: str
    event_type: str
    event_date: str | None = None
    gender: str
    total_time: str
    segment_time: str | None = Field(None, description="Temps du segment demandé, absent sans `segment`.")


class ClubSplitMedians(BaseModel):
    """Médiane du club par discipline sur un format, à partir des splits fiables (#1699)."""

    event_type: str
    sample: int
    swim: str | None = None
    bike: str | None = None
    run: str | None = None


class ClubUpcomingRace(BaseModel):
    """Une épreuve à venir et les adhérents qui acceptent de dire au club qu'ils la préparent (#1955)."""

    race_name: str
    race_date: date
    athletes: list[AthleteName]

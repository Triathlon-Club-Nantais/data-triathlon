"""DTO du rattachement d'un compte à sa fiche athlète (#1325)."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.schemas.ids import DbId
from app.schemas.utc_datetime import UtcDatetime


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


class PendingDecision(BaseModel):
    """La version de la demande que le responsable a lue, son `created_at`.

    Une nouvelle demande du même compte garde l'identifiant de la précédente :
    sans cette preuve, on déciderait d'un contenu changé depuis la lecture.
    """

    created_at: Annotated[datetime, AfterValidator(_naive_utc)]


class ClaimedAthleteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    prenom: str
    nom: str


class AthleteClaimCreate(BaseModel):
    athlete_id: DbId


class AthleteClaimRead(BaseModel):
    """La demande du compte, telle que son auteur la voit."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    athlete: ClaimedAthleteRead
    status: Literal["pending", "rejected"]
    created_at: UtcDatetime


class ClaimantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    display_name: str
    email: str


class ReviewedAthleteRead(ClaimedAthleteRead):
    club: str | None


class LicenseeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prenom: str
    nom: str
    season: int


class AthleteLinkRead(BaseModel):
    """Un compte rattaché, vu du club (#1633)."""

    model_config = ConfigDict(from_attributes=True)

    user: ClaimantRead
    athlete: ReviewedAthleteRead
    licensed_this_season: bool


class ResultClaimCreate(BaseModel):
    participation_id: DbId


class ResultClaimRead(BaseModel):
    """Une réclamation de résultat, vue de son auteur (#1637)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    participation_id: int
    status: Literal["pending", "rejected"]
    created_at: UtcDatetime
    course_id: int
    course_name: str
    event_date: str | None


class TeamResultRead(BaseModel):
    """Un relais trouvé par son nom d'équipe, que l'adhérent peut demander à rejoindre (#1773)."""

    participation_id: int
    team_name: str
    course_id: int
    course_name: str
    event_date: str | None
    rank_overall: int | None
    total_time: str | None
    teammates: list[str]


class ClaimedResultRead(BaseModel):
    id: int
    course_id: int
    course_name: str
    event_date: str | None
    event_type: str
    bib_number: str | None
    total_time: str | None
    club: str | None
    category: str | None
    #: Relais (#1739) : drapeau du résultat ou de l'épreuve, et sa composition actuelle, porteur compris.
    is_relay: bool
    team_name: str | None
    teammates: list[ClaimedAthleteRead]


class ResultClaimReviewRead(BaseModel):
    """Une réclamation de la file, avec ses indices (#1637)."""

    id: int
    created_at: UtcDatetime
    user: ClaimantRead
    participation: ClaimedResultRead
    current_athlete: ReviewedAthleteRead
    current_athlete_results: int
    claimant_athlete: ReviewedAthleteRead | None
    licensee: LicenseeRead | None


class AthleteClaimReviewRead(BaseModel):
    """Une demande de la file, avec ses indices (contracts/admin-athlete-claims.md)."""

    id: int
    created_at: UtcDatetime
    user: ClaimantRead
    athlete: ReviewedAthleteRead
    licensee: LicenseeRead | None
    email_on_member_list: bool
    linked_accounts: int

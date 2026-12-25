"""DTO des licenciés du club (#1202)."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.ids import StrictDbId


class ClubMemberCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    athlete_id: int
    nom: str
    prenom: str
    course_name: str | None
    event_date: date | None
    club: str | None


class ClubMemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    season: int
    licence_id: str | None
    nom: str
    prenom: str
    gender: str
    athlete_id: int | None
    link_status: Literal["auto", "manual", "unlinked", "ambiguous"]
    source: Literal["fftri", "file"]
    # Fiches entre lesquelles trancher : vide sauf pour un licencié `ambiguous`, ou `unlinked` avec une fiche possible.
    candidates: list[ClubMemberCandidateOut] = []


class ClubMembersSeasonOut(BaseModel):
    season: int
    seasons: list[int]
    total: int
    linked: int
    unlinked: int
    ambiguous: int
    members: list[ClubMemberOut]


class MembersSyncReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    season: int
    total: int
    linked: int
    unlinked: int
    ambiguous: int


class ClubMemberLinkIn(BaseModel):
    athlete_id: StrictDbId

"""DTO du droit d'opposition (#334), aux formes de `contracts/admin-oppositions.md`."""
from datetime import date

from pydantic import BaseModel, ConfigDict, model_validator

from app.schemas.ids import DbId
from app.schemas.utc_datetime import UtcDatetime


class OppositionIdentity(BaseModel):
    """Une fiche (`athlete_id`) **ou** un nom et un prénom, jamais les deux."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    athlete_id: DbId | None = None
    nom: str | None = None
    prenom: str | None = None

    @model_validator(mode="after")
    def _one_identity(self):
        by_name = bool(self.nom or self.prenom)
        if self.athlete_id is not None and by_name:
            raise ValueError("Indiquez soit une fiche athlète, soit un nom et un prénom.")
        if self.athlete_id is None and not (self.nom and self.prenom):
            raise ValueError("Indiquez le nom et le prénom de la personne.")
        return self


class OppositionCreate(OppositionIdentity):
    requested_on: date


class OppositionPreviewRead(BaseModel):
    athletes: int
    results: int
    already_opposed: bool


class AdminOppositionPreviewRead(OppositionPreviewRead):
    """Les noms ne sortent que sur la route d'administration : l'adhérent n'a pas à les lire."""

    variant_athletes: list[str]


class OppositionRead(BaseModel):
    id: int
    requested_on: date
    applied_at: UtcDatetime
    delay_days: int
    overdue: bool
    applied_by_name: str | None
    anonymised_count: int

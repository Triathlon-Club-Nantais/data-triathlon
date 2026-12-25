"""DTO des profils individuels (#867) — formes de `contracts/admin-profiles.md`.

Patron `app/schemas/admin.py` (`GroupRead`/`GroupCreate`/`GroupUpdate`).
"""
from datetime import date, time
from datetime import date as date_
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ids import DbId
from app.schemas.utc_datetime import UtcDatetime


class ProfileLogEntryRead(BaseModel):
    """Une entrée du journal de bord, telle que rendue dans l'historique."""

    id: int
    entry_date: date
    text: str
    created_by_name: str | None
    created_at: UtcDatetime


class ProfileLogEntryCreate(BaseModel):
    """Corps de `POST /admin/profiles/{id}/log-entries`.

    `entry_date` absente vaut la date du jour (posé côté service) — une
    saisie a posteriori reste possible en la fournissant explicitement.

    `idempotency_key`, tirée par le client, se répète d'un envoi à ses nouveaux
    essais : l'entrée n'est écrite qu'une fois (#2115).
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1)
    entry_date: date | None = None
    idempotency_key: UUID | None = None


class ProfileMeasurementRead(BaseModel):
    """Un test chronométré, durée en dixièmes de seconde."""

    id: int
    measured_on: date
    event: str
    duration_tenths: int
    training_session_id: int | None
    created_at: UtcDatetime


class ProfileMeasurementCreate(BaseModel):
    """Corps de `POST /admin/profiles/{id}/measurements` (24 h au plus : 864000 dixièmes)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    measured_on: date
    event: str = Field(min_length=1, max_length=100)
    duration_tenths: int = Field(ge=1, le=864000)
    training_session_id: DbId | None = None


class ProfileRead(BaseModel):
    """Un profil tel qu'il apparaît dans la liste — sans journal ni contact
    d'urgence, pas nécessaire pour un aperçu (patron `GroupRead`)."""

    id: int
    organisation_id: int
    first_name: str
    last_name: str
    birth_date: date | None
    #: Catégorie d'âge FFTri de la saison en cours (#1291) ; `None` sans date de naissance.
    category: str | None
    membership_ended_on: date | None
    created_at: UtcDatetime


class ProfileGroupRead(BaseModel):
    id: int
    name: str


class ProfileAttendanceRead(BaseModel):
    """Assiduité de la saison fédérale en cours (#1364)."""

    attended: int
    pointed: int
    absence_streak: int


class ProfileNotedSessionRead(BaseModel):
    """Une séance du jeune qui porte une note, à relire."""

    id: int
    date: date_
    start_time: time | None


class ProfileDetailRead(ProfileRead):
    """Un profil et son journal — la ressource qui justifie l'objet entier.

    Contact d'urgence, notes, journal et séances à relire valent `None` sans le pouvoir
    `jeunes:read`, qu'une écriture seule n'ouvre pas (#1472)."""

    emergency_contact: str | None
    notes: str | None
    groups: list[ProfileGroupRead]
    log_entries: list[ProfileLogEntryRead] | None
    attendance: ProfileAttendanceRead | None
    measurements: list[ProfileMeasurementRead] | None
    sessions_with_note: list[ProfileNotedSessionRead] | None


class ProfileExportLogEntry(BaseModel):
    entry_date: date
    text: str
    created_at: UtcDatetime


class ProfileExportMeasurement(BaseModel):
    measured_on: date
    event: str
    duration_tenths: int
    during_session: bool
    created_at: UtcDatetime


class ProfileExportAttendance(BaseModel):
    """Une séance où le jeune est inscrit ; `present` à `None` : pas pointé."""

    date: date_
    start_time: time | None
    location: str | None
    session_type: str | None
    present: bool | None


class ProfileExport(BaseModel):
    """La copie remise sur demande d'accès (#1964). Aucune donnée d'une autre personne : ni l'auteur
    d'une entrée ou d'un test, ni la note de séance, qui peut citer d'autres jeunes."""

    first_name: str
    last_name: str
    birth_date: date | None
    category: str | None
    membership_ended_on: date | None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    emergency_contact: str
    notes: str
    groups: list[str]
    log_entries: list[ProfileExportLogEntry]
    measurements: list[ProfileExportMeasurement]
    attendances: list[ProfileExportAttendance]


class ProfileCreate(BaseModel):
    """Création d'un profil. Nom et prénom sont les deux seuls champs requis
    (FR-003 de spec.md)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    birth_date: date | None = None
    emergency_contact: str = ""
    notes: str = ""


class ProfileUpdate(BaseModel):
    """Modification d'un profil. Tous les champs sont facultatifs et
    indépendants — `None` (absent) = non modifié (patron `GroupUpdate`)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(default=None, min_length=1)
    last_name: str | None = Field(default=None, min_length=1)
    birth_date: date | None = None
    emergency_contact: str | None = None
    notes: str | None = None
    #: Seul champ effaçable par `null` explicite (#1158) : absent = inchangé.
    membership_ended_on: date | None = None

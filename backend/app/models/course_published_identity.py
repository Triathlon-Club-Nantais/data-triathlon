"""Modèle CoursePublishedIdentity : ce que la source publie d'une épreuve corrigée (#1898)."""
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.time import utcnow


class CoursePublishedIdentity(Base):
    """Sous `url`, la source publie (`name`, `event_date`, `event_type`, `is_relay`)
    pour l'épreuve `course_id`, dont un admin a corrigé les `corrected_fields`.

    Sans cette ligne, le rescrape cherche l'identité publiée, ne la trouve plus et
    crée un doublon. La valeur corrigée se lit sur l'épreuve, jamais ici. Pas de
    relation sur `Course` : la migration `e734b8c5c962` supprime des épreuves à une
    révision où cette table n'existe pas. `course_repository` la vide lui-même.
    """

    __tablename__ = "course_published_identities"
    __table_args__ = (
        UniqueConstraint(
            "url", "name", "event_date", "event_type", "is_relay",
            name="uq_course_published_identity",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True, nullable=False)
    url: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, index=True, nullable=False)
    event_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    is_relay: Mapped[bool] = mapped_column(Boolean, nullable=False)
    #: Parmi les quatre champs ci-dessus, ceux que l'admin a corrigés : eux seuls sont figés.
    corrected_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

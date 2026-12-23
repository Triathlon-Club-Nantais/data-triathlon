"""AthleteOppositionVariant — une graphie connue d'une personne opposée (#1905).

Les graphies absorbées par des fusions disparaissent avec la fiche : seule leur
empreinte reste, pour que l'import les reconnaisse encore. Aucun nom.
"""
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AthleteOppositionVariant(Base):
    __tablename__ = "athlete_opposition_variants"

    identity_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    opposition_id: Mapped[int] = mapped_column(
        ForeignKey("athlete_oppositions.id", ondelete="CASCADE"), index=True, nullable=False
    )

"""
Modèle Participation — résultat d'un athlète sur une course.

`splits` (JSON segment→temps) remplace les colonnes figées swim/t1/bike/t2/run et
couvre tous les sports (duathlon course1/course2, swimrun…). Les temps restent des
strings normalisées « HH:MM:SS » (cf. scrapers/utils.normalize_time).
"""
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    false,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.club import CLUB_NORMALIZED_INDEX_EXPRESSION, counts_by_label
from app.core.database import Base
from app.core.time import utcnow


class Participation(Base):
    __tablename__ = "participations"
    __table_args__ = (
        UniqueConstraint("course_id", "bib_number", name="uq_participation_bib"),
        # Index fonctionnel sur la forme normalisée de `club` (#351) : il sert
        # les appelants restants de `tcn_clause(Participation.club)` (tests) et
        # le filtre par libellé `club=`, qu'aucun index ne peut servir sans
        # cette expression. Le comptage lit désormais `counts_for_tcn`, indexé.
        # `EXPLAIN QUERY PLAN` avant/après : cf. migration `e9cdbf3a4866`.
        Index(
            "ix_participations_club_normalized",
            text(CLUB_NORMALIZED_INDEX_EXPRESSION),
        ),
        # Index partiel sur la file d'attente (#1390) : chaque page d'épreuve la
        # lit (`_youth_pending_ids`), sans lui toute la table était parcourue.
        # Les prédicats reprennent mot pour mot le rendu SQL de
        # `awaiting_validation_clause` sur chaque dialecte, sans quoi le
        # planificateur ne reconnaît pas l'index. Sur `course_id` : sert aussi
        # `list_pending_for_course`.
        Index(
            "ix_participations_awaiting_validation",
            "course_id",
            postgresql_where=text("is_pending_validation IS true AND is_rejected IS false"),
            sqlite_where=text("is_pending_validation IS 1 AND is_rejected IS 0"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    athlete_id: Mapped[int] = mapped_column(ForeignKey("athletes.id"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)

    club: Mapped[str | None] = mapped_column(String, nullable=True)  # club au moment de la course
    category: Mapped[str | None] = mapped_column(String, nullable=True)
    bib_number: Mapped[str | None] = mapped_column(String, nullable=True)

    rank_overall: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_category: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_gender: Mapped[int | None] = mapped_column(Integer, nullable=True)

    total_time: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="finisher")  # finisher / DNF / DNS
    # Relais d'équipe (TimePulse mélange solos et relais dans une même course) :
    # l'info est portée par la participation, pas par la course.
    is_relay: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Nom de l'équipe pour un résultat collectif (#270). Sur la participation et
    # non sur la course : deux équipes courent la même épreuve.
    team_name: Mapped[str | None] = mapped_column(String, nullable=True)

    # Clé d'identité (`<nom>|<prénom>`, #907) de la ligne source qui a produit ce
    # résultat, indépendante de la fiche qui le porte : c'est elle qui apparie un
    # rescrape sans dossard, et qui dit si le chronométreur a changé le nom (#896).
    source_identity_key: Mapped[str | None] = mapped_column(String, nullable=True)
    # Fiche choisie par un admin (`reassign_participation`) : l'import met encore
    # les valeurs à jour, il ne change plus jamais de fiche (#896).
    athlete_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    # Ce résultat compte-t-il pour le club (#1206) ? Seule lecture des compteurs,
    # statistiques et du badge `is_tcn`. Écrit par `repositories/
    # tcn_count_repository.recompute_counts_for_tcn`, qui applique la règle
    # entière ; l'écouteur en bas de module n'en pose que la première condition.
    counts_for_tcn: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False, index=True
    )

    splits: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Lourde et jamais sérialisée : un chemin qui la relit sur plusieurs lignes la
    # charge avec elles (`undefer`), sinon une requête part par ligne (#1887).
    raw_data: Mapped[dict | None] = mapped_column(JSON, nullable=True, deferred=True)
    # Lien vers les résultats publiés, saisi par le déclarant comme pièce
    # justificative (#270). Jamais une `CourseSource` — cf. services/mapping.py.
    evidence_url: Mapped[str | None] = mapped_column(String, nullable=True)
    # Résultat déclaré non encore vérifié par un bénévole (#270, #271). Dimension
    # distincte de `status` : un DNF déclaré reste un DNF une fois validé.
    #
    # `server_default=false()` et non la chaîne `"false"` : sur SQLite, un
    # défaut posé comme chaîne se rend `DEFAULT 'false'` (littéral texte), que
    # l'ORM relit ensuite comme `True` — une chaîne non vide est vraie en
    # Python. `false()` rend `DEFAULT 0`, qui relit correctement `False`. C'est
    # l'exigence même de cette colonne (aucune ligne existante ne doit devenir
    # pendante) qui en dépend ; ne pas reprendre le motif `server_default="false"`
    # d'`is_relay` ci-dessus, qui porte ce défaut sans qu'aucun chemin actuel
    # n'exerce sa valeur par défaut serveur.
    is_pending_validation: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # Écarté par un bénévole comme non conforme (#437) — dimension distincte
    # d'`is_pending_validation`, qui reste `True` pour toujours sur une entrée
    # rejetée : elle n'a jamais été *validée*, seulement écartée. C'est cet
    # invariant qui la fait profiter gratuitement des cinq exclusions déjà
    # posées sur `is_pending_validation` (cf. app/core/validation.py).
    is_rejected: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Timestamps de résolution de la file bénévole (US13, #466) — posés par
    # `validate_participation`/`reject_participation`, jamais rétroactifs :
    # une résolution antérieure au déploiement de cette colonne reste NULL,
    # sans historique reconstructible. `unreject_participation` efface
    # `rejected_at` : une entrée réintégrée à la file n'a plus de délai de
    # résolution à afficher.
    validated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    athlete: Mapped["Athlete"] = relationship(back_populates="participations")  # noqa: F821
    course: Mapped["Course"] = relationship(back_populates="participations")  # noqa: F821
    # Équipiers d'un relais attribué (#894). Vide pour tout autre résultat ; non
    # vide, la liste contient aussi `athlete`, l'équipier porteur.
    teammate_links: Mapped[list["ParticipationTeammate"]] = relationship(
        back_populates="participation",
        cascade="all, delete-orphan",
        order_by="ParticipationTeammate.position",
        lazy="selectin",
    )

    @property
    def teammates(self) -> list["Athlete"]:  # noqa: F821
        return [link.athlete for link in self.teammate_links]

    @property
    def counts_as_relay(self) -> bool:
        """Un relais pour les gestes (#894, #1739) : marqué sur la ligne ou sur toute l'épreuve."""
        return self.is_relay or self.course.is_relay


class ParticipationTeammate(Base):
    """Un équipier d'un résultat de relais : le résultat reste une seule ligne."""

    __tablename__ = "participation_teammates"

    participation_id: Mapped[int] = mapped_column(
        ForeignKey("participations.id", ondelete="CASCADE"), primary_key=True
    )
    athlete_id: Mapped[int] = mapped_column(
        ForeignKey("athletes.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)

    participation: Mapped[Participation] = relationship(back_populates="teammate_links")
    athlete: Mapped["Athlete"] = relationship(lazy="joined")  # noqa: F821


# Valeur provisoire, sur le libellé seul (condition 1 de la règle) : elle ne peut
# que sous-compter, jamais sur-compter. Le rattachement par un autre résultat
# (et la licence, #1202) attend le recalcul SQL que chaque chemin d'écriture
# déclenche ensuite.
@event.listens_for(Participation, "before_insert")
def _counts_for_tcn_on_insert(mapper, connection, target: Participation) -> None:
    target.counts_for_tcn = counts_by_label(target.club)


@event.listens_for(Participation, "before_update")
def _counts_for_tcn_on_club_change(mapper, connection, target: Participation) -> None:
    if inspect(target).attrs.club.history.has_changes():
        target.counts_for_tcn = counts_by_label(target.club)

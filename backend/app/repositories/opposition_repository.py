"""Accès données pour AthleteOpposition (#334). Ne commite jamais."""
from datetime import date

from sqlalchemy import select, union_all
from sqlalchemy.orm import Session, joinedload

from app.models.athlete_opposition import AthleteOpposition
from app.models.athlete_opposition_variant import AthleteOppositionVariant


def _known_hashes():
    """Empreintes de saisie et de variantes (#1905), avec l'opposition de chacune."""
    return union_all(
        select(AthleteOpposition.identity_hash, AthleteOpposition.id.label("opposition_id")),
        select(AthleteOppositionVariant.identity_hash, AthleteOppositionVariant.opposition_id),
    ).subquery()


def find_by_hashes(db: Session, identity_hashes: set[str]) -> AthleteOpposition | None:
    known = _known_hashes()
    return db.scalar(
        select(AthleteOpposition)
        .join(known, known.c.opposition_id == AthleteOpposition.id)
        .where(known.c.identity_hash.in_(identity_hashes))
        .order_by(AthleteOpposition.id)
        .limit(1)
    )


def any_hash(db: Session, identity_hashes: set[str]) -> bool:
    return find_by_hashes(db, identity_hashes) is not None


def all_hashes(db: Session) -> set[str]:
    """Chargées une fois par import : le filtre teste ensuite chaque ligne en mémoire."""
    return set(db.scalars(select(_known_hashes().c.identity_hash)))


def add_variants(db: Session, opposition_id: int, identity_hashes: set[str]) -> None:
    for digest in sorted(identity_hashes - all_hashes(db)):
        db.add(AthleteOppositionVariant(identity_hash=digest, opposition_id=opposition_id))
    db.flush()


def create(
    db: Session, *, identity_hash: str, requested_on: date, applied_by_user_id: int | None
) -> AthleteOpposition:
    opposition = AthleteOpposition(
        identity_hash=identity_hash, requested_on=requested_on, applied_by_user_id=applied_by_user_id
    )
    db.add(opposition)
    db.flush()
    return opposition


def list_recent(db: Session) -> list[AthleteOpposition]:
    return list(
        db.scalars(
            select(AthleteOpposition)
            .options(joinedload(AthleteOpposition.applied_by))
            .order_by(AthleteOpposition.applied_at.desc(), AthleteOpposition.id.desc())
        )
    )

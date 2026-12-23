"""Identités publiées des épreuves corrigées par un admin (#1898)."""
from datetime import date

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models.course import Course
from app.models.course_published_identity import CoursePublishedIdentity


def list_matching(
    db: Session, *, urls: set[str], names: set[str]
) -> list[tuple[CoursePublishedIdentity, Course]]:
    """Les lignes de ces URL ou de ces noms publiés, avec leur épreuve, en une requête."""
    query = (
        select(CoursePublishedIdentity, Course)
        .join(Course, Course.id == CoursePublishedIdentity.course_id)
        .where(or_(CoursePublishedIdentity.url.in_(urls), CoursePublishedIdentity.name.in_(names)))
    )
    return [(row, course) for row, course in db.execute(query)]


def list_for_course(db: Session, course_id: int) -> list[CoursePublishedIdentity]:
    query = select(CoursePublishedIdentity).where(CoursePublishedIdentity.course_id == course_id)
    return list(db.scalars(query.order_by(CoursePublishedIdentity.id)))


def course_ids_with_identity(db: Session, course_ids: list[int]) -> set[int]:
    if not course_ids:
        return set()
    query = select(CoursePublishedIdentity.course_id).where(
        CoursePublishedIdentity.course_id.in_(course_ids)
    )
    return set(db.scalars(query))


def exists(
    db: Session, *, url: str, name: str, event_date: date | None, event_type: str, is_relay: bool
) -> bool:
    query = select(CoursePublishedIdentity.id).where(
        CoursePublishedIdentity.url == url,
        CoursePublishedIdentity.name == name,
        CoursePublishedIdentity.event_date.is_(None)
        if event_date is None
        else CoursePublishedIdentity.event_date == event_date,
        CoursePublishedIdentity.event_type == event_type,
        CoursePublishedIdentity.is_relay == is_relay,
    )
    return db.scalar(query.limit(1)) is not None


def create(db: Session, **fields) -> CoursePublishedIdentity:
    row = CoursePublishedIdentity(**fields)
    db.add(row)
    db.flush()
    return row


def remove(db: Session, row: CoursePublishedIdentity) -> None:
    db.delete(row)
    db.flush()


def delete_for_course(db: Session, course_id: int) -> None:
    db.execute(delete(CoursePublishedIdentity).where(CoursePublishedIdentity.course_id == course_id))


def delete_all(db: Session) -> None:
    db.execute(delete(CoursePublishedIdentity))

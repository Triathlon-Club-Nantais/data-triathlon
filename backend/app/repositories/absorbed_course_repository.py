"""Identités d'épreuves absorbées par une fusion, et leur cible (#983)."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.absorbed_course import AbsorbedCourse
from app.models.course import Course


def record(db: Session, *, target: Course, url: str, identity: tuple[str, date | None, str, bool]) -> None:
    """Retient une identité publiée sous `url`, absorbée par `target`."""
    name, event_date, event_type, is_relay = identity
    db.add(
        AbsorbedCourse(
            target=target,
            url=url,
            name=name,
            event_date=event_date,
            event_type=event_type,
            is_relay=is_relay,
        )
    )


def repoint(db: Session, *, source: Course, target: Course) -> None:
    """Les identités absorbées par `source` passent à `target`.

    Par la relation, comme `course_source_repository.move_to` : c'est ce qui les
    retire de `source.absorbed`, sans quoi la cascade les supprimerait au
    `delete` de `source` qui suit.
    """
    for absorbed in list(source.absorbed):
        absorbed.target = target


def targets(
    db: Session,
    *,
    url: str,
    name: str,
    event_date: date | None,
    event_type: str,
    is_relay: bool,
) -> list[Course]:
    """Les épreuves qui ont absorbé par fusion cette identité publiée sous cette URL."""
    query = (
        select(Course)
        .join(AbsorbedCourse, AbsorbedCourse.target_course_id == Course.id)
        .where(
            AbsorbedCourse.url == url,
            AbsorbedCourse.name == name,
            AbsorbedCourse.event_type == event_type,
            AbsorbedCourse.is_relay == is_relay,
            AbsorbedCourse.event_date.is_(None)
            if event_date is None
            else AbsorbedCourse.event_date == event_date,
        )
    )
    return list(db.scalars(query))

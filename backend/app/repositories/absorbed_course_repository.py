"""Identités d'épreuves absorbées par une fusion, et leur cible (#983).

La même table retient, sous une URL préfixée `renamed:`, l'identité publiée d'une
épreuve corrigée par un admin (#1898). Le préfixe la tient hors de `is_absorbed` :
ces lignes-là se rattachent à la cible au lieu d'être ignorées.
"""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.absorbed_course import AbsorbedCourse
from app.models.course import Course

_RENAMED = "renamed:"


def record(db: Session, *, absorbed: Course, target: Course) -> None:
    """Retient l'identité publiée de `absorbed`, absorbée par `target`.

    À appeler **avant** la suppression de l'absorbée : après, elle n'a plus de
    source active à nommer. Sans URL (saisie manuelle), rien ne la republiera.
    """
    if not absorbed.source_url:
        return
    db.add(
        AbsorbedCourse(
            target=target,
            url=absorbed.source_url,
            name=absorbed.name,
            event_date=absorbed.event_date,
            event_type=absorbed.event_type,
            is_relay=absorbed.is_relay,
        )
    )


def record_renamed(
    db: Session,
    course: Course,
    *,
    url: str,
    name: str,
    event_date: date | None,
    event_type: str,
    is_relay: bool,
) -> None:
    course.absorbed.append(
        AbsorbedCourse(
            url=_RENAMED + url,
            name=name,
            event_date=event_date,
            event_type=event_type,
            is_relay=is_relay,
        )
    )
    db.flush()


def renamed(course: Course) -> list[AbsorbedCourse]:
    """Les identités publiées que `course` portait avant sa correction."""
    return [row for row in course.absorbed if row.url.startswith(_RENAMED)]


def renamed_by_urls(db: Session, urls: set[str]) -> list[tuple[str, AbsorbedCourse]]:
    """`(url, ligne)` des corrections retenues sous ces URL."""
    rows = db.scalars(
        select(AbsorbedCourse).where(AbsorbedCourse.url.in_([_RENAMED + url for url in urls]))
    )
    return [(row.url.removeprefix(_RENAMED), row) for row in rows]


def repoint(db: Session, *, source: Course, target: Course) -> None:
    """Les identités absorbées par `source` passent à `target`.

    Par la relation, comme `course_source_repository.move_to` : c'est ce qui les
    retire de `source.absorbed`, sans quoi la cascade les supprimerait au
    `delete` de `source` qui suit.

    L'identité publiée d'une `source` corrigée devient absorbée, sauf si c'est
    celle de `target`, qui doit continuer à la recevoir : la ligne meurt alors
    avec `source`.
    """
    for absorbed in list(source.absorbed):
        if absorbed.url.startswith(_RENAMED):
            if (absorbed.name, absorbed.event_date, absorbed.event_type, absorbed.is_relay) == (
                target.name, target.event_date, target.event_type, target.is_relay
            ):
                continue
            absorbed.url = absorbed.url.removeprefix(_RENAMED)
        absorbed.target = target


def is_absorbed(
    db: Session,
    *,
    url: str,
    name: str,
    event_date: date | None,
    event_type: str,
    is_relay: bool,
) -> bool:
    """Vrai si une fusion a absorbé cette identité publiée sous cette URL."""
    query = (
        select(AbsorbedCourse.id)
        .where(
            AbsorbedCourse.url == url,
            AbsorbedCourse.name == name,
            AbsorbedCourse.event_type == event_type,
            AbsorbedCourse.is_relay == is_relay,
            AbsorbedCourse.event_date.is_(None)
            if event_date is None
            else AbsorbedCourse.event_date == event_date,
        )
        .limit(1)
    )
    return db.scalars(query).first() is not None

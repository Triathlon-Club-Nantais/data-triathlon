"""Retrouver sous son identité publiée une épreuve corrigée par un admin (#1898).

Sans cela, le rescrape cherche l'identité du chronométreur, ne la trouve plus et
crée un doublon. L'identité publiée est le `before` de la plus ancienne
correction `course.update`. Elle est recopiée dans `absorbed_courses`, le journal
étant purgé au bout de 12 mois (#1158).
"""
from datetime import date

from sqlalchemy.orm import Session

from app.models.course import Course
from app.repositories import (
    absorbed_course_repository,
    admin_action_log_repository,
    course_repository,
)
from app.scrapers.base import ScrapedResult


def remember_published_identity(db: Session, course: Course) -> None:
    """Sans effet si l'épreuve n'a jamais été corrigée ou l'a déjà retenue."""
    if absorbed_course_repository.renamed(course):
        return
    history = admin_action_log_repository.list_for_entity(db, entity_type="course", entity_id=course.id)
    befores = [
        entry.payload["before"]
        for entry in history
        if entry.action == "course.update" and "before" in (entry.payload or {})
    ]
    if not befores:
        return
    published = befores[-1]
    if published["event_date"]:
        published = {**published, "event_date": date.fromisoformat(published["event_date"])}
    for source in course.sources:
        absorbed_course_repository.record_renamed(db, course, url=source.url, **published)


def apply(db: Session, event_url: str, results: list[ScrapedResult]) -> None:
    """Donne aux lignes scrapées l'identité corrigée de leur épreuve.

    Posé avant tout appariement : rattrapages de lot, `get_or_create` et gardes
    du re-scrape admin n'ont alors rien à savoir des corrections.
    """
    urls = {scraped.source_url or event_url for scraped in results} - {""}
    for course in course_repository.list_by_source_urls(db, list(urls)):
        remember_published_identity(db, course)
    corrected = {
        (url, row.name, row.event_date, row.event_type, row.is_relay): row.target
        for url, row in absorbed_course_repository.renamed_by_urls(db, urls)
    }
    for scraped in results:
        course = corrected.get((
            scraped.source_url or event_url,
            course_repository.clean_name(scraped.event_name),
            scraped.event_date,
            scraped.event_type,
            bool(scraped.is_relay),
        ))
        if course is not None:
            scraped.event_name = course.name
            scraped.event_date = course.event_date
            scraped.event_type = course.event_type
            scraped.is_relay = course.is_relay


def date_was_corrected(db: Session, course: Course) -> bool:
    remember_published_identity(db, course)
    return any(row.event_date != course.event_date for row in absorbed_course_repository.renamed(course))

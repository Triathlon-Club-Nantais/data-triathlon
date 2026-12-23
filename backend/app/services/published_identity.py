"""Retrouver sous son identité publiée une épreuve corrigée par un admin (#1898)."""
from datetime import date

from sqlalchemy.orm import Session

from app.core.exceptions import DomainError
from app.models.course import Course
from app.models.course_published_identity import CoursePublishedIdentity
from app.repositories import (
    absorbed_course_repository,
    course_repository,
    participation_repository,
    published_identity_repository,
)
from app.scrapers.base import ScrapedResult

#: `(nom, date, type, relais)`, l'ordre de `uq_course_identity`.
Identity = tuple[str, date | None, str, bool]

#: Champ d'identité de `Course` → attribut de la ligne scrapée.
_ATTRIBUTES = {
    "name": "event_name",
    "event_date": "event_date",
    "event_type": "event_type",
    "is_relay": "is_relay",
}


class PublishedIdentityConflictError(DomainError):
    status_code = 409


def identity_of(course: Course | CoursePublishedIdentity) -> Identity:
    return (course.name, course.event_date, course.event_type, bool(course.is_relay))


def published_of(scraped: ScrapedResult) -> Identity:
    """L'identité publiée par la source, retenue sur la ligne avant toute réécriture."""
    if scraped.published_identity is None:
        scraped.published_identity = (
            course_repository.clean_name(scraped.event_name),
            scraped.event_date,
            scraped.event_type,
            bool(scraped.is_relay),
        )
    return scraped.published_identity


def translate(db: Session, event_url: str, results: list[ScrapedResult]) -> None:
    """Pose sur les lignes les champs corrigés de leur épreuve.

    Toujours cherché depuis l'identité publiée : l'appliquer deux fois (re-scrape
    admin, rejeu après deadlock) rend le même résultat.
    """
    if not results:
        return
    keys = [(scraped.source_url or event_url, published_of(scraped)) for scraped in results]
    matches = published_identity_repository.list_matching(
        db, urls={url for url, _ in keys}, names={identity[0] for _, identity in keys}
    )
    if not matches:
        return
    exact = {(row.url, identity_of(row)): (row, course) for row, course in matches}
    found = {key: exact.get(key) or _from_another_url(db, matches, *key) for key in dict.fromkeys(keys)}
    found.update(_reclassified(db, matches, results, keys, found))

    reached: dict[Identity, set[tuple[str, Identity]]] = {}
    corrected: set[Identity] = set()
    for scraped, key in zip(results, keys, strict=True):
        if match := found[key]:
            row, course = match
            for field in row.corrected_fields:
                setattr(scraped, _ATTRIBUTES[field], getattr(course, field))
        translated = (
            course_repository.clean_name(scraped.event_name),
            scraped.event_date,
            scraped.event_type,
            bool(scraped.is_relay),
        )
        reached.setdefault(translated, set()).add(key)
        if match:
            corrected.add(translated)
    for translated in corrected:
        published = {identity for _, identity in reached[translated]}
        if len(published) > 1:
            published = {
                identity for url, identity in reached[translated]
                if not is_ignored(db, url=url, published=identity, current=translated)
            }
        if len(published) > 1:
            names = " et ".join(sorted(f"« {identity[0]} »" for identity in published))
            raise PublishedIdentityConflictError(
                f"La source publie {names}, qui désignent toutes deux « {translated[0]} » depuis "
                "une correction. Rien n'a été enregistré."
            )


def is_ignored(db: Session, *, url: str, published: Identity, current: Identity) -> bool:
    """Vrai si une fusion a absorbé cette identité publiée (#983) et que la ligne,
    qui viserait `current`, n'est pas celle de la cible.

    Elle l'est si la cible porte aujourd'hui cette identité (#1898), sauf quand la
    source publie déjà la cible sous un autre nom : les deux classements se
    verseraient dans une seule épreuve.
    """
    name, event_date, event_type, is_relay = published
    targets = absorbed_course_repository.targets(
        db, url=url, name=name, event_date=event_date, event_type=event_type, is_relay=is_relay
    )
    return bool(targets) and not any(
        identity_of(target) == current
        and all(
            identity_of(row) == published
            for row in published_identity_repository.list_for_course(db, target.id)
            if row.url == url
        )
        for target in targets
    )


def _from_another_url(db: Session, matches: list, url: str, published: Identity):
    """Une URL ajoutée après la correction : la même identité publiée ailleurs, si
    une seule épreuve la revendique et qu'aucune ne la porte déjà sous cette URL."""
    candidates = {course.id: (row, course) for row, course in matches if identity_of(row) == published}
    if len(candidates) != 1:
        return None
    holder = course_repository.get_by_identity(db, *published)
    if holder is not None and any(source.url == url for source in holder.sources):
        return None
    return next(iter(candidates.values()))


def _reclassified(db: Session, matches: list, results: list, keys: list, found: dict) -> dict:
    """Le type publié a changé depuis la correction (heuristique de `classify`, #294).

    Reconnu seulement si le lot publie un seul type pour cette épreuve et que les
    dossards sont en majorité les siens : un autre heat de même nom reste à part.
    """
    types: dict[tuple, set[str]] = {}
    bibs: dict[tuple, set[str]] = {}
    for scraped, (url, (name, event_date, event_type, is_relay)) in zip(results, keys, strict=True):
        group = (url, name, event_date, is_relay)
        types.setdefault(group, set()).add(event_type)
        if scraped.bib_number:
            bibs.setdefault(group, set()).add(scraped.bib_number)

    reclassified = {}
    for url, published in found:
        if found[(url, published)]:
            continue
        name, event_date, event_type, is_relay = published
        group = (url, name, event_date, is_relay)
        candidates = [
            (row, course)
            for row, course in matches
            if (row.url, row.name, row.event_date, row.is_relay) == group
        ]
        if (
            len(candidates) != 1
            or len(types[group]) != 1
            or course_repository.get_by_identity(db, *published) is not None
        ):
            continue
        row, course = candidates[0]
        known = participation_repository.named_bibs_by_course(db, [course.id])[course.id]
        lines = bibs.get(group, set())
        if 2 * len(known & lines) <= max(len(known), len(lines)):
            continue
        row.event_type = event_type
        db.flush()
        if course.source_url != url:
            # Une source passive ne classe rien (#303).
            for scraped, key in zip(results, keys, strict=True):
                if key == (url, published):
                    scraped.event_type = course.event_type
        reclassified[(url, published)] = (row, course)
    return reclassified


def remember(db: Session, course: Course, previous: Identity) -> None:
    """Après une correction : `previous` est l'identité d'avant le geste.

    La première correction la retient comme publiée, pour chaque source. Un champ
    revenu à sa valeur publiée n'est plus figé.
    """
    rows = published_identity_repository.list_for_course(db, course.id)
    if not rows:
        name, event_date, event_type, is_relay = previous
        fields = {"name": name, "event_date": event_date, "event_type": event_type, "is_relay": is_relay}
        rows = [
            published_identity_repository.create(
                db, course_id=course.id, url=url, corrected_fields=[], **fields
            )
            for url in {source.url for source in course.sources}
            # Déjà revendiquée par une autre épreuve : la première la garde.
            if not published_identity_repository.exists(db, url=url, **fields)
        ]
    changed = {
        field for field, before, after in zip(_ATTRIBUTES, previous, identity_of(course), strict=True)
        if before != after
    }
    for row in rows:
        corrected = {
            field for field in changed | set(row.corrected_fields)
            if getattr(row, field) != getattr(course, field)
        }
        if corrected:
            row.corrected_fields = sorted(corrected)
        else:
            published_identity_repository.remove(db, row)
    db.flush()


def absorb(db: Session, *, absorbed: Course, target: Course) -> None:
    """Fusion : retient ce que la source publiait de `absorbed`, jamais sa correction.

    À appeler avant la suppression de l'absorbée et le déplacement de sa source.
    """
    rows = published_identity_repository.list_for_course(db, absorbed.id)
    published = {(row.url, identity_of(row)) for row in rows}
    url = absorbed.source_url
    if url and url not in {row.url for row in rows}:
        published |= {(url, identity_of(row)) for row in rows} or {(url, identity_of(absorbed))}
    for url, identity in published:
        absorbed_course_repository.record(db, target=target, url=url, identity=identity)
    published_identity_repository.delete_for_course(db, absorbed.id)

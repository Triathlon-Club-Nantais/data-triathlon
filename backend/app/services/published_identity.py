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
from app.services import course_reconciliation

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


def name_heats(db: Session, event_url: str, results: list[ScrapedResult]) -> None:
    """Rend leur libellé de manche aux lignes dont l'épreuve est connue sous ce nom.

    Une adresse de manche Breizh Chrono nomme aussi bien une épreuve au nom nu (#1140)
    qu'une épreuve qualifiée par le fan-out. À appeler avant `published_of`.
    """
    known: dict[str, set[str]] = {}
    for scraped in results:
        if scraped.heat_qualified is None:
            continue
        url = scraped.source_url or event_url
        if url not in known:
            course = course_reconciliation.find_reconcilable_course(
                db, provider=scraped.provider, source_url=url
            )
            known[url] = {row.name for row, _ in published_identity_repository.list_matching(
                db, urls={url}
            )} | ({course.name} if course else set())
        name, is_relay = scraped.heat_qualified
        if course_repository.clean_name(name) in known[url]:
            scraped.event_name, scraped.is_relay = name, is_relay
            scraped.heat_qualified = None


def translate(db: Session, event_url: str, results: list[ScrapedResult]) -> None:
    """Pose sur les lignes les champs corrigés de leur épreuve.

    Toujours cherché depuis l'identité publiée : l'appliquer deux fois (re-scrape
    admin, rejeu après deadlock) rend le même résultat.
    """
    if not results:
        return
    name_heats(db, event_url, results)
    keys = [(scraped.source_url or event_url, published_of(scraped)) for scraped in results]
    # Une URL inconnue n'est rapprochée d'aucune correction : un doublon se voit et se
    # fusionne, deux classements mélangés non.
    matches = published_identity_repository.list_matching(db, urls={url for url, _ in keys})
    if not matches:
        return
    exact = {(row.url, identity_of(row)): (row, course) for row, course in matches}
    found = {key: exact.get(key) for key in dict.fromkeys(keys)}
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
                if not absorbing_course(
                    db, url=url, published=identity, current=translated, batch=set(keys),
                    unread=results[0].missed_heats,
                )
            }
        if len(published) > 1:
            raise PublishedIdentityConflictError(
                f"La source publie {_labels(published)}, qui désignent toutes deux "
                f"« {translated[0]} » depuis une correction. Rien n'a été enregistré. Modifiez "
                "ou annulez la correction de cette épreuve, puis relancez."
            )


def _labels(identities: set[Identity]) -> str:
    """Les identités en conflit, avec type et date si le nom seul ne les distingue pas."""
    same_name = len({identity[0] for identity in identities}) < len(identities)
    labels = []
    for name, event_date, event_type, is_relay in identities:
        detail = ""
        if same_name:
            day = event_date.strftime("%d/%m/%Y") if event_date else "sans date"
            detail = f" ({event_type}, {day}{', relais' if is_relay else ''})"
        labels.append(f"« {name} »{detail}")
    return " et ".join(sorted(labels))


def absorbing_course(
    db: Session,
    *,
    url: str,
    published: Identity,
    current: Identity,
    batch: set[tuple[str, Identity]],
    unread: frozenset[tuple[str, str]],
) -> Course | None:
    """La cible d'une fusion qui fait ignorer cette ligne (#983), sinon `None`.

    Sous la source active de la cible, une ligne qui viserait la cible elle-même
    n'est ignorée que si le lot (`batch`, les couples URL et identité publiés) publie
    aussi la cible sous son identité à elle : sans cela, l'ignorer figerait
    l'épreuve (#1898). Une cible que ce lot n'a pas pu lire (`unread`, en `(nom, URL)`)
    compte comme publiée (#1910).
    """
    name, event_date, event_type, is_relay = published
    targets = absorbed_course_repository.targets(
        db, url=url, name=name, event_date=event_date, event_type=event_type, is_relay=is_relay
    )
    for target in targets:
        # Sous une autre URL que sa source active, un lot sans la cible ne prouve rien :
        # manche en échec ou en cache, import d'une seule source.
        if identity_of(target) != current or target.source_url != url:
            return target
        own = {
            (row.url, identity_of(row))
            for row in published_identity_repository.list_for_course(db, target.id)
        }
        lost = {(course_repository.clean_name(name), missed_url) for name, missed_url in unread}
        if batch & (own - {(url, published)}) or lost & {(identity[0], u) for u, identity in own}:
            return target
    return None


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

    Elle est retenue comme publiée pour chaque source qui n'a pas encore de ligne.
    Un champ revenu à sa valeur publiée n'est plus figé.
    """
    rows = published_identity_repository.list_for_course(db, course.id)
    name, event_date, event_type, is_relay = previous
    fields = {"name": name, "event_date": event_date, "event_type": event_type, "is_relay": is_relay}
    # Une source passive venue d'une fusion n'a publié que ce que la fusion a absorbé.
    foreign = {absorbed.url for absorbed in course.absorbed} - {
        absorbed.url for absorbed in course.absorbed if identity_of(absorbed) == previous
    } - {course.source_url}
    known = {row.url for row in rows}
    rows += [
        published_identity_repository.create(
            db, course_id=course.id, url=url, corrected_fields=[], **fields
        )
        for url in {source.url for source in course.sources} - known - foreign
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
        published.add((url, identity_of(absorbed)))
    for url, identity in published:
        absorbed_course_repository.record(db, target=target, url=url, identity=identity)
    published_identity_repository.delete_for_course(db, absorbed.id)

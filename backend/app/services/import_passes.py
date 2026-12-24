"""Passes d'un import autour de l'écriture des lignes, appelées par `import_persistence`.

Rattrapages de lot avant la première ligne (`prepare_batch`), repli de
classification à l'écriture des épreuves, puis Challenge et péremption d'un lot
partiel. N'importe pas `import_persistence` : le persister y arrive en argument.
"""
import logging
from collections import Counter
from dataclasses import replace

from sqlalchemy.orm import Session

from app.models.course import (
    EVENT_TYPE_ORIGIN_CLASSIFIED,
    EVENT_TYPE_ORIGIN_FALLBACK,
    EVENT_TYPE_ORIGIN_MANUAL,
    Course,
)
from app.models.participation import Participation
from app.repositories import (
    absorbed_course_repository,
    admin_action_log_repository,
    athlete_repository,
    challenge_repository,
    course_repository,
    course_source_repository,
    participation_repository,
    published_identity_repository,
)
from app.scrapers import registry
from app.scrapers.base import STATUS_FINISHER, ScrapedResult
from app.scrapers.classify import is_fallback_type
from app.scrapers.utils import to_seconds
from app.services import (
    challenge_service,
    course_reconciliation,
    mapping,
    opposition_service,
    published_identity,
)
from app.services.challenge_service import ChallengeRow

logger = logging.getLogger(__name__)


def flag_fallback(db: Session, course: Course, rows: list[Participation]) -> None:
    """Marque `fallback` l'épreuve typée par le repli triathlon, sauf si un admin l'a corrigée (#1744).

    Lue sur l'épreuve écrite, pas sur l'identité scrapée : la règle R verse un heat
    dans une épreuve d'un autre nom ou d'une autre date. Même règle que la reprise
    `c1744a8f3b6d` : les temps stockés de l'épreuve entière.
    """
    if course.event_type_origin == EVENT_TYPE_ORIGIN_MANUAL:
        return
    has_swim_and_bike = any({"swim", "bike"} <= (p.splits or {}).keys() for p in rows)
    fallback = is_fallback_type(course.event_type, course.name, has_swim_and_bike=has_swim_and_bike)
    origin = EVENT_TYPE_ORIGIN_FALLBACK if fallback else EVENT_TYPE_ORIGIN_CLASSIFIED
    course_repository.set_event_type_origin(db, course, origin)


def _date_corrected(db: Session, course: Course) -> bool:
    # Le journal est purgé à 12 mois, l'identité publiée reste (#1898).
    if any(
        "event_date" in row.corrected_fields
        for row in published_identity_repository.list_for_course(db, course.id)
    ):
        return True
    return any(
        entry.action == "course.update"
        and (entry.payload or {}).get("before", {}).get("event_date")
        != (entry.payload or {}).get("after", {}).get("event_date")
        for entry in admin_action_log_repository.list_for_entity(db, entity_type="course", entity_id=course.id)
    )


def _redate_heats(db: Session, results: list[ScrapedResult]) -> None:
    """Redate l'épreuve rapprochée par la règle R sur la date lue pour son heat (#972).

    `mapping.get_or_create_course` retrouve une épreuve Klikego par
    `(platform_event_id, heat_slug)` sans jamais réécrire sa date : sans ce
    rattrapage, un rescrape laissait les heats datés du premier jour de
    l'événement. Seule une date marquée `heat_dated` fait foi. Le repli sur la
    date d'événement (`--single-heat`, heat absent de l'index) ne réécrit rien,
    sans quoi il défairait la correction ; les deux façades Breizh Chrono, qui
    divergent sur la date (#289), n'y touchent pas non plus. Une date corrigée par
    un admin (`course.update`) est gardée (#1896).

    Posée **avant** `_reclassify_heats` et `_renumber_relay_split_ranks`, qui
    cherchent l'épreuve à la date scrapée.
    """
    dated = {
        (scraped.provider, scraped.source_url): scraped.event_date
        for scraped in results
        if scraped.heat_dated and scraped.event_date and scraped.source_url
    }
    for (provider, url), event_date in dated.items():
        course = course_reconciliation.find_reconcilable_course(
            db, provider=provider, source_url=url
        )
        if course is not None and not _date_corrected(db, course):
            course_repository.redate(db, course, event_date)


def _corrected_ids(db: Session, course_ids: list[int]) -> set[int]:
    """Les épreuves dont un admin a corrigé l'identité."""
    return admin_action_log_repository.entity_ids_with_action(
        db, action="course.update", entity_ids=course_ids
    ) | published_identity_repository.course_ids_with_identity(db, course_ids)


def _relay_heats(db: Session, results: list[ScrapedResult]) -> None:
    """Type relais l'épreuve rapprochée par la règle R dont tout le heat est relais (#1263).

    Même angle mort que `_redate_heats` : `mapping.get_or_create_course` retrouve
    l'épreuve sans réécrire son `is_relay`, que `_reidentify_heats` ne touche pas
    pour ces fournisseurs. Un heat Klikego de duos typé solo avant #1263 le
    restait, avec des participations relais sous une épreuve solo. Sens unique,
    solo vers relais : une identité déjà prise n'est pas écrasée, et une
    identité corrigée par un admin (`course.update`) est gardée.
    """
    relay: dict[tuple[str, str], bool] = {}
    for scraped in results:
        if scraped.source_url:
            key = (scraped.provider, scraped.source_url)
            relay[key] = relay.get(key, True) and bool(scraped.is_relay)
    for (provider, url), is_relay in relay.items():
        if not is_relay:
            continue
        course = course_reconciliation.find_reconcilable_course(
            db, provider=provider, source_url=url
        )
        if (
            course is None
            or course.is_relay
            or course_repository.get_by_identity(
                db, course.name, course.event_date, course.event_type, True
            )
            or _corrected_ids(db, [course.id])
        ):
            continue
        logger.info("Course %s typed relay by its source %s", course.id, url)
        course_repository.update_identity(db, course, is_relay=True)


def _reclassify_heats(db: Session, event_url: str, results: list[ScrapedResult]) -> None:
    """Aligne la classification des épreuves déjà en base sur ce scrape-ci (#294).

    Le verdict de `classify_event_type` bouge d'un scrape à l'autre — heuristique
    affinée, contexte de nom différent. L'identité étant
    `(name, event_date, event_type, is_relay)`, l'épreuve ne se retrouvait plus :
    une **seconde** `Course` naissait, et la première gardait ses résultats sous
    un sport devenu faux, indiscernable de la neuve à l'écran (Mesquer 2026, 498
    finishers classés swimrun alors que c'était un triathlon).

    **Un rattrapage de lot, et pas de ligne**, parce que le signal qui distingue
    une reclassification d'un second heat n'existe qu'au niveau du lot : une même
    URL publie légitimement N épreuves du **même nom**, à la **même date**, que
    seuls `event_type` et `is_relay` séparent — les six heats TimePulse sous
    `/epreuves/resultats/live/3232` (mesuré, cf.
    `services/course_duplicates._same_source_url`). Ligne à ligne, le second heat
    est indistinguable d'un premier heat reclassé, et le rattraper reviendrait à
    fondre deux classements réels en un. Le lot, lui, tranche : si ce scrape ne
    publie **qu'une** classification pour une clé, il n'y a pas deux heats à
    confondre.

    Rien n'est écrit quand l'URL scrapée n'est pas la source **active** de
    l'épreuve : c'est D2 (#303), la source active fait foi sur le nom, la date, et
    donc aussi sur le sport. Une passive n'alimente aucun affichage, elle ne
    classe rien.

    Le coût est d'**une lecture indexée par heat** sur le chemin nominal — celui
    où l'identité n'a pas bougé, et où il n'y a donc rien à reclasser. La jointure
    sur `course_sources` n'est payée que quand elle a bougé, c'est-à-dire presque
    jamais.
    """
    classifications: dict[tuple[str, str, object, bool], set[str]] = {}
    rows: dict[tuple[str, str, object, bool], list[ScrapedResult]] = {}
    for scraped in results:
        # Même priorité que `mapping.get_or_create_course` : le fan-out Klikego
        # (#156) donne à chaque heat sa propre URL, et c'est elle qui porte la
        # source active de l'épreuve, pas l'URL d'événement soumise.
        url = scraped.source_url or event_url
        if not url:
            continue
        identity_key = (url, scraped.event_name, scraped.event_date, bool(scraped.is_relay))
        classifications.setdefault(identity_key, set()).add(scraped.event_type)
        rows.setdefault(identity_key, []).append(scraped)

    for (url, name, event_date, is_relay), types in classifications.items():
        if len(types) != 1:
            continue
        event_type = next(iter(types))
        if course_repository.get_by_identity(db, name, event_date, event_type, is_relay):
            # L'identité visée est déjà en base : ou bien c'est l'épreuve elle-même
            # et rien n'a bougé, ou bien c'en est une autre et `uq_course_identity`
            # interdirait l'écriture de toute façon.
            continue
        course = course_repository.get_by_active_source(
            db, source_url=url, name=name, event_date=event_date, is_relay=is_relay
        )
        if course is None:
            continue
        if course.event_type_origin == EVENT_TYPE_ORIGIN_MANUAL:
            # Type corrigé à la main (#1745) : le scrape s'y rattache, il ne le réécrit pas.
            for scraped in rows[(url, name, event_date, is_relay)]:
                scraped.event_type = course.event_type
        else:
            course_repository.reclassify(db, course, event_type)


CourseIdentity = tuple[str, object, str, bool]


def _reidentify_heats(db: Session, event_url: str, results: list[ScrapedResult]) -> None:
    """Met à jour en place l'épreuve que ce scrape publie sous une autre identité (#1204, #1197).

    Le rescrape de la MEP v0.8.0 a recréé 44 épreuves à côté des anciennes, même
    URL, mêmes dossards : Wiclax ne met plus l'année dans le nom (« Triathlon de
    Vertou 2025 - Triathlon S » → « Triathlon de Vertou - Triathlon S »). Et 28
    épreuves d'équipe autrefois solo ont reçu une jumelle relais, `is_relay`
    entrant dans l'identité depuis #963.

    Comme `_reclassify_heats`, un geste de lot : une URL publie légitimement
    plusieurs heats, et une ligne seule ne dit pas si son identité est neuve ou
    déplacée. Les **dossards** tranchent : une épreuve dont cette URL est la
    source active, absente de ce scrape, et dont la majorité des dossards est
    reprise par une identité neuve (et inversement), est la même épreuve. Un
    heat ajouté à la page, aux dossards distincts, reste une épreuve neuve ; deux
    candidates à égalité ne se tranchent pas, l'import crée alors l'épreuve comme
    avant et `/admin/doublons` la signale.

    Deux exclusions. Klikego et Breizh Chrono ont la règle R (#289), qui retrouve
    déjà l'épreuve sans regarder son identité, et dont les deux façades nomment
    différemment : les renommer ferait osciller le nom à chaque bascule. Et une
    épreuve dont un admin a corrigé l'identité (`course.update`) la garde (ce qui recoupe
    `event_type_origin`, #1745, pour le seul type).
    """
    published: dict[str, dict[CourseIdentity, set[str]]] = {}
    for scraped in results:
        url = scraped.source_url or event_url
        if (
            not url
            or not scraped.event_name
            or scraped.provider in course_reconciliation.RECONCILABLE_PROVIDERS
        ):
            continue
        identity = (
            course_repository.clean_name(scraped.event_name),
            scraped.event_date,
            scraped.event_type,
            bool(scraped.is_relay),
        )
        bibs = published.setdefault(url, {}).setdefault(identity, set())
        if scraped.bib_number:
            bibs.add(scraped.bib_number)

    for url, identities in published.items():
        missing = [
            identity
            for identity, bibs in identities.items()
            if bibs
            and course_repository.get_by_identity(db, *identity) is None
            and not absorbed_course_repository.targets(
                db, url=url, name=identity[0], event_date=identity[1],
                event_type=identity[2], is_relay=identity[3],
            )
        ]
        if not missing:
            continue
        orphans = [
            course
            for course in course_repository.list_by_source_url(db, url)
            if (course.name, course.event_date, course.event_type, course.is_relay) not in identities
        ]
        corrected = _corrected_ids(db, [c.id for c in orphans])
        orphans = [course for course in orphans if course.id not in corrected]
        if not orphans:
            continue
        orphan_bibs = participation_repository.named_bibs_by_course(db, [c.id for c in orphans])
        # Une course que ce scrape n'a pas pu lire n'est pas disparue : sans cela,
        # une sœur aux mêmes dossards prendrait sa place (#1910).
        unread = {
            course_repository.clean_name(name)
            for scraped in results
            for name, _ in scraped.missed_heats
        }
        orphans = [course for course in orphans if course.name not in unread]
        for name, event_date, event_type, is_relay in missing:
            bibs = identities[(name, event_date, event_type, is_relay)]
            # La date reste hors du geste : seule une date lue par heat la réécrit
            # (`_redate_heats`, #972), un repli sur la date d'événement jamais.
            matches = [
                course
                for course in orphans
                if course.event_date == event_date
                and 2 * len(orphan_bibs[course.id] & bibs) > max(len(orphan_bibs[course.id]), len(bibs))
            ]
            if len(matches) != 1:
                continue
            (course,) = matches
            orphans.remove(course)
            logger.info(
                "Course %s re-identified by its source %s: %r -> %r (relay %s -> %s)",
                course.id, url, course.name, name, course.is_relay, is_relay,
            )
            course_repository.update_identity(
                db, course, name=name, event_date=event_date, event_type=event_type, is_relay=is_relay
            )


def _renumber_relay_split_ranks(db: Session, results: list[ScrapedResult]) -> None:
    """Renumérote `rank_overall` en 1..N quand la scission par `is_relay` a lieu (#672).

    L'identité `Course` (`name, event_date, event_type, is_relay`) scinde en
    deux épreuves une source qui n'en publie qu'une (solo + relais/duo mêlés
    dans un même « heat »). Le `rank_overall` scrapé porte alors le rang dans
    le **champ combiné** de la source — inchangé après la scission, le petit
    lot hérite d'un rang très écarté (ex. 597 pour 3 relayeurs), ce qui casse
    l'hypothèse de `services/quality.py::_rank_anomalies` (classement local
    1..N sans trou, cf. `ANOMALY_RANK_GAP`) et affiche un « trou » de
    centaines de rangs sur une fiche de 1 à 16 participants — déroutant côté
    site. Constaté sur ProLiveSport et Chronoplace, deux scrapers sans code
    partagé : la cause commune est l'identité `Course`, pas un fournisseur.

    Renuméroté ici, au point précis où le lot scrapé se répartit par
    `is_relay` — pas dans les scrapers, puisque le bug ne dépend d'aucun
    d'eux. Ne touche que les groupes réellement scindés dans **ce** lot (plus
    d'une valeur `is_relay` pour un même `(event_name, event_date,
    event_type)`) : une épreuve dont la source publie déjà un classement
    local par heat n'est pas concernée, et y toucher serait sans effet — tri
    stable sur le rang d'origine, donc déjà 1..N ne change pas.

    **Lot partiel (#764)** : une source dont le jeu de lignes rendu varie
    d'un appel à l'autre (mesuré sur ProLiveSport, cf.
    `docs/scrapers/prolivesport.md`) peut présenter un sous-groupe plus petit
    que ce qui est déjà persisté — renuméroter 1..N dessus écraserait un
    classement complet et correct par un classement partiel et faux, sans
    jamais converger. `Course.participation_count`, déjà en base au moment où
    cette fonction tourne (elle précède la persistance du lot), sert de
    garde : un sous-groupe plus petit que le compte persisté n'est pas
    renuméroté — et son `rank_overall` (le rang **combiné** de la source, pas
    encore local) est effacé plutôt que laissé tel quel, sans quoi la fusion
    prudente (`import_fields.merge_fields`, qui n'écrase que sur une valeur non vide) le
    prendrait pour un rang local légitime et écraserait le bon rang déjà en
    base. Un rescrape ultérieur au jeu complet renumérotera correctement.

    Limite acceptée : la comparaison porte sur un **compte**, pas sur
    l'ensemble des dossards. Une ligne perdue et une ligne neuve arrivant dans
    le **même** lot pour le même sous-groupe peuvent se compenser en taille —
    le lot resterait alors `>= participation_count` et se ferait renuméroter
    malgré une composition différente de celle persistée. Non traité : la
    coïncidence (perte **et** arrivée simultanées sur le même sous-groupe,
    dans le même lot) est plus étroite que le cas mesuré (#764, une ligne qui
    disparaît simplement), et `participation_count` ne peut que **descendre**
    par suppression manuelle explicite (jamais par un rescrape qui omet une
    ligne, cf. `_Persister.write_courses()`) — la garde reste donc sûre dans le cas
    dominant.
    """
    # La scission se lit sur l'identité publiée : un seul des deux côtés peut avoir
    # été renommé par un admin (#1898).
    groups: dict[tuple[str, object, str], dict[bool, list[ScrapedResult]]] = {}
    for scraped in results:
        name, event_date, event_type, is_relay = published_identity.published_of(scraped)
        groups.setdefault((name, event_date, event_type), {}).setdefault(is_relay, []).append(scraped)

    for by_relay in groups.values():
        if len(by_relay) < 2:
            continue  # pas de scission is_relay pour cette épreuve dans ce lot
        for subgroup in by_relay.values():
            name, event_date, event_type, is_relay = (
                subgroup[0].event_name, subgroup[0].event_date,
                subgroup[0].event_type, bool(subgroup[0].is_relay),
            )
            course = course_repository.get_by_identity(db, name, event_date, event_type, is_relay)
            if course is not None and len(subgroup) < course.participation_count:
                logger.warning(
                    "Renumérotation solo/relais ignorée pour la course %d %r "
                    "(%s, %s, is_relay=%s) : lot de %d ligne(s) < %d déjà persistées (#764)",
                    course.id, name, event_date, event_type, is_relay,
                    len(subgroup), course.participation_count,
                )
                for scraped in subgroup:
                    scraped.rank_overall = None
                continue
            ranked = sorted(
                (r for r in subgroup if r.rank_overall is not None),
                key=lambda r: r.rank_overall,
            )
            for local_rank, scraped in enumerate(ranked, start=1):
                scraped.rank_overall = local_rank


def _renumber_duplicate_ranks(results: list[ScrapedResult]) -> None:
    """Renumérote `rank_overall` en 1..N par temps quand la source rend un rang
    qui n'est pas global pour cette `Course` (#757, #785).

    Mesuré sur RaceResult (3 façades) : certaines épreuves publient leur champ
    de rang (`AUTORANK`) **par groupe d'affichage** — le genre, le plus
    souvent — et non pour l'épreuve entière. Deux finishers de groupes
    différents peuvent alors partager le même `rank_overall` sans qu'aucun ne
    soit réellement premier (constaté en direct : deux rangs 1, temps
    09:17:39 et 10:28:19), ce qui casse l'hypothèse de
    `services/quality.py::_rank_anomalies` (`ANOMALY_DUPLICATE_RANK`).

    **Opt-in par fournisseur** (#940) : seuls ceux qui déclarent
    `ranks_per_group` (RaceResult) sont concernés. Ailleurs un doublon est
    légitime et reste tel quel : relais RunnerBreizh (une ligne par équipier,
    rang partagé), vrais ex aequo (1, 2, 2, 4) d'une source qui ne classe pas
    strictement au `total_time` (pénalité, temps officiel contre temps puce).
    Pour eux, le finisher se lit au **statut effectif** (`mapping.derive_status`,
    celui de la persistance et de `quality`) : la plupart des scrapers laissent
    le statut d'un finisher vide, et ne le poser qu'à l'écriture laissait le lot
    vide.

    Ne touche que les groupes portant un doublon dans **ce** lot (`Counter`
    sur `rank_overall` des seuls finishers, comme
    `services/quality.py::_rank_anomalies`) : une épreuve dont le rang est
    authentiquement global n'a aucun doublon et sort inchangée. Un DNF/DNS/DSQ
    n'a normalement pas de `rank_overall` (les scrapers, RaceResult compris,
    le mettent à `None`), mais on ne s'y fie pas pour l'inclusion dans le
    lot renuméroté : seul un finisher y entre, sans quoi un rang parasite sur
    un non-finisher entrerait dans le tri par temps.

    Renumérotation par **temps croissant** (`utils.to_seconds(strict=True)`,
    un temps illisible partant en **fin** de classement plutôt qu'à `0` — le
    défaut non strict, pensé pour un cumul, promouvait à tort un temps vide
    au rang 1), et non par tri stable du rang d'origine comme
    `_renumber_relay_split_ranks` (#672) : celui-ci suppose un ordre déjà
    correct mais globalement décalé, ce qui ne tient pas ici — le rang
    d'origine mélange deux ordres indépendants (un par groupe), que seul le
    temps permet de départager.

    Appelée **avant** `_renumber_relay_split_ranks` par les deux points
    d'appel : un tri stable sur un rang déjà doublonné le laisserait tel
    quel (« déjà 1..N » d'après son propre critère), ce qui « uniquifierait »
    silencieusement le doublon avant que ce correctif-ci ait pu le détecter.
    """
    groups: dict[tuple[str, object, str, bool], list[ScrapedResult]] = {}
    for scraped in results:
        key = (
            scraped.event_name, scraped.event_date, scraped.event_type,
            bool(scraped.is_relay),
        )
        groups.setdefault(key, []).append(scraped)

    for group in groups.values():
        ranked = [
            r for r in group
            if r.rank_overall is not None
            and registry.ranks_per_group(r.provider)
            and mapping.derive_status(r).strip().lower() == STATUS_FINISHER
        ]
        rank_counts = Counter(r.rank_overall for r in ranked)
        if not any(count > 1 for count in rank_counts.values()):
            continue  # aucun doublon dans ce lot : rang déjà fiable

        def _time_key(r: ScrapedResult) -> tuple[bool, int]:
            seconds = to_seconds(r.total_time, strict=True)
            return (seconds is None, seconds or 0)

        ranked.sort(key=_time_key)
        for local_rank, scraped in enumerate(ranked, start=1):
            scraped.rank_overall = local_rank


def persist_challenges(
    db: Session, url: str, held: list[ScrapedResult], persisted: "_Persister"  # noqa: F821
) -> list[ScrapedResult]:
    """Enregistre les heats Challenge appariés (#1008) ; rend les lignes des autres.

    Après `finalize` : l'appariement lit en base les participations du jour,
    celles de ce lot comprises. Un heat qui échoue au test redevient une épreuve.
    """
    groups: dict[tuple, list[ScrapedResult]] = {}
    for scraped in held:
        groups.setdefault((scraped.event_name, scraped.event_date), []).append(scraped)
    leftovers: list[ScrapedResult] = []
    for (name, event_date), rows in groups.items():
        challenge_rows = [ChallengeRow.from_scraped(r) for r in rows]
        found = challenge_service.match(
            db, challenge_rows, event_date=event_date, masked=persisted.masked_matches(event_date)
        )
        if found is None:
            # A Challenge already known, read again without its heats: its masked youth can
            # no longer be matched by name (#1906). Keep it rather than making a race of it.
            # Without a masked line, a failed match says these are other people: a race.
            known = challenge_repository.find(
                db, name=name, event_date=event_date, source_url=rows[0].source_url or url
            )
            if known and any(
                opposition_service.is_anonymous(r.athlete.prenom, r.athlete.nom) for r in known.results
            ):
                persisted.challenges += 1
            else:
                leftovers.extend(rows)
            continue
        records = athlete_repository.get_many(db, list(found.athlete_ids.values()))
        for index, athlete_id in found.athlete_ids.items():
            record = records[athlete_id]
            if opposition_service.is_anonymous(record.prenom, record.nom):
                challenge_rows[index] = replace(challenge_rows[index], raw_data=None)
        challenge_service.save(
            db, name=name, event_date=event_date,
            source_url=rows[0].source_url or url, rows=challenge_rows, found=found,
        )
        persisted.challenges += 1
        _drop_course_twin(db, name, event_date, {r.source_url or url for r in rows}, persisted)
    return leftovers


#: Écart toléré entre un Challenge et son jumeau redaté par heat (#1196) : un
#: jour ou deux, jamais une autre édition publiée sous la même URL.
_TWIN_DAYS = 2


def _drop_course_twin(
    db: Session, name: str, event_date, urls: set[str], persisted: "_Persister"  # noqa: F821
) -> None:
    """Supprime l'épreuve qu'un import antérieur a tirée du même heat, faute
    d'épreuves sœurs à l'époque : sinon le heat compterait deux fois (#1008).

    Seule une épreuve publiée sous l'URL du heat en est le jumeau : une homonyme
    d'une autre source n'est pas supprimée par un import, `/admin/doublons` la tranche.
    La date est tolérée à `_TWIN_DAYS` près : `heat_dated` a pu redater le jumeau
    sans redater le Challenge (#1196).
    """
    for course in course_repository.list_named_with_source(db, name, urls):
        if event_date is None or course.event_date is None:
            if course.event_date != event_date:
                continue
        elif abs((course.event_date - event_date).days) > _TWIN_DAYS:
            continue
        logger.info("Course %s replaced by the challenge of the same heat: %s", course.id, name)
        candidates = athlete_repository.only_on_course(db, course.id)
        persisted._previous_athlete_ids.update(participation_repository.athlete_ids_on_course(db, course.id))
        course_repository.delete(db, course)
        db.flush()
        athlete_repository.delete_orphans_among(db, candidates)


def prepare_batch(db: Session, url: str, results: list[ScrapedResult]) -> None:
    """Les rattrapages de lot, dans leur ordre, avant la première ligne écrite."""
    published_identity.translate(db, url, results)
    _redate_heats(db, results)
    _relay_heats(db, results)
    _reclassify_heats(db, url, results)
    _reidentify_heats(db, url, results)
    _renumber_duplicate_ranks(results)
    _renumber_relay_split_ranks(db, results)


def expire_partial_batch(
    db: Session, url: str, results: list[ScrapedResult], persisted: "_Persister"  # noqa: F821
) -> None:
    """Une course manque au lot : rien de ce qui la couvre ne reste en cache (#1910)."""
    missed = {missed_url for r in results for _, missed_url in r.missed_heats}
    if not missed:
        return
    urls = {url, *missed, *(r.source_url or url for r in results)}
    for course in persisted.courses_summary():
        source = course_source_repository.get_active(db, course["id"])
        if source:
            urls.add(source.url)
    course_repository.expire_by_source_urls(db, list(urls))

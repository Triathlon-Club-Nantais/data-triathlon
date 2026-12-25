"""Fusion de deux épreuves publiées deux fois — l'aperçu (#286) et l'acte (#287).

**Pourquoi un aperçu séparé du geste.** Absorber une épreuve supprime ses
résultats ; ceux qui n'ont pas de jumeau dans la cible disparaissent jusqu'au
prochain re-scrape, et il en existe — deux chronométreurs ne publient pas les
mêmes partants (#261 relève des nombres d'athlètes différents sur la même
épreuve). La perte est assumée par l'epic #275 ; ce qui ne l'est pas, c'est
qu'elle se découvre après.

Les deux vivent ici, et le partage n'est pas une commodité : `_pair_or_400` et
`_url_already_known` sont appelés par l'un **et** par l'autre, ce qui interdit à
l'annonce et à l'acte de diverger — le refus a un seul libellé, et « la fusion
n'ajoutera aucune source » a un seul prédicat.
"""
import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.exceptions import DomainError
from app.models.course import Course
from app.models.participation import Participation
from app.repositories import (
    absorbed_course_repository,
    admin_action_log_repository,
    athlete_repository,
    challenge_repository,
    club_alias_repository,
    course_repository,
    course_source_repository,
    participation_repository,
    result_claim_repository,
    tcn_count_repository,
)
from app.services import import_fields, manual_work, published_identity, youth_anonymity
from app.services.course_locks import lock_courses_or_409
from app.services.not_found import course_or_404

logger = logging.getLogger(__name__)


def _url_already_known(db: Session, *, target: Course, absorbed: Course) -> bool:
    """L'URL de l'absorbée est-elle **déjà** une source de la cible ?

    Toutes les sources de la cible, l'active comme les passives : la forme de la
    contrainte l'impose, `UNIQUE(course_id, url)` ignore `is_active`. Une URL
    déjà connue de la cible ne peut donc pas y être repointée — la fusion
    n'ajoute aucune source, elle supprime un doublon (cas Mesquer, ids 38 et 50
    en base de dev : même URL, même provider, deux `event_type`).

    Une absorbée **sans source** — saisie à la main — rend `""`, et la chaîne
    vide n'est l'URL de personne : sans ce garde, elle partirait quand même en
    recherche, et un jour où une source porterait une URL vide, deux épreuves
    saisies à la main passeraient pour des doublons l'une de l'autre.
    """
    url = absorbed.source_url
    if not url:
        return False
    return course_source_repository.find_by_url(db, course_id=target.id, url=url) is not None


def _pair_or_400(db: Session, *, course_id: int, absorbed_id: int) -> tuple[Course, Course]:
    """Les deux épreuves d'une fusion, ou le refus — **une seule fois pour les deux
    ressources**.

    L'aperçu et l'acte partagent ce préambule pour que le refus ne puisse pas
    diverger : deux formulations d'un même « on ne fusionne pas une épreuve avec
    elle-même » finiraient par se contredire, et l'écran afficherait un message
    selon qu'il a prévisualisé ou commis.

    **Le refus passe avant les deux lectures**, donc `?absorbed_id=` égal à un
    identifiant inexistant rend 400 et non 404 : la demande est incohérente en
    elle-même, avant même de savoir si l'épreuve existe.
    """
    if course_id == absorbed_id:
        # Rien à absorber, et la fusion supprimerait la cible qu'on croit garder.
        raise DomainError("Une épreuve ne peut pas être fusionnée avec elle-même.")
    return course_or_404(db, course_id, hide_pending_only=False), course_or_404(db, absorbed_id, hide_pending_only=False)


@dataclass
class _Carry:
    """What becomes of the absorbed course's hand-typed entries."""

    moved: list[Participation] = field(default_factory=list)
    #: Pending entries the target's published result replaces.
    ceding: list[Participation] = field(default_factory=list)
    #: Published results of the target that a moved entry replaces.
    replaced: list[Participation] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)


def _plan_entries(db: Session, *, target: Course, absorbed: Course) -> _Carry:
    """The reread rules (#2112), applied to the target's results. Writes nothing."""
    plan = _Carry()
    entries = participation_repository.list_manual_entries(db, absorbed.id)
    if not entries:
        return plan
    rows = participation_repository.list_for_course(db, target.id)
    declared = {row.id for row in participation_repository.list_manual_entries(db, target.id)}
    judge = youth_anonymity.ClubYouth(db)
    aliases = club_alias_repository.canonical_map(db)
    claimed: set[int] = set()
    for entry in entries:
        youth = judge.is_youth_row(target, entry.category)
        who = import_fields.persons(entry)
        other_club = {
            row.id: import_fields.is_other_club(entry.club, row.club, aliases, youth=youth) for row in rows
        }
        twins = [
            row for row in rows
            if (entry.bib_number and row.bib_number == entry.bib_number)
            or row.athlete_id == entry.athlete_id
            or (who & import_fields.persons(row) and not other_club[row.id])
        ]
        if not twins:
            plan.moved.append(entry)
            continue
        twin = twins[0]
        same_bib = bool(entry.bib_number) and twin.bib_number == entry.bib_number
        # The public form holds a relay as its declarant alone.
        same = import_fields.same_result(entry, twin) or (
            same_bib and not entry.teammate_links
            and entry.athlete_id in {link.athlete_id for link in twin.teammate_links}
        )
        # A validated entry, or a relay an admin composed on it (#2097), outlives the published line.
        held = import_fields.is_validated_entry(entry) or bool(
            entry.teammate_links and participation_repository.is_human_attributed(db, entry.id)
        )
        reason = None
        if len(twins) > 1:
            reason = "plusieurs résultats de l'épreuve conservée peuvent lui correspondre"
        elif twin.id in claimed:
            reason = "une autre saisie désigne le même résultat"
        elif twin.id in declared or twin.is_rejected:
            reason = "l'épreuve conservée porte déjà une saisie pour ce dossard ou cette personne"
        elif youth and not (judge.club_entry(entry) and (held or judge.labels.counts_by_label(twin.club))):
            reason = "l'anonymat d'une manche jeunes empêche de les rapprocher"
        elif participation_repository.is_human_attributed(db, twin.id):
            reason = "le résultat en face a été rattaché ou composé à la main"
        elif held and twin.teammate_links and _athlete_ids([twin]) - {entry.athlete_id} - _athlete_ids([entry]):
            reason = "le résultat en face nomme des coéquipiers que la saisie ne porte pas"
        elif (
            entry.bib_number and twin.bib_number and not same_bib and twin.athlete_id != entry.athlete_id
            and not {k for k in who & import_fields.persons(twin) if not k.startswith("team:")}
        ):
            reason = "seul le nom d'équipe les rapproche, sous deux dossards différents"
        elif not same and not same_bib:
            reason = "un résultat de l'épreuve conservée ne nomme qu'en partie les mêmes personnes"
        elif not same and (not held or entry.teammate_links or twin.teammate_links):
            reason = "le résultat publié sous ce dossard désigne une autre personne ou une autre équipe"
        elif not same_bib and other_club[twin.id]:
            reason = "la même fiche porte un résultat sous un autre club"
        elif (
            not same_bib
            and twin.athlete_id != entry.athlete_id
            and not (entry.teammate_links or twin.teammate_links)
            and (entry.athlete.last_name_key, entry.athlete.first_name_key)
            == (twin.athlete.last_name_key, twin.athlete.first_name_key)
        ):
            reason = "deux fiches homonymes distinctes sont en présence"
        elif not held and entry.total_time and not (twin.total_time or twin.rank_overall):
            reason = "le résultat publié en face n'a ni temps ni rang, le temps saisi serait perdu"
        # The row that goes takes its pending claims with it.
        elif result_claim_repository.has_pending(db, twin.id if held else entry.id):
            reason = "une réclamation est en attente sur le résultat qui disparaîtrait"
        if reason:
            plan.blockers.append(f"{manual_work.name_result(judge, entry)} : {reason}.")
            continue
        claimed.add(twin.id)
        if held:
            plan.moved.append(entry)
            plan.replaced.append(twin)
        else:
            plan.ceding.append(entry)

    removed = [*plan.ceding, *plan.replaced]
    for athlete_id in _left_without_results(db, plan, absorbed=absorbed)[1]:
        row = next((r for r in removed if athlete_id in _athlete_ids([r])), None)
        if row is not None:
            plan.blockers.append(
                f"{manual_work.name_result(judge, row)} : la fiche resterait sans résultat alors qu'une "
                "validation de saison ou une autre donnée y est rattachée."
            )
    return plan


def _left_without_results(db: Session, plan: _Carry, *, absorbed: Course) -> tuple[set[int], set[int]]:
    """Sheets the merge empties, looked up over both races at once: `(purged, retained)`."""
    moved = {row.id for row in plan.moved}
    gone = [row for row in participation_repository.list_for_course(db, absorbed.id) if row.id not in moved]
    gone += plan.replaced
    return athlete_repository.left_without_results(
        db, _athlete_ids(gone) - _athlete_ids(plan.moved), {row.id for row in gone}
    )


def _athlete_ids(rows: list[Participation]) -> set[int]:
    return {row.athlete_id for row in rows} | {link.athlete_id for row in rows for link in row.teammate_links}


def _identity(db: Session, course: Course) -> dict:
    """Ce qui permet à un exploitant de reconnaître l'épreuve qu'il désigne.

    Les trois champs par lesquels les deux côtés diffèrent le plus souvent —
    `name`, `event_date`, `event_type` — sortent **tels quels**, sans
    rapprochement ni avertissement : deux libellés qui divergent sont le cas
    nominal d'une épreuve publiée deux fois, pas le signe d'une erreur de saisie.
    """
    return {
        "id": course.id,
        "name": course.name,
        "event_date": course.event_date,
        "event_type": course.event_type,
        "is_relay": course.is_relay,
        "provider": course.provider,
        "participations": participation_repository.count_for_course(db, course.id),
    }


def merge_impact(db: Session, *, course_id: int, absorbed_id: int) -> dict:
    """Ce que la fusion de `absorbed_id` dans `course_id` coûterait. **Ne modifie rien.**

    `athletes_orphaned` sort de la **même** fonction que la purge de #117
    (`athlete_repository.only_on_course`), donc de celle que #287 appellera :
    l'annonce et l'acte lisent une seule définition, et ne peuvent pas diverger à
    base constante. Entre l'aperçu et la fusion il s'écoule en revanche une
    seconde requête HTTP — un import concurrent peut faire mentir les chiffres,
    comme pour `deletion-impact`, et ce n'est pas corrigeable à coût raisonnable
    pour un geste d'administration.

    Sans saisie manuelle à reporter, le nombre de requêtes est **constant** : deux lectures
    d'épreuve, deux comptes, une agrégation à deux colonnes, une recherche d'URL. Rapprocher les
    deux classements en Python en coûterait 1811 sur la plus chargée des épreuves
    en base (#163).
    """
    target, absorbed = _pair_or_400(db, course_id=course_id, absorbed_id=absorbed_id)

    unmatched, unmatched_tcn = participation_repository.count_bibs_absent_from(
        db, course_id=absorbed.id, other_course_id=target.id
    )
    plan = _plan_entries(db, target=target, absorbed=absorbed)
    # A moved entry is not lost, though no published bib matches it.
    target_bibs = set()
    if plan.moved or plan.ceding:
        target_bibs = {row.bib_number for row in participation_repository.list_for_course(db, target.id)}
    # A ceding one is announced as such, not a second time as lost.
    saved = [row for row in [*plan.moved, *plan.ceding] if not (row.bib_number and row.bib_number in target_bibs)]
    if plan.moved or plan.ceding:
        orphaned = _left_without_results(db, plan, absorbed=absorbed)[0]
    else:
        orphaned = athlete_repository.only_on_course(db, absorbed.id)
    return {
        "target": _identity(db, target),
        "absorbed": _identity(db, absorbed),
        "participations_without_match": unmatched - len(saved),
        "tcn_participations_without_match": unmatched_tcn - sum(row.counts_for_tcn for row in saved),
        "athletes_orphaned": len(orphaned),
        "manual_entries_carried": len(plan.moved),
        "manual_entries_ceding": len(plan.ceding),
        "results_replaced": len(plan.replaced),
        "blockers": plan.blockers,
        "same_source_url": _url_already_known(db, target=target, absorbed=absorbed),
    }


def merge_courses(db: Session, *, course_id: int, absorbed_id: int, user_id: int) -> dict:
    """Absorbe `absorbed_id` dans `course_id` : l'URL rejoint la cible, la ligne meurt.

    **La fusion ne re-scrape rien, et c'est la décision qui la définit.** La cible
    garde son identité, sa source active et ses participations ; l'absorbée
    disparaît avec les siennes, et son URL rejoint la cible en **passive**. Prendre
    les données de l'autre chronométreur est un *second* geste, la bascule de #285
    — deux décisions distinctes, donc deux gestes distincts. Fondre les deux
    donnerait un geste dont personne ne pourrait prédire le classement obtenu.

    **Seule l'active de l'absorbée survit ; ses passives meurent avec elle.** Ce
    n'est pas une économie, c'est ce qui rend vraie la promesse de l'aperçu : quand
    `same_source_url` vaut vrai, l'écran annonce « aucune source ne sera ajoutée ».
    Faire suivre les passives ferait apparaître des sources non annoncées, et
    `same_source_url` — qui ne regarde que l'URL *active* de l'absorbée — deviendrait
    un prédicat faux. Les deux ressources appellent d'ailleurs le **même**
    `_url_already_known` : l'annonce et l'acte ne peuvent pas diverger à base
    constante. Une passive perdue reste rattrapable par le chemin ordinaire — la
    recoller recrée une épreuve, que #288 signale et qu'une seconde fusion rapproche.

    **L'ordre des lectures est le piège de cette fonction.** Le résumé, l'URL
    active, le compte de participations et les candidats à la purge se relèvent
    **avant** la suppression : après, l'épreuve n'a plus ni source ni résultat, la
    liste des candidats revient vide, et la purge devient un no-op qu'aucune erreur
    ne signale (même piège et même primitive qu'`admin_actions.delete_course`).

    `flush` sans `commit` : c'est la route qui clôt la transaction, ce qui rend le
    geste et sa trace indissociables — un refus n'écrit ni donnée ni entrée de
    journal (FR-015).
    """
    lock_courses_or_409(db, course_id, absorbed_id)
    target, absorbed = _pair_or_400(db, course_id=course_id, absorbed_id=absorbed_id)

    plan = _plan_entries(db, target=target, absorbed=absorbed)
    if plan.blockers:
        raise DomainError(
            "Fusion impossible sans perdre une saisie manuelle. " + " ".join(plan.blockers)
            + " Validez, refusez ou supprimez la saisie ou le résultat en cause, puis recommencez."
        )

    summary = {
        "name": target.name,
        # L'identité complète de l'absorbée, et pas seulement son identifiant : sa
        # ligne est supprimée, cette entrée est la **seule** trace qui reste d'elle.
        # Un exploitant qui relit six mois plus tard doit pouvoir dire quelle
        # épreuve a disparu, et par quelle URL la retrouver.
        "absorbed": {
            "id": absorbed.id,
            "name": absorbed.name,
            "event_date": absorbed.event_date.isoformat() if absorbed.event_date else None,
            "event_type": absorbed.event_type,
            "is_relay": absorbed.is_relay,
            "source_url": absorbed.source_url,
        },
        "participations_deleted": participation_repository.count_for_course(db, absorbed.id) - len(plan.moved),
    }
    if plan.moved:
        summary["manual_entries_carried"] = [row.id for row in plan.moved]
    for key, rows in (("manual_entries", plan.ceding), ("replaced_results", plan.replaced)):
        if rows:
            summary[key] = manual_work.describe_entries(db, rows)
    to_move = (
        None
        if _url_already_known(db, target=target, absorbed=absorbed)
        else course_source_repository.get_active(db, absorbed.id)
    )
    candidates = athlete_repository.only_on_course(db, absorbed.id)
    athlete_ids = participation_repository.athlete_ids_on_course(db, absorbed.id)
    replaced_athletes = _athlete_ids(plan.replaced)
    # A sheet on both races only is on neither one alone.
    candidates = list({*candidates, *replaced_athletes, *athlete_ids})
    for row in plan.replaced:
        participation_repository.delete(db, row)
    for row in plan.moved:
        participation_repository.update(db, row, is_relay=row.counts_as_relay, course=target)
    db.expire(absorbed, ["participations"])

    # L'URL de l'absorbée peut rester active sur ses sœurs, qui la re-scrapent
    # (#983) : son identité est retenue pour que ses lignes rejoignent la cible
    # au lieu de la recréer. Avant `move_to`, qui lui retire son URL active.
    published_identity.absorb(db, absorbed=absorbed, target=target)
    absorbed_course_repository.repoint(db, source=absorbed, target=target)
    challenge_repository.move_course_links(db, from_course_id=absorbed.id, to_course_id=target.id)
    if to_move is not None:
        course_source_repository.move_to(db, source=to_move, course=target)
    course_repository.delete(db, absorbed)
    db.flush()
    db.expire(target, ["participations"])
    course_repository.recount(db, target)
    tcn_count_repository.recompute_counts_for_tcn(
        db, athlete_ids=list({*athlete_ids, *replaced_athletes}), course_ids=[target.id]
    )
    summary["athletes_purged"] = len(athlete_repository.delete_orphans_among(db, candidates))
    summary["source_added"] = to_move is not None

    admin_action_log_repository.create(
        db,
        user_id=user_id,
        action="course.merge",
        entity_type="course",
        # Rattachée à la **survivante** : c'est la seule des deux qu'on pourra
        # encore interroger, et l'historique d'une épreuve doit porter les fusions
        # qu'elle a absorbées.
        entity_id=course_id,
        payload=summary,
    )
    logger.info(
        "Admin %s merged course %s into %s (%s participations deleted, %s athletes purged)",
        user_id,
        absorbed_id,
        course_id,
        summary["participations_deleted"],
        summary["athletes_purged"],
    )
    return {
        "target_id": course_id,
        "absorbed_id": absorbed_id,
        "participations_deleted": summary["participations_deleted"],
        "athletes_purged": summary["athletes_purged"],
        "source_added": summary["source_added"],
        "sources": course_source_repository.list_for_course(db, course_id),
    }

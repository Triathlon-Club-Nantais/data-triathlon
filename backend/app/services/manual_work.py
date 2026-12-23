"""Le travail humain qu'un geste destructif emporte sans retour (#1972, #1897).

Saisies manuelles, résultats rattachés par un admin, relais composés, réclamations
en attente : aucune source ne les republie. Le comptage avant confirmation et la
trace au journal lisent les mêmes clauses, celles du repository.
"""
from sqlalchemy.orm import Session

from app.models.athlete import Athlete
from app.models.participation import Participation
from app.repositories import athlete_repository, participation_repository, result_claim_repository


def count(db: Session, *, course_id: int | None = None) -> dict[str, int]:
    return {
        **participation_repository.count_manual_work(db, course_id=course_id),
        "pending_claims": result_claim_repository.count_pending(db, course_id=course_id),
    }


def _person(athlete: Athlete) -> dict:
    """La fiche peut être purgée par le geste : le nom reste, dans la forme que masque une opposition."""
    return {"athlete_id": athlete.id, "nom": athlete.nom, "prenom": athlete.prenom}


def _result(participation: Participation) -> dict:
    return {
        "participation_id": participation.id,
        "bib_number": participation.bib_number,
        # Sans dossard, le temps et le rang sont ce qui permet de retrouver la ligne.
        "total_time": participation.total_time,
        "rank_overall": participation.rank_overall,
        **_person(participation.athlete),
    }


def describe(db: Session, *, course_id: int) -> dict[str, list[dict]]:
    """De quoi refaire ce travail à la main, pour le journal. Les sortes absentes n'y figurent pas."""
    rows = participation_repository.list_manual_work(db, course_id)
    claims = result_claim_repository.list_pending(db, course_id=course_id)
    claimants = athlete_repository.get_many(
        db, [claim.user.athlete_id for claim in claims if claim.user.athlete_id is not None]
    )
    lost = {
        "manual_entries": [
            {
                **_result(row),
                "status": row.status,
                "was_pending_validation": row.is_pending_validation,
            }
            for row in rows["manual_entries"]
        ],
        "locked_results": [_result(row) for row in rows["locked_results"]],
        "composed_relays": [
            {**_result(row), "teammates": [_person(teammate) for teammate in row.teammates]}
            for row in rows["composed_relays"]
        ],
        "pending_claims": [
            {
                **_result(claim.participation),
                "claimed_by": _person(claimants[claim.user.athlete_id]) if claim.user.athlete_id in claimants else None,
            }
            for claim in claims
        ],
    }
    return {kind: entries for kind, entries in lost.items() if entries}

"""Le travail humain qu'un geste destructif emporte sans retour (#1972, #1897).

Saisies manuelles, résultats rattachés par un admin, relais composés, réclamations
en attente : aucune source ne les republie. Le comptage avant confirmation et la
trace au journal lisent les mêmes clauses, celles du repository.
"""
from sqlalchemy.orm import Session

from app.repositories import participation_repository, result_claim_repository


def count(db: Session, *, course_id: int | None = None) -> dict[str, int]:
    return {
        **participation_repository.count_manual_work(db, course_id=course_id),
        "pending_claims": result_claim_repository.count_pending(db, course_id=course_id),
    }

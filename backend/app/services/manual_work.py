"""Le travail humain qu'un geste destructif emporte sans retour (#1972, #1897).

Saisies manuelles, résultats rattachés par un admin, relais composés, réclamations
en attente : aucune source ne les republie. Le comptage avant confirmation et la
trace au journal lisent les mêmes clauses, celles du repository.
"""
from sqlalchemy.orm import Session

from app.models.athlete import Athlete
from app.models.participation import Participation
from app.repositories import athlete_repository, participation_repository, result_claim_repository
from app.services import youth_anonymity


def count(db: Session, *, course_id: int | None = None, keeping_entries: bool = False) -> dict[str, int]:
    kept = (
        [row.id for row in participation_repository.list_manual_entries(db, course_id)]
        if keeping_entries else []
    )
    return {
        **participation_repository.count_manual_work(db, course_id=course_id, keeping_entries=keeping_entries),
        "pending_claims": result_claim_repository.count_pending(db, course_id=course_id, excluding=kept),
    }


def name_result(judge: youth_anonymity.ClubYouth, row: Participation) -> str:
    """Un résultat tel qu'un admin le reconnaît dans un refus."""
    line = _result(judge, row)
    kind = "Saisie manuelle" if row.is_pending_validation or row.validated_at or row.evidence_url else "Résultat"
    bib = f", dossard {row.bib_number}" if row.bib_number else ""
    return f"{kind} de {f'{line['prenom']} {line['nom']}'.strip()}{bib}"


def describe_entries(db: Session, rows: list[Participation]) -> list[dict]:
    """Des résultats tels que le journal les garde."""
    judge = youth_anonymity.ClubYouth(db)
    return [
        {**_result(judge, row), "status": row.status, "was_pending_validation": row.is_pending_validation}
        for row in rows
    ]


def _person(athlete: Athlete, *, named: bool = True) -> dict:
    """La fiche peut être purgée par le geste : le nom reste, dans la forme que masque une opposition."""
    if not named:
        return {"athlete_id": athlete.id, "nom": youth_anonymity.MASKED, "prenom": ""}
    return {"athlete_id": athlete.id, "nom": athlete.nom, "prenom": athlete.prenom}


def _named(judge: youth_anonymity.ClubYouth, participation: Participation) -> dict[int, bool]:
    """Fiche par fiche : le journal ne nomme pas un jeune d'un autre club (#1906)."""
    course = participation.course
    if not judge.is_youth_row(course, participation.category):
        return {}
    return judge.stored(course, participation, club=participation.club)


def _result(judge: youth_anonymity.ClubYouth, participation: Participation) -> dict:
    return {
        "participation_id": participation.id,
        "bib_number": participation.bib_number,
        # Sans dossard, le temps et le rang sont ce qui permet de retrouver la ligne.
        "total_time": participation.total_time,
        "rank_overall": participation.rank_overall,
        **_person(
            participation.athlete,
            named=_named(judge, participation).get(participation.athlete_id, True),
        ),
    }


def describe(db: Session, *, course_id: int) -> dict[str, list[dict]]:
    """De quoi refaire ce travail à la main, pour le journal. Les sortes absentes n'y figurent pas."""
    rows = participation_repository.list_manual_work(db, course_id)
    claims = result_claim_repository.list_pending(db, course_id=course_id)
    claimants = athlete_repository.get_many(
        db, [claim.user.athlete_id for claim in claims if claim.user.athlete_id is not None]
    )
    judge = youth_anonymity.ClubYouth(db)
    lost = {
        "manual_entries": describe_entries(db, rows["manual_entries"]),
        "locked_results": [_result(judge, row) for row in rows["locked_results"]],
        "composed_relays": [
            {**_result(judge, row), "teammates": [_person(teammate) for teammate in row.teammates]}
            for row in rows["composed_relays"]
        ],
        "pending_claims": [
            {
                **_result(judge, claim.participation),
                "claimed_by": _person(claimants[claim.user.athlete_id]) if claim.user.athlete_id in claimants else None,
            }
            for claim in claims
        ],
    }
    return {kind: entries for kind, entries in lost.items() if entries}

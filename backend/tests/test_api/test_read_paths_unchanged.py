"""Réponses et comptes identiques d'une version à l'autre des lectures (#1886, #1887, #1888, #1999, #2005).

Le fichier attendu a été produit par le code d'avant ces optimisations. Ne le
régénérer (`REWRITE_GOLDEN=1`) que pour un changement de contrat voulu.
"""
import json
import os
from datetime import date
from pathlib import Path

from app.models.course import Course
from app.models.participation import Participation
from app.repositories import (
    athlete_repository,
    course_repository,
    participation_repository,
    tcn_count_repository,
    user_repository,
)
from app.services import opposition_service

_GOLDEN = Path(__file__).parents[1] / "fixtures" / "read_paths" / "golden.json"
_CLOCK_KEYS = {"created_at", "updated_at", "validated_at", "scraped_at", "last_scraped_at"}


def _clock(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _course(db, name, event_type, *, day, is_relay=False):
    return course_repository.get_or_create(
        db, name=name, event_date=date(2026, 5, day), event_type=event_type, is_relay=is_relay,
        provider="klikego", source_url=f"https://klikego.example/{day}",
    )


def _row(db, course, athlete, rank, *, club="TCN", splits=True, **fields):
    swim, bike, run = 600 + 7 * rank, 1800 + 11 * rank, 1200 + 13 * rank
    values = {
        "athlete_id": athlete.id, "course_id": course.id, "bib_number": str(rank), "club": club,
        "rank_overall": rank, "rank_gender": (rank + 1) // 2, "rank_category": (rank + 2) // 3,
        "category": "SEM" if rank % 2 else "V1M", "status": "finisher",
        "total_time": _clock(swim + bike + run + 90), "raw_data": {"nom": athlete.nom, "rank": rank},
        "splits": {"swim": _clock(swim), "t1": "00:00:45", "bike": _clock(bike), "t2": "00:00:45",
                   "run": _clock(run)} if splits else None,
    } | fields
    return participation_repository.create(db, **values)


def _seed(db):
    def athlete(index, gender=None):
        return athlete_repository.get_or_create(
            db, nom=f"NOM{index:02d}", prenom=f"Prenom{index:02d}", club="TCN",
            gender=gender or ("M" if index % 2 else "F"),
        )

    people = [athlete(i) for i in range(1, 15)]
    solo = _course(db, "Triathlon A", "triathlon-s", day=10)
    for rank, person in enumerate(people[:12], start=1):
        _row(db, solo, person, rank, club="TCN" if rank % 4 else "AUTRE CLUB")
    _row(db, solo, people[12], 13, status="DNF", rank_overall=None, total_time=None, splits=False)
    _row(db, solo, people[13], 14, is_pending_validation=True)

    relay = _course(db, "Relais B", "triathlon-s", day=11, is_relay=True)
    team = _row(db, relay, people[0], 1, is_relay=True, team_name="LES MOUETTES")
    participation_repository.replace_teammates(db, team, [people[0].id, people[1].id, people[13].id])
    _row(db, relay, people[2], 2, is_relay=True, club="AUTRE CLUB")

    trail = _course(db, "Trail C", "trail", day=12)
    for rank, person in enumerate((people[0], people[3], people[4]), start=1):
        _row(db, trail, person, rank, splits=False)
    tcn_count_repository.recompute_counts_for_tcn(db)
    admin = user_repository.create(db, email="admin@exemple.fr", display_name="Admin")
    db.commit()
    opposition_service.apply(db, admin, athlete_id=people[4].id, requested_on=date(2026, 6, 1),
                             today=date(2026, 6, 2))
    return people


def _scrub(value):
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items() if k not in _CLOCK_KEYS}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def _verdicts(db):
    db.expire_all()
    return {
        "rows": [list(r) for r in db.query(Participation.id, Participation.counts_for_tcn).order_by(Participation.id)],
        "courses": [list(r) for r in db.query(Course.id, Course.tcn_count).order_by(Course.id)],
    }


def test_read_paths_answer_as_before(client, db_session):
    people = _seed(db_session)
    urls = [
        "/participations?page_size=100",
        "/participations?scope=club&federal_only=true&page_size=100",
        *(f"/participations/{i}" for i in (1, 2, 5, 13, 15, 16, 17)),
        *(f"/courses/{i}?page_size=all" for i in (1, 2, 3)),
        f"/athletes/{people[0].id}",
        "/club/split-medians?event_type=triathlon-s",
        "/club/split-medians?event_type=triathlon-s&federal_only=true&seasons=2025",
        "/club/split-medians?event_type=triathlon-s&seasons=2024",
        "/club/split-medians?event_type=trail",
        "/stats",
        "/stats?scope=club",
        "/stats?scope=club&federal_only=true&seasons=2025",
        "/stats?scope=club&gender=F",
        "/stats?gender=M",
        "/club/last-outing?seasons=2025",
        "/club/last-outing?seasons=2025&federal_only=true",
    ]
    got = {}
    for url in urls:
        response = client.get(f"/api/v1{url}")
        got[url] = [response.status_code, _scrub(response.json())]
    got["csv"] = client.get(f"/api/v1/athletes/{people[0].id}/participations.csv").text
    got["verdicts_import"] = _verdicts(db_session)
    tcn_count_repository.recompute_counts_for_tcn(db_session, course_ids=[1])
    got["verdicts_scoped"] = _verdicts(db_session)
    tcn_count_repository.recompute_counts_for_tcn(db_session)
    got["verdicts_full"] = _verdicts(db_session)

    if os.environ.get("REWRITE_GOLDEN"):
        _GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    assert json.loads(json.dumps(got)) == json.loads(_GOLDEN.read_text())

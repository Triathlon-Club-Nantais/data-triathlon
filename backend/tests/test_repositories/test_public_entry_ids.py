"""Public entries draw the same number of ids whatever they find (#1514).

Only PostgreSQL has sequences; this runs in the `backend-postgres` CI job.
"""
from datetime import date

import pytest
from sqlalchemy import text

from app.core.identity import identity_hash
from app.repositories import opposition_repository
from app.scrapers.base import ScrapedResult
from app.services import scrape_service


def _entry(**fields) -> ScrapedResult:
    return ScrapedResult(**{
        "source_url": "", "provider": "manuel", "athlete_name": "MARTIN", "athlete_firstname": "Paul",
        "event_name": "Triathlon de Test", "event_date": date(2026, 6, 1), "event_type": "triathlon-m",
        "is_pending_validation": True, **fields,
    })


def _last_ids(db) -> tuple[int, ...]:
    return tuple(
        db.scalar(text(f"SELECT CASE WHEN is_called THEN last_value ELSE 0 END FROM {table}_id_seq"))
        for table in ("athletes", "courses", "participations")
    )


@pytest.mark.parametrize("opposed", [False, True])
def test_a_first_and_a_repeated_public_entry_draw_the_same_ids(db_session, opposed):
    if db_session.get_bind().dialect.name != "postgresql":
        pytest.skip("sequences: PostgreSQL only")
    if opposed:
        opposition_repository.create(
            db_session, identity_hash=identity_hash("MARTIN", "Paul"), requested_on=date(2026, 9, 1),
            applied_by_user_id=None,
        )
        db_session.commit()

    drawn = []
    for entry in (_entry(), _entry(), _entry(bib_number="7"), _entry(event_name="Autre triathlon")):
        before = _last_ids(db_session)
        scrape_service.save_public_entry(db_session, entry)
        drawn.append(tuple(after - start for after, start in zip(_last_ids(db_session), before, strict=True)))

    assert drawn == [(1, 1, 1)] * 4

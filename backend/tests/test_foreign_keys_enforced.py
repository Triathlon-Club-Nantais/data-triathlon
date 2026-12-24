"""Guard: without the PRAGMA, a forgotten child row passes here and fails on PostgreSQL (#1950)."""
import pytest
from sqlalchemy.exc import IntegrityError

from app.models.athlete_claim import STATUS_PENDING, AthleteClaim


def test_db_session_refuses_a_dangling_reference(db_session):
    db_session.add(AthleteClaim(user_id=999_999, athlete_id=999_999, status=STATUS_PENDING))

    with pytest.raises(IntegrityError):
        db_session.flush()

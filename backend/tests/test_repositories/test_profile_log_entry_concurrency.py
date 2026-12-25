"""A log entry retried while its first write is still open (#2115), two sessions.

Only PostgreSQL shows the behaviour; runs in the `backend-postgres` CI job.
"""
import threading
import time

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.models.organisation import Organisation
from app.models.profile_log_entry import ProfileLogEntry
from app.repositories import profile_repository


@pytest.fixture
def other_session(db_session):
    if db_session.get_bind().dialect.name != "postgresql":
        pytest.skip("concurrency: PostgreSQL only")
    session = sessionmaker(bind=db_session.get_bind())()
    # A thread stuck on a lock must fail the test, not hang the CI job at teardown.
    session.execute(text("SET lock_timeout = '10s'"))
    yield session
    session.rollback()
    session.close()


def test_the_retry_waits_for_the_first_write_and_adds_nothing(db_session, other_session):
    organisation = Organisation(name="Club", slug="club")
    db_session.add(organisation)
    db_session.flush()
    profile_id = profile_repository.create(
        db_session, organisation_id=organisation.id, first_name="Alix", last_name="Martin"
    ).id
    db_session.commit()
    entry = {"profile_id": profile_id, "text": "Bonne séance", "idempotency_key": "a" * 36}
    first_id = profile_repository.add_log_entry(db_session, **entry).id
    pid = other_session.scalar(select(func.pg_backend_pid()))
    outcome: list[object] = []

    def retry():
        try:
            outcome.append(profile_repository.add_log_entry(other_session, **entry).id)
            other_session.commit()
        except BaseException as exc:  # noqa: BLE001 — reported to the main thread
            outcome.append(exc)

    thread = threading.Thread(target=retry)
    thread.start()
    deadline = time.monotonic() + 10
    waiting = None
    while waiting != "Lock" and time.monotonic() < deadline:
        time.sleep(0.02)
        with db_session.get_bind().connect() as observer:
            waiting = observer.scalar(
                text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"), {"pid": pid}
            )
    db_session.commit()
    thread.join(timeout=15)

    assert waiting == "Lock"
    assert outcome == [first_id]
    assert db_session.scalar(select(func.count()).select_from(ProfileLogEntry)) == 1

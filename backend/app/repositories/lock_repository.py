"""Verrous consultatifs PostgreSQL de transaction (#982, #1024).

Ils remplacent le verrou en mémoire d'un seul process, qui ne voyait ni la CLI
`rescrape-db` (GitHub Actions), ni un second worker, ni les imports publics.
Tous sont des verrous **de transaction** (`pg_advisory_xact_lock`) : relâchés au
`commit` ou au `rollback`, jamais oubliés par un appelant qui lève.

Quatre espaces de clés :

- `_COURSE` : une épreuve. Pris en exclusif par tout geste qui l'écrit, en
  mode *try* pour un geste admin (refus 409 immédiat), bloquant pour un import,
  qui attend la fin du geste en cours plutôt que d'échouer.
- `_ALL_COURSES` : toutes les épreuves. Chaque verrou d'épreuve le prend en
  **partagé**, une purge `wipe_*` en exclusif : une purge et un geste sur une
  épreuve s'excluent sans poser un verrou par épreuve.
- `_IMPORT_URL` : l'URL soumise à un import, hachée par `hashtext`.
- `_CLUB_VERDICT` : le recalcul du verdict et du compteur club. Il lit les
  résultats d'autres épreuves : deux recalculs concurrents liraient chacun la
  base sans les écritures de l'autre, et laisseraient un drapeau ou un compte faux.

**Sans effet hors PostgreSQL** : la base de dev et de tests (SQLite) n'a qu'un
écrivain, et ces fonctions y réussissent toujours. Le comportement concurrent
se vérifie sur PostgreSQL (`tests/test_repositories/test_lock_repository.py`,
job CI `backend-postgres`).
"""
import contextlib
from collections.abc import Iterator

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.repositories.dialect import is_postgres

_COURSE = 1
_ALL_COURSES = 2
_IMPORT_URL = 3
_CLUB_VERDICT = 4


def bound_lock_waits(db: Session, timeout: str) -> None:
    """Borne, pour le reste de la transaction, l'attente d'un verrou de ligne
    (PostgreSQL ; sans effet ailleurs). Au-delà, l'instruction lève
    `LockNotAvailable` au lieu de suspendre la requête HTTP."""
    if is_postgres(db):
        # `SET LOCAL` n'accepte pas de paramètre lié ; `set_config(..., true)` est son équivalent.
        db.execute(select(func.set_config("lock_timeout", timeout, True)))


@contextlib.contextmanager
def _without_statement_timeout(db: Session) -> Iterator[None]:
    """Une attente de verrou consultatif dure ce que dure le geste qui le tient,
    un import de plusieurs minutes compris : elle échappe au `statement_timeout`."""
    previous = db.scalar(select(func.current_setting("statement_timeout")))
    db.execute(select(func.set_config("statement_timeout", "0", True)))
    yield
    # Pas de `finally` : après une erreur, le rollback rétablit la valeur.
    db.execute(select(func.set_config("statement_timeout", previous, True)))


def try_lock_course(db: Session, course_id: int) -> bool:
    """Verrouille une épreuve sans attendre. `False` si un autre la tient."""
    if not is_postgres(db):
        return True
    return bool(
        db.scalar(select(func.pg_try_advisory_xact_lock_shared(_ALL_COURSES, 0)))
        and db.scalar(select(func.pg_try_advisory_xact_lock(_COURSE, course_id)))
    )


def lock_course(db: Session, course_id: int) -> None:
    """Verrouille une épreuve, en attendant qu'elle se libère."""
    if not is_postgres(db):
        return
    with _without_statement_timeout(db):
        db.execute(select(func.pg_advisory_xact_lock_shared(_ALL_COURSES, 0)))
        db.execute(select(func.pg_advisory_xact_lock(_COURSE, course_id)))


def try_lock_all_courses(db: Session) -> bool:
    """Verrouille toutes les épreuves sans attendre (purges `wipe_*`)."""
    if not is_postgres(db):
        return True
    return bool(db.scalar(select(func.pg_try_advisory_xact_lock(_ALL_COURSES, 0))))


def lock_import_url(db: Session, url: str) -> None:
    """Sérialise les imports d'une même URL, entre processus (#1024)."""
    if not is_postgres(db):
        return
    with _without_statement_timeout(db):
        db.execute(select(func.pg_advisory_xact_lock(_IMPORT_URL, func.hashtext(url))))


def lock_club_verdict(db: Session) -> None:
    """Sérialise les recalculs du verdict club, jusqu'à la fin de la transaction.

    En `READ COMMITTED`, l'instruction qui suit l'obtention du verrou voit les
    écritures de la transaction qui le tenait.
    """
    if not is_postgres(db):
        return
    with _without_statement_timeout(db):
        db.execute(select(func.pg_advisory_xact_lock(_CLUB_VERDICT, 0)))

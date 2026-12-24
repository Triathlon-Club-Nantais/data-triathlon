"""The `anonymize-youth` command (#1906)."""
import json
from datetime import date

from typer.testing import CliRunner

from app.cli import app
from app.cli.commands import anonymize_youth as cmd
from app.models.athlete import Athlete
from app.repositories import athlete_repository, course_repository, participation_repository

runner = CliRunner()


def _stored_youth(sessions):
    with sessions() as db:
        course = course_repository.get_or_create(
            db, name="Tri - Poussins", event_date=date(2026, 6, 1), event_type="triathlon-xs"
        )
        athlete = athlete_repository.get_or_create(db, nom="ETRANGER", prenom="Zoe")
        participation_repository.create(
            db, athlete_id=athlete.id, course_id=course.id, bib_number="2", club="BLAIN TRI"
        )
        db.commit()


def _names(sessions):
    with sessions() as db:
        return [athlete.nom for athlete in db.query(Athlete)]


def _run(*args):
    result = runner.invoke(app, ["anonymize-youth", "--json", *args])
    assert result.exit_code == 0
    assert "ETRANGER" not in result.output
    return json.loads(result.stdout)


def test_dry_run_prints_counts_only_and_writes_nothing(base_fichier):
    sessions = base_fichier(cmd)
    _stored_youth(sessions)

    assert _run("--dry-run") == {"dry_run": True, "courses": 1, "results": 1, "athletes_deleted": 1, "athletes_kept": 0}
    assert _names(sessions) == ["ETRANGER"]


def test_it_commits_once_and_replays_without_effect(base_fichier):
    sessions = base_fichier(cmd)
    _stored_youth(sessions)

    assert _run() == {"dry_run": False, "courses": 1, "results": 1, "athletes_deleted": 1, "athletes_kept": 0}
    assert all(name.startswith("Anonyme ") for name in _names(sessions))
    assert _run() == {"dry_run": False, "courses": 0, "results": 0, "athletes_deleted": 0, "athletes_kept": 0}

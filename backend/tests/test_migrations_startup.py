"""Démarrage d'un service (#2132) : migrations d'abord, et rien de coûteux quand il n'y en a pas.

Hors du marqueur `migrations` : ces tests tournent dans la boucle locale.
"""
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml
from alembic import command
from alembic.script import ScriptDirectory

from tests.test_migrations import BACKEND_ROOT, _alembic_config, db_url  # noqa: F401, F811

RENDER_YAML = BACKEND_ROOT.parent / "render.yaml"
SERVICE = "python -m app.serve --host 0.0.0.0 --port $PORT"
# La commande d'avant, que le tableau de bord Render porte tant qu'il n'est pas changé.
PREVIOUS = "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"


def _env(**extra):
    # Les exécutables du venv d'abord : `alembic` et `python` sans passer par `uv`.
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    return {**os.environ, "PATH": path, **extra}


def _run(args, **kwargs):
    return subprocess.run(
        args, cwd=BACKEND_ROOT, env=_env(), capture_output=True, text=True, **kwargs
    )


def _start(command_line):
    """Démarre le service, l'arrête par SIGTERM dès qu'il écoute, rend sa sortie entière."""
    process = subprocess.Popen(
        ["sh", "-c", command_line.replace("0.0.0.0", "127.0.0.1")],
        cwd=BACKEND_ROOT,
        env=_env(PORT="0", PYTHONUNBUFFERED="1"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    watchdog = threading.Timer(60, os.killpg, (process.pid, signal.SIGKILL))
    watchdog.start()
    output = ""
    try:
        for line in process.stdout:
            output += line
            if "Uvicorn running" in line:
                os.killpg(process.pid, signal.SIGTERM)
        process.wait()
    finally:
        watchdog.cancel()
    return process.returncode, output


def test_render_starts_both_services_through_the_single_process_entry_point():
    services = yaml.safe_load(RENDER_YAML.read_text())["services"]

    assert [service["startCommand"] for service in services] == [f"uv run --no-sync {SERVICE}"] * 2


def _current_revision(url):
    engine = sa.create_engine(url)
    try:
        with engine.connect() as connection:
            return connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    finally:
        engine.dispose()


@pytest.mark.parametrize("command_line", [SERVICE, PREVIOUS], ids=["service", "previous"])
def test_a_pending_migration_is_applied_before_the_server_starts(db_url, command_line):  # noqa: F811
    command.upgrade(_alembic_config(), "head")
    command.downgrade(_alembic_config(), "-1")
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    assert _current_revision(db_url) != head

    _, output = _start(command_line)

    assert "Uvicorn running" in output, output
    assert output.index("[alembic.runtime.migration] Running upgrade") < output.index(
        "Started server process"
    )
    assert "Finished server process" in output, output
    assert _current_revision(db_url) == head


@pytest.mark.parametrize("command_line", [SERVICE, PREVIOUS], ids=["service", "previous"])
def test_an_up_to_date_database_is_served(db_url, command_line):  # noqa: F811
    command.upgrade(_alembic_config(), "head")

    _, output = _start(command_line)

    assert "Uvicorn running" in output, output
    assert "Running upgrade" not in output


@pytest.mark.parametrize("command_line", [SERVICE, PREVIOUS], ids=["service", "previous"])
def test_a_failed_migration_keeps_the_server_down(db_url, command_line):  # noqa: F811
    engine = sa.create_engine(db_url)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('unknown')")
    engine.dispose()

    returncode, output = _start(command_line)

    assert returncode != 0
    assert "Can't locate revision" in output, output
    assert "Started server process" not in output


def test_a_startup_with_nothing_to_migrate_imports_neither_scrapers_nor_models(db_url):  # noqa: F811
    """Alembic charge **toutes** les migrations à chaque démarrage : un import
    applicatif en tête de l'une d'elles se paie à chaque fois. Il se pose dans
    `upgrade()`."""
    command.stamp(_alembic_config(), "head")

    result = _run([
        sys.executable,
        "-c",
        "import sys; from alembic.config import main; main(['upgrade', 'head']);"
        " print(sorted(m for m in sys.modules if m.startswith(('app.scrapers', 'app.services', 'app.models'))))",
    ])

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_check_still_sees_the_models(db_url):  # noqa: F811
    """`env.py` ne saute les modèles que pour `upgrade` : sans eux, `check`
    proposerait de supprimer toutes les tables."""
    upgraded = _run(["alembic", "upgrade", "head"])
    assert upgraded.returncode == 0, upgraded.stderr

    result = _run(["alembic", "check"])

    assert result.returncode == 0, result.stdout + result.stderr

"""Démarrage d'un service (#2132) : migrations d'abord, et rien de coûteux quand il n'y en a pas.

Hors du marqueur `migrations` : ces tests tournent dans la boucle locale.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml
from alembic import command
from alembic.script import ScriptDirectory

from tests.test_migrations import BACKEND_ROOT, _alembic_config, db_url  # noqa: F401, F811

RENDER_YAML = BACKEND_ROOT.parent / "render.yaml"
SERVER = "python -c 'import pathlib; pathlib.Path(\"{marker}\").touch()'"


def _run(args, **kwargs):
    # Les exécutables du venv d'abord : `alembic` et `python` sans passer par `uv`.
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(args, cwd=BACKEND_ROOT, env=env, capture_output=True, text=True, **kwargs)


def _start(tmp_path, service_command):
    """Joue la commande de démarrage de `render.yaml`, Uvicorn remplacé par un témoin."""
    migrate, server = service_command.replace("uv run --no-sync ", "").split(" && ")
    assert server.startswith("uvicorn app.main:app")
    marker = tmp_path / "served"
    result = _run(["sh", "-c", f"{migrate} && {SERVER.format(marker=marker)}"])
    return result, marker.exists()


@pytest.fixture
def start_command():
    services = yaml.safe_load(RENDER_YAML.read_text())["services"]
    commands = {service["startCommand"] for service in services}
    assert len(commands) == 1, "production et preview démarrent différemment"
    return commands.pop()


def _current_revision(url):
    engine = sa.create_engine(url)
    try:
        with engine.connect() as connection:
            return connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    finally:
        engine.dispose()


def test_a_pending_migration_is_applied_before_the_server_starts(db_url, tmp_path, start_command):  # noqa: F811
    command.upgrade(_alembic_config(), "head")
    command.downgrade(_alembic_config(), "-1")
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    assert _current_revision(db_url) != head

    result, served = _start(tmp_path, start_command)

    assert result.returncode == 0, result.stderr
    assert served
    assert _current_revision(db_url) == head


def test_a_failed_migration_keeps_the_server_down(db_url, tmp_path, start_command):  # noqa: F811
    engine = sa.create_engine(db_url)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('unknown')")
    engine.dispose()

    result, served = _start(tmp_path, start_command)

    assert result.returncode != 0
    assert not served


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


def test_the_server_imports_its_app_with_the_collector_paused_then_frozen():
    """Le ramasse-miettes reprend après le démarrage, et PostHog n'est chargé
    qu'avec un jeton (#2132)."""
    result = _run([
        sys.executable,
        "-c",
        "import gc, sys; import app.main;"
        " print(gc.isenabled(), gc.get_freeze_count() > 0, 'posthog' in sys.modules)",
    ])

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == "True True False"

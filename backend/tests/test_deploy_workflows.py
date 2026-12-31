"""Version déployée des batches de production, et ordre des déploiements (#1929, #1931, #1933)."""
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "checkout-deployed-version.sh"


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


@pytest.fixture
def repo(tmp_path):
    """Un `main` avec un tag déployé derrière lui, et un tag posé hors de `main`."""
    work = tmp_path / "repo"
    (work / ".github" / "workflows").mkdir(parents=True)
    (work / ".github" / "workflows" / "batch.yml").write_text(
        "run: uv run python -m app.cli purge-retention\n# from app.cli import app\n", encoding="utf-8"
    )

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
             "-c", "tag.gpgsign=false", *args],
            cwd=work, check=True, capture_output=True, text=True,
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("add", ".")
    git("commit", "-qm", "deployed")
    git("tag", "v1.0.0")
    git("commit", "-qm", "not deployed", "--allow-empty")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("switch", "-qc", "side")
    git("commit", "-qm", "side", "--allow-empty")
    git("tag", "v2.0.0")
    git("switch", "-q", "main")

    # `curl` factice : rend le corps de CURL_BODY, ou échoue s'il est vide.
    fake = tmp_path / "bin" / "curl"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\n[ -n "$CURL_BODY" ] || exit 22\nprintf %s "$CURL_BODY"\n')
    fake.chmod(0o755)

    def run(body: str):
        env = os.environ | {
            "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
            "CURL_BODY": body,
            "VERSION_URL": "http://unused.invalid",
            "RUNNER_TEMP": str(tmp_path),
            "ATTEMPTS": "2",
            "DELAY_SECONDS": "0",
        }
        return subprocess.run(["bash", str(SCRIPT)], cwd=work, env=env, capture_output=True, text=True)

    run.head = lambda: git("rev-parse", "HEAD")
    run.commit = lambda ref: git("rev-parse", f"{ref}^{{commit}}")
    return run


def test_checks_out_the_deployed_tag(repo, tmp_path):
    result = repo(json.dumps({"version": "v1.0.0"}))

    assert result.returncode == 0, result.stdout + result.stderr
    assert repo.head() == repo.commit("v1.0.0")
    assert (tmp_path / "cli-commands").read_text() == "purge-retention\n"


@pytest.mark.parametrize(
    "body",
    [
        "",  # backend injoignable
        "<html>502</html>",
        "{}",
        json.dumps({"version": "dev"}),
        json.dumps({"version": "v9.9.9"}),  # tag inconnu
        json.dumps({"version": "v2.0.0"}),  # tag hors de main
        json.dumps({"version": "v1.0.0\n::add-mask::x"}),
    ],
)
def test_never_falls_back_to_main(repo, body):
    before = repo.head()

    result = repo(body)

    assert result.returncode != 0
    assert "::error::" in result.stdout
    assert not any(line.startswith("::add-mask::") for line in result.stdout.splitlines())
    assert repo.head() == before


def test_batch_selects_the_version_before_installing():
    steps = _workflow("batch.yml")["jobs"]["run"]["steps"]
    names = [step.get("name") for step in steps]

    assert names.index("Check out the deployed version") < names.index("Install dependencies")
    # `!cancelled()` seul relancerait ces étapes sur le code de `main`.
    for step in steps:
        if "app.cli" in step.get("run", "") and "!cancelled()" in step.get("if", ""):
            assert "success()" in step["if"] or "steps.install.outcome == 'success'" in step["if"] \
                or "steps.purge.outcome == 'failure'" in step["if"], step["name"]


def test_production_deployments_queue_instead_of_cancelling():
    assert _workflow("deploy.yml")["jobs"]["deploy-production"]["concurrency"] == {
        "group": "deploy-production",
        "cancel-in-progress": False,
        "queue": "max",
    }


@pytest.mark.parametrize("job", ["deploy-preview", "deploy-production"])
def test_frontend_is_built_before_the_backend_switches(job):
    scripts = "\n".join(
        step.get("run", "") for step in _workflow("deploy.yml")["jobs"][job]["steps"]
    )

    assert (
        scripts.index("vercel pull")
        < scripts.index("vercel build")
        < scripts.index("/env-vars/APP_VERSION")
        < scripts.index("$DEPLOY_HOOK&ref=")
        < scripts.index("wait-render-deploy.sh")
        < scripts.index("vercel deploy --prebuilt")
    )


def test_pages_write_and_oidc_belong_to_the_pages_deploy_job_only():
    workflow = _workflow("pages.yml")

    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["build"]["permissions"] == {"contents": "read", "pages": "read"}
    assert workflow["jobs"]["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}

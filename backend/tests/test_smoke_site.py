"""Contrôle du site publié après déploiement (#1951), contre un serveur local."""
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "smoke-site.sh"
CODE = 'x9q "a b" $(x) é'
GATE = "<h1>Accès réservé aux adhérents</h1>"
PAGES = {
    "/": "<h2>Dernières épreuves</h2>",
    "/resultats": "<p>Toutes les épreuves</p>",
    "/courses/4217": "<p>Résultats complets</p>",
    "/athletes/9731": "<h2>Toutes les épreuves</h2>",
}
API = {
    "/api/v1/courses/events?page_size=1": {"items": [{"id": 4217}]},
    "/api/v1/athletes?page_size=1": [{"id": 9731, "nom": "NOM-A-TAIRE"}],
}


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body="", headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_POST(self):
        sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.logins += 1
        if self.path == "/api/v1/site-access/session" and sent == {"password": CODE}:
            self.reply(204, headers=[("Set-Cookie", "site=open; Path=/; HttpOnly")])
        else:
            self.reply(401)

    def do_GET(self):
        self.server.paths.append(self.path)
        if self.server.cold:
            self.server.cold -= 1
            return self.reply(503)
        opened = "site=open" in self.headers.get("Cookie", "")
        if self.path in self.server.overrides:
            self.reply(*self.server.overrides[self.path])
        elif self.path == "/login":
            self.reply(200, "<div>Espace adhérent</div>")
        elif self.path in API:
            self.reply(200 if opened else 401, json.dumps(API[self.path]))
        elif self.path in PAGES:
            self.reply(200, PAGES[self.path] if opened else GATE)
        else:
            self.reply(404)


@pytest.fixture
def site(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.overrides, server.paths, server.logins, server.cold = {}, [], 0, 0
    threading.Thread(target=server.serve_forever, daemon=True).start()

    # `curl` qui note ses arguments avant de passer la main au vrai.
    shim = tmp_path / "bin" / "curl"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >>"$ARGS_LOG"\nexec {shutil.which("curl")} "$@"\n')
    shim.chmod(0o755)
    (tmp_path / "tmp").mkdir()

    def run(code: str = CODE, url: str | None = None, wait: int = 0):
        env = os.environ | {
            "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}",
            "ARGS_LOG": str(tmp_path / "args"),
            "TMPDIR": str(tmp_path / "tmp"),
            "SITE_URL": f"http://127.0.0.1:{server.server_port}/" if url is None else url,
            "SITE_ACCESS_CODE": code,
            "WAIT_SECONDS": str(wait),
            "POLL_SECONDS": "0",
            "no_proxy": "127.0.0.1",
        }
        result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
        result.output = result.stdout + result.stderr
        # Ni le code, ni un identifiant, ni un contenu de page ; le cookie est supprimé.
        for secret in ("x9q", "4217", "9731", "NOM-A-TAIRE", "<h"):
            assert secret not in result.output
        args = tmp_path / "args"
        assert not args.exists() or "x9q" not in args.read_text()
        assert not list((tmp_path / "tmp").iterdir())
        return result

    run.server = server
    yield run
    server.shutdown()
    server.server_close()


def test_checks_every_page_with_one_session(site):
    result = site()

    assert result.returncode == 0, result.output
    assert set(PAGES) | {"/login"} <= set(site.server.paths)
    assert site.server.logins == 1


def test_a_cold_start_is_retried(site):
    site.server.cold = 2

    result = site(wait=30)

    assert result.returncode == 0, result.output


@pytest.mark.parametrize("path", [*PAGES, "/login"])
def test_an_error_page_served_with_200_fails(site, path):
    # Le texte attendu figure dans les données React, pas dans le HTML rendu.
    site.server.overrides[path] = (
        200,
        "<div></div><script>Dernières épreuves Toutes les épreuves Résultats complets Espace adhérent</script>",
    )

    result = site()

    assert result.returncode == 1, result.output
    assert "::error::" in result.output
    assert "texte attendu absent" in result.output


@pytest.mark.parametrize("path", PAGES)
def test_the_code_form_instead_of_the_page_fails(site, path):
    site.server.overrides[path] = (200, GATE + PAGES[path])

    result = site()

    assert result.returncode == 1, result.output
    assert "formulaire du code au lieu de la page" in result.output


@pytest.mark.parametrize("path", [*PAGES, *API])
def test_an_http_error_fails(site, path):
    site.server.overrides[path] = (500, "<h1>NOM-A-TAIRE</h1>")

    result = site()

    assert result.returncode == 1, result.output
    assert "HTTP 500" in result.output


def test_a_truncated_page_fails(site):
    site.server.overrides["/courses/4217"] = (200, PAGES["/courses/4217"], [("Content-Length", "5000")])

    result = site()

    assert result.returncode == 1, result.output
    assert "HTTP 000" in result.output


def test_a_wrong_code_fails_without_retrying(site):
    result = site(code="x9q-faux")

    assert result.returncode == 1, result.output
    assert "HTTP 401" in result.output
    assert site.server.logins == 1


def test_without_the_secret_only_public_pages_are_checked(site):
    result = site(code="")

    assert result.returncode == 0, result.output
    assert "::warning::" in result.output
    assert site.server.paths == ["/login", "/"]
    assert site.server.logins == 0


def test_without_the_secret_a_broken_public_page_still_fails(site):
    site.server.overrides["/login"] = (500,)

    assert site(code="").returncode == 1


def test_without_a_url_nothing_is_checked(site):
    result = site(url="")

    assert result.returncode == 0, result.output
    assert "::warning::" in result.output
    assert site.server.paths == []


@pytest.mark.parametrize("job", ["deploy-preview", "deploy-production"])
def test_the_site_is_checked_after_the_frontend_is_published(job):
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8"))
    last = workflow["jobs"][job]["steps"][-1]

    assert last["run"] == ".github/scripts/smoke-site.sh"
    assert last["env"]["SITE_ACCESS_CODE"] == "${{ secrets.SITE_ACCESS_CODE }}"

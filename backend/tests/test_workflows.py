"""Invariants du workflow de batch (#47) — il détient la base de production.

Un méta-test, sur le patron de `test_core_http.py` : il ne teste pas du code
applicatif mais une **règle qui se perd à la modification suivante** si rien ne
la tient.

Pourquoi un test et non un `grep` : `grep 'run:' -A 5 | grep 'inputs\\.'` marque
en faute le bloc `env:` qui suit `run:`, c'est-à-dire précisément la forme
correcte. Le YAML lu, lui, distingue sans ambiguïté un script d'une variable
d'environnement.
"""
from pathlib import Path

import pytest

# Import direct, et **jamais** `importorskip` : ce module tient un invariant de
# sécurité, et un test qui se met en « skipped » de lui-même ne protège plus rien
# tout en restant vert. PyYAML arrive en transitif par `fastapi[standard-no-fastapi-cloud-cli]` ; s'il
# disparaissait, l'erreur de collecte est le signal voulu — la réponse est alors
# de le déclarer en dépendance, pas de rendre ce test facultatif.
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "batch.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _step_jobs(workflow: dict) -> list[dict]:
    """Les jobs qui exécutent des steps sur un runner. Un job `uses:` (l'alerte
    de #922, `notify-failure.yml`) n'en a pas : il ne voit pas la base, ne peut
    déclarer ni `environment` ni `timeout-minutes`, et le workflow appelé porte
    sa propre borne."""
    return [job for job in workflow["jobs"].values() if "uses" not in job]


def _scripts(workflow: dict) -> list[tuple[str, str]]:
    """(nom d'étape, script) pour chaque `run:` du workflow."""
    scripts = []
    for job_name, job in workflow["jobs"].items():
        for index, step in enumerate(job.get("steps", [])):
            if "run" in step:
                scripts.append((step.get("name", f"{job_name}[{index}]"), step["run"]))
    return scripts


def test_no_input_interpolated_into_a_script(workflow):
    """Aucune entrée du workflow n'atteint un script shell par substitution.

    `${{ inputs.x }}` écrit dans un `run:` est remplacé **avant** l'exécution du
    shell : une valeur portant `"; curl … | sh #` s'exécuterait avec l'accès à
    la base de production. Or ces valeurs viennent d'un fichier téléversé par un
    humain. Les entrées passent donc par `env:`, et le script ne lit que des
    variables citées.
    """
    fautifs = [
        nom
        for nom, script in _scripts(workflow)
        if "${{ inputs." in script or "${{ github.event.inputs." in script
    ]
    assert not fautifs, (
        f"Entrée interpolée dans un script : {fautifs}. "
        "La passer par `env:` et la lire citée (\"$VAR\")."
    )


def test_concurrency_forbids_two_batches_on_the_same_database(workflow):
    """Le verrou réel de FR-004 — le refus 409 de l'API ne le remplace pas.

    Ce dernier ne voit ni un lancement fait depuis l'onglet Actions, ni une
    occurrence planifiée.

    Le groupe **porte la cible** : preview et production sont deux bases, et
    faire attendre l'une pendant que l'autre travaille n'aurait aucun sens.
    """
    groupe = workflow["concurrency"]["group"]
    assert "inputs.target" in groupe, "le verrou doit être par base, pas global"
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_an_input_less_run_targets_production(workflow):
    """Une exécution planifiée ne porte aucune entrée : elle doit viser la prod.

    Le défaut de l'entrée `target` est `preview` — un lancement manuel distrait
    ne doit pas écrire chez les adhérents. Mais `schedule` ne passe aucune
    entrée : sans repli explicite, le cron nocturne hériterait de ce défaut et
    ne rafraîchirait jamais la base réelle. Panne silencieuse, découverte des
    semaines plus tard.

    Vérification textuelle faute de mieux : l'expression n'est évaluée que par
    la plateforme. C'est l'invariant qui compte, pas sa graphie.
    """
    repli = "inputs.target || 'production'"
    assert repli in workflow["concurrency"]["group"]
    for job in _step_jobs(workflow):
        assert repli in job["environment"]


def test_no_secret_read_from_a_condition(workflow):
    """`secrets` n'existe pas dans un `if:` — l'y écrire casse tout le fichier.

    La plateforme refuse alors le workflow **entier** au démarrage, avant le
    moindre step : plus de batch du tout, et un échec en 0 s qui ne dit pas ce
    qu'il reproche (runs 31162084006, 31162684474, 31163082539). Recopier le
    secret dans le `env:` du job le rend lisible par le contexte `env`, lui
    autorisé dans un `if:`.
    """
    fautifs = [
        step.get("name", f"{job_name}[{index}]")
        for job_name, job in workflow["jobs"].items()
        for index, step in enumerate(job.get("steps", []))
        if "secrets." in str(step.get("if", ""))
    ]
    assert not fautifs, (
        f"Secret lu depuis une condition : {fautifs}. "
        "Le recopier dans le `env:` du job et tester `env.NOM != ''`."
    )


def test_the_weekly_purges_and_members_sync_are_still_scheduled(workflow):
    """La purge de rétention (#1158), la relecture des licenciés (#1202) et le
    balayage des athlètes orphelins (#1271) tiennent à la planification, et rien
    d'autre ne la nomme.

    La retirer ne casse aucun test, ne rougit aucune CI, et ne se remarque
    qu'en constatant des semaines plus tard que les durées publiées ne sont plus
    tenues. C'est précisément la panne que ce test existe pour rendre bruyante.
    """
    # PyYAML lit `on:` comme le booléen `True` (norme YAML 1.1) — d'où la clé.
    declencheurs = workflow.get("on") or workflow[True]
    assert declencheurs["schedule"], "la planification hebdomadaire a disparu"
    steps = {step.get("id"): step for job in _step_jobs(workflow) for step in job["steps"]}
    for step_id in ("purge", "members"):
        assert "schedule" not in steps[step_id].get("if", ""), step_id
    # Planification seule : une reprise manuelle balaie déjà en fin de `rescrape-db`.
    assert "github.event_name == 'schedule'" in steps["orphans"]["if"]
    assert "app.cli purge-orphans" in steps["orphans"]["run"]


def test_the_weekend_digest_runs_on_the_schedule_only(workflow):
    """#1363 : le point de la semaine part du lundi planifié, et un échec Slack
    rougit le run (donc `notify-failure`) au lieu d'être avalé."""
    steps = {step.get("id"): step for job in _step_jobs(workflow) for step in job["steps"]}
    step = steps["digest"]
    assert "github.event_name == 'schedule'" in step["if"]
    assert "app.cli weekend-digest" in step["run"]
    assert step["env"]["SLACK_DIGEST_WEBHOOK_URL"] == "${{ secrets.SLACK_DIGEST_WEBHOOK_URL }}"
    assert "AUTH_REDIRECT_BASE_URL" in step["env"]
    assert "continue-on-error" not in step


def test_the_schedule_no_longer_rescrapes(workflow):
    """#1271 : la planification ne lance plus `rescrape-db` ni le géocodage.

    Le lancement manuel depuis `/admin/batches` (modes `rescrape` et `urls`)
    reste la seule voie de reprise.
    """
    steps = {step.get("id"): step for job in _step_jobs(workflow) for step in job["steps"]}
    for step_id in ("batch", "geocode"):
        assert "github.event_name != 'schedule'" in steps[step_id]["if"], step_id


def test_the_members_sync_survives_a_failed_purge(workflow):
    """Une purge en échec rougit le run ; elle ne prive pas la base de la liste des licenciés (#1202)."""
    steps = {step.get("id"): step for job in _step_jobs(workflow) for step in job["steps"]}
    condition = steps["members"]["if"]
    assert "!cancelled()" in condition
    assert "steps.purge.outcome == 'failure'" in condition
    assert "inputs.mode != 'urls'" in condition and "inputs.dry_run != true" in condition


def test_the_front_course_cache_is_purged_after_any_real_run(workflow):
    """#2009 : sans purge, la synthèse d'épreuve reste périmée après un batch."""
    step = workflow["jobs"]["run"]["steps"][-1]
    assert step["id"] == "front_cache"
    assert step["if"] == "always() && inputs.dry_run != true"
    assert step["continue-on-error"] is True
    assert step["env"]["FRONT_URL"] == "${{ secrets.AUTH_REDIRECT_BASE_URL }}"
    assert "/cache/courses" in step["run"]


def test_job_cannot_hang_forever(workflow):
    """Sans borne, une exécution coincée gèle tout lancement six heures durant."""
    for job in _step_jobs(workflow):
        assert 0 < job["timeout-minutes"] <= 120


def test_the_failure_alert_is_bounded_too():
    """Le workflow d'alerte appelé par `notify` (#922) porte sa propre borne."""
    alerte = yaml.safe_load((WORKFLOW.parent / "notify-failure.yml").read_text(encoding="utf-8"))
    for job in alerte["jobs"].values():
        assert 0 < job["timeout-minutes"] <= 10


RENDER_SLEEP = WORKFLOW.parent / "render-sleep.yml"


@pytest.fixture(scope="module")
def render_sleep_script() -> str:
    workflow = yaml.safe_load(RENDER_SLEEP.read_text(encoding="utf-8"))
    scripts = [script for _, script in _scripts(workflow) if "render_api()" in script]
    assert len(scripts) == 1, "render_api() doit être défini dans une seule étape"
    return scripts[0]


def test_render_api_does_not_retry_definitive_http_errors(render_sleep_script):
    """#919 : `--retry-all-errors` rejoue aussi un 4xx définitif.

    Le 400 « déjà éveillé » du `resume` revenait alors quatre fois, et le test
    de no-op échouait sur quatre corps concaténés. `--retry` seul ne rejoue que
    le transitoire (réseau, 408, 429, 5xx) ; `--retry-connrefused` y ajoute
    le refus de connexion, que l'option retirée couvrait.
    """
    assert "--retry-all-errors" not in render_sleep_script
    assert "--retry 3" in render_sleep_script
    assert "--retry-connrefused" in render_sleep_script


def test_resume_noop_check_reads_the_last_body(render_sleep_script):
    """#919 : la comparaison du no-op tient même si plusieurs corps arrivent."""
    assert "jq -rs 'last.message // empty'" in render_sleep_script


def test_single_heat_reaches_the_cli_in_urls_mode(workflow):
    """#2001 : un gros import d'un seul heat ne doit pas devenir un import de l'événement."""
    batch = next(
        step for job in _step_jobs(workflow) for step in job["steps"] if step.get("id") == "batch"
    )
    assert batch["env"]["SINGLE_HEAT"] == "${{ inputs.single_heat }}"
    assert '[ "$SINGLE_HEAT" = "true" ]; then args+=(--single-heat)' in batch["run"]


def test_a_failed_visitor_launch_alerts_the_team(workflow):
    """#2001 : personne ne suit ce run, contrairement à un lancement admin."""
    condition = workflow["jobs"]["notify"]["if"]
    assert "startsWith(inputs.correlation_id, 'web-')" in condition
    assert "github.event_name == 'schedule'" in condition

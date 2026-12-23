"""Commande `anonymize-youth` : reprise des manches jeunes déjà importées (#1906). Zéro logique métier."""
from dataclasses import asdict

import typer

from app.cli.reports import emit_report, render_youth_report
from app.core.database import session_scope
from app.services.youth_anonymity import anonymise_stored


def anonymize_youth(
    dry_run: bool = typer.Option(False, "--dry-run", help="Compte ce qui serait anonymisé, sans rien écrire."),
    json_output: bool = typer.Option(
        False, "--json",
        help="stdout ne contient que le JSON ; le rapport texte passe sur stderr.",
    ),
) -> None:
    """Anonymise les jeunes des autres clubs dans les résultats déjà en base et
    supprime les fiches devenues orphelines. IRRÉVERSIBLE : lancer d'abord avec
    --dry-run, et vérifier que la liste des licenciés est à jour."""
    with session_scope() as db:
        outcome = anonymise_stored(db, dry_run=dry_run)

    emit_report(render_youth_report(outcome), asdict(outcome), json_output=json_output)

"""Outillage CLI (Typer) : import de masse depuis le Google Sheet & rescrape DB.

CLI mince par-dessus les services : aucune logique de scraping ni d'accès DB
direct. Invocable depuis backend/ :
    python -m app.cli import-sheet --dry-run
    python -m app.cli rescrape-db --dry-run

⚠ CONTRAINTE DURE : **stdout doit rester parsable**. Il ne porte que le rapport
final — et, avec `--json`, rien d'autre que la ligne JSON (`… --json | jq`). Tout
le reste (progression, logs) sort sur stderr. Ne jamais appeler `setup_logging()`
sans flux ici : son défaut est stdout, et le premier `logger.warning` d'un batch
(épreuve en échec) casserait le pipe. C'est `configure_cli_logging()` qui fait foi.
"""
import logging
import sys

import typer
from sqlalchemy.exc import SQLAlchemyError

from app.cli.commands.allow_email import allow_email
from app.cli.commands.anonymize_youth import anonymize_youth
from app.cli.commands.backfill_genders import backfill_genders
from app.cli.commands.club_labels import club_labels
from app.cli.commands.delete_account import delete_account
from app.cli.commands.entra_deletions import entra_deletions
from app.cli.commands.geocode_courses import geocode_courses
from app.cli.commands.grant_role import grant_role
from app.cli.commands.import_member_emails import import_member_emails
from app.cli.commands.import_sheet import import_sheet
from app.cli.commands.purge_orphans import purge_orphans
from app.cli.commands.purge_relay_twins import purge_relay_twins
from app.cli.commands.purge_retention import purge_retention
from app.cli.commands.purge_timepulse_duplicates import purge_timepulse_duplicates
from app.cli.commands.reconcile_athletes import reconcile_athletes
from app.cli.commands.requalify_challenges import requalify_challenges
from app.cli.commands.rescrape_db import rescrape_db
from app.cli.commands.revoke_sessions import revoke_sessions
from app.cli.commands.set_site_code import set_site_code
from app.cli.commands.sync_club_members import sync_club_members
from app.cli.commands.weather_courses import weather_courses
from app.cli.commands.weekend_digest import weekend_digest
from app.core.logging import setup_logging

logger = logging.getLogger(__name__)

app = typer.Typer(help="Outillage d'import de masse et de relecture des sources.")
app.command("allow-email")(allow_email)
app.command("anonymize-youth")(anonymize_youth)
app.command("backfill-genders")(backfill_genders)
app.command("club-labels")(club_labels)
app.command("delete-account")(delete_account)
app.command("entra-deletions")(entra_deletions)
app.command("geocode-courses")(geocode_courses)
app.command("grant-role")(grant_role)
app.command("import-member-emails")(import_member_emails)
app.command("import-sheet")(import_sheet)
app.command("purge-orphans")(purge_orphans)
app.command("purge-retention")(purge_retention)
app.command("purge-relay-twins")(purge_relay_twins)
app.command("purge-timepulse-duplicates")(purge_timepulse_duplicates)
app.command("reconcile-athletes")(reconcile_athletes)
app.command("requalify-challenges")(requalify_challenges)
app.command("rescrape-db")(rescrape_db)
app.command("revoke-sessions")(revoke_sessions)
app.command("set-site-code")(set_site_code)
app.command("sync-club-members")(sync_club_members)
app.command("weather-courses")(weather_courses)
app.command("weekend-digest")(weekend_digest)


def load_counter_scope() -> None:
    """Remplit le registre de la portée des compteurs depuis la base (#95).

    Appelé par le point d'entrée `python -m app.cli` (`__main__.py`), comme
    `configure_cli_logging` et pour la même raison : remplir un registre de
    processus est le rôle du process, pas d'une bibliothèque importée.

    Sans ce chargement, `is_tcn` se prononcerait sur les
    défauts du code plutôt que sur ce qui est configuré — `club-labels`
    signalerait comme manquant un libellé déclaré depuis le panel admin.
    """
    from app.core.database import session_scope
    from app.services import counter_scope

    with session_scope() as db:
        counter_scope.load_from_db(db)


def run() -> None:
    """Exécute la commande. Une erreur SQL passe par le logger masqué : laissée à Typer,
    elle imprimerait le `DETAIL` nominatif dans les journaux publics des batches."""
    try:
        load_counter_scope()
        app()
    except SQLAlchemyError:
        logger.exception("Database error, command aborted")
        sys.exit(1)


def configure_cli_logging() -> None:
    """Logs de la CLI sur **stderr**, horodatés (utile en cron), jamais sur stdout.

    Appelé par le point d'entrée `python -m app.cli` (`__main__.py`) — pas à
    l'import du module : configurer le root logger est le rôle du process, pas
    d'une bibliothèque importée (l'API web fait de même dans `create_app()`).
    """
    setup_logging(stream=sys.stderr)


__all__ = ["app", "configure_cli_logging", "load_counter_scope", "run"]

# Les invocations de la CLI

Renvoyé depuis `backend/app/cli/AGENTS.md`.

## Les invocations, depuis `backend/`

```bash
uv run python -m app.cli import-sheet --dry-run     # import de masse (Sheet) : ce qui serait importé
uv run python -m app.cli import-sheet --limit 5     # import réel — progression en direct
uv run python -m app.cli rescrape-db --limit 10     # re-scrape la DB (force=True) ; --plain, --no-progress
uv run python -m app.cli rescrape-db --max-concurrent-hosts 8   # plus de chronométreurs en parallèle (défaut : 4)
uv run python -m app.cli rescrape-db --json | jq    # bilan machine-lisible (stdout = JSON seul)
uv run python -m app.cli rescrape-db --url <url> --url <url2>   # cible des épreuves précises
uv run python -m app.cli rescrape-db --urls-from echecs.txt     # ou « - » pour lire stdin
# rejeu des échecs, sans fichier intermédiaire ni état persistant :
uv run python -m app.cli import-sheet --json | jq -r '.failures[].url' \
  | uv run python -m app.cli rescrape-db --urls-from -
uv run python -m app.cli club-labels --like nant   # libellés club vus en base, marqués TCN ou non
uv run python -m app.cli purge-timepulse-duplicates   # épreuves timepulse d'avant #674 en double (--yes --by-email pour supprimer, #1004)
uv run python -m app.cli purge-relay-twins            # épreuves solo doublées par leur relais (--yes --by-email pour supprimer, #1195)
uv run python -m app.cli backfill-genders --json      # sexe vide des fiches, déduit de leurs résultats (--yes pour écrire, #1201)
uv run python -m app.cli reconcile-athletes --json > simulation.json   # doublons d'athlètes existants, simulés (#906)
uv run python -m app.cli reconcile-athletes --yes --by-email <adresse> --plan-from simulation.json   # applique le plan relu
uv run python -m app.cli requalify-challenges         # épreuves qui sont des classements Challenge (--yes --by-email pour convertir, #1008)
uv run python -m app.cli geocode-courses --limit 300 --json   # coordonnées des épreuves sans géocodage (carte, #975)
uv run python -m app.cli geocode-courses --course 249 --course 250   # reprend une épreuve mal placée, même déjà géocodée (#1256)
uv run python -m app.cli weather-courses --limit 500 --json   # météo du jour de course (Open-Meteo, ~600 appels/min gratuits) des épreuves géocodées, idempotente (#1370)
uv run python -m app.cli purge-retention --dry-run   # durées de conservation publiées (#1158), comptes inactifs 5 ans (#1326) ; sans --dry-run, supprime
uv run python -m app.cli delete-account --email a@b.fr   # compte refusé en 409 (#1634) : passe à blanc, puis --yes ; les références passent au compte système
uv run python -m app.cli entra-deletions --since 2026-10-01   # oid Entra à effacer à la main, avec leur commande az rest (#1635) ; --count pour le total
uv run python -m app.cli sync-club-members --json   # licenciés FFTri de la saison en cours (#1202)
uv run python -m app.cli import-member-emails --season 2026 --file export.xlsx --json   # adresses d'adhérents de l'export AssoConnect (#1334)
uv run python -m app.cli anonymize-youth               # jeunes des autres clubs déjà en base (#1906) : simulation ; --yes écrit, IRRÉVERSIBLE
uv run python -m app.cli purge-orphans               # athlètes sans résultat ni autre référence (#1271)
uv run python -m app.cli weekend-digest --dry-run   # point de la semaine écoulée pour Slack, affiché sans poster (#1363)
uv run python -m app.cli allow-email --email <adresse>              # autorise une adresse à se connecter (#170)
uv run python -m app.cli grant-role --email <adresse> --role admin   # amorce le 1er administrateur (#115)
uv run python -m app.cli revoke-sessions --all --yes                 # révocation d'urgence : ferme toutes les sessions (#169)
uv run python -m app.cli revoke-sessions --email <adresse>           # ou celles d'une adresse seulement
uv run python -m app.cli set-site-code [--code <code>]               # pose le code d'accès au site, sans SSO (#929)
```

Les quatre dernières sont les commandes d'**amorçage**, décrites une par une plus
bas ; l'ordre qui marche sur une base neuve est `allow-email` → connexion par le
navigateur → `grant-role`.

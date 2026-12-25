# « Ils préparent » : plan (#1955)

Design : `docs/superpowers/specs/2026-12-25-ils-preparent-design.md`.
Exécution : `executing-plans`. Chaque tâche commence par ses tests.

- [x] 1. `season_goals.shared_with_club` : modèle, migration, écriture (faux hors
  épreuve cible), lecture du compte, export. La fiche publique ne change pas.
- [x] 2. `services/club_upcoming_races.py` et sa requête : filtres du design
  (adulte prouvé, opposition, fiche partagée, date), regroupement, tri.
- [x] 3. `GET /club/upcoming-races`, `openapi.json`.
- [x] 4. Carte `ClubUpcomingRacesCard` sur `/club`, types et appel serveur.
- [x] 5. Case du formulaire d'objectif, après la fusion de #2198.
- [x] 6. Politique de confidentialité, guide du membre, `docs/api/`.
- [x] 7. Une seule tête Alembic après intégration de `main`.

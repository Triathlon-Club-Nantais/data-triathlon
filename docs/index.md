# Documentation data-triathlon

Application web qui centralise les résultats de compétition des membres du
Triathlon Club Nantais : on colle une URL de chronométrage, le backend scrape,
stocke, et importe tous les participants de l'épreuve.

## Sommaire

- [Workflow IA](WORKFLOW-IA.md) — Speckit et Superpowers : deux voies complètes,
  laquelle lancer, et pourquoi jamais les deux sur la même feature.
- [CI/CD](ci-cd.md) — pipelines GitHub Actions, déploiements Render et Vercel.
- [Analytics PostHog](analytics-posthog.md) — SDK frontend, cycle de vie de la
  session, catalogue des événements suivis.
- [Modèle de données](modele-donnees.md) : le cœur résultats (athlète, épreuve,
  source, participation).
- Modèle, compléments (`models/`) : [athlètes et challenges](models/athletes-et-challenges.md),
  [courses et participations](models/courses-et-participations.md),
  [sources d'une épreuve](models/sources-epreuve.md),
  [membres et comptes](models/membres-et-comptes.md),
  [rôles et droits](models/rbac.md).
- [Infrastructure Azure](infra-azure.md) — base de production PostgreSQL,
  pare-feu, contrainte budget zéro.
- [Gestion de projet](gestion-de-projet.md) — Definition of Ready, epics,
  priorité, workflow git des epics.
- API (`api/`) : [sources et fusion](api/courses-sources-fusion.md),
  [classement d'une épreuve](api/classement-epreuve.md),
  [saisies et identifiants](api/saisies-et-identifiants.md),
  [résultats en attente](api/resultats-en-attente.md),
  [fiche publique](api/fiche-publique.md),
  [compte connecté](api/compte-connecte.md),
  [bénévoles et accès au site](api/benevoles-et-acces-site.md),
  [administration](api/admin-donnees.md),
  [retours et statistiques](api/feedback-stats.md),
  [plafonds de débit](api/plafonds-de-debit.md).
- Authentification (`auth/`) : [démarrage local](auth/demarrage-local.md),
  [configuration](auth/configuration.md),
  [sessions et connexion](auth/sessions-et-connexion.md),
  [autorisation](auth/autorisation.md),
  [liste d'autorisation](auth/liste-autorisation.md),
  [groupes](auth/groupes.md),
  [adresses d'adhérents](auth/membres.md),
  [suppression de compte](auth/suppression-comptes.md).
- CLI (`cli/`) : [invocations](cli/invocations.md),
  [comptes et accès](cli/comptes-et-acces.md), [batches](cli/batches.md),
  [reprises](cli/reprises.md).
- [Boucle de tests](tests-boucle.md) : quoi lancer quand.
- [Dev multi-worktree](dev-multi-worktree.md) — plusieurs worktrees en
  parallèle : découverte de port, `.worktreeinclude`, codes de sortie.
- [RTK](rtk.md) — compresser la sortie des commandes pour les sessions d'agent :
  ce que ça rapporte vraiment, et les cas où c'est interdit.
- Frontend (`frontend/`) : une page par sujet, renvoyée depuis
  `frontend/AGENTS.md` : [accès et routes](frontend/acces-et-routes.md),
  [écrans de panne](frontend/ecrans-erreur.md),
  [back-office](frontend/back-office.md),
  [navigation](frontend/navigation.md),
  [athlète retenu](frontend/athlete-retenu.md),
  [données et cache](frontend/donnees-serveur.md),
  [import](frontend/import.md), [tableaux](frontend/tableaux.md),
  [calendrier](frontend/calendrier.md),
  [graphiques](frontend/graphiques.md),
  [en-têtes et CSP](frontend/securite-entetes.md).
- Fournisseurs de chronométrage (`scrapers/`), formes d'URL acceptées, pièges
  mesurés et vérités d'API :
  [Breizh Chrono](scrapers/breizhchrono.md),
  [Chronoplace](scrapers/chronoplace.md),
  [chronoweb](scrapers/chronoweb.md),
  [Competitor](scrapers/competitor.md),
  [Klikego](scrapers/klikego.md),
  [nextrun.fr](scrapers/nextrun.md),
  [ok-time](scrapers/oktime.md),
  [ProLiveSport](scrapers/prolivesport.md),
  [RaceResult](scrapers/raceresult.md),
  [runnerbreizh](scrapers/runnerbreizh.md),
  [Sporthive](scrapers/sporthive.md),
  [Sportinnovation](scrapers/sportinnovation.md),
  [T2Area](scrapers/t2area.md).
- Présentation du projet (Slidev) : [mode d'emploi](slides/presentation-globale/README.md),
  [diapositives](slides/presentation-globale/slides.md).

Le code source et les instructions d'installation sont sur
[le dépôt GitHub](https://github.com/Triathlon-Club-Nantais/data-triathlon).

Les specs, plans et notes de test (`docs/superpowers/`, `docs/test/`) sont des
documents de travail : ils se lisent dans le dépôt, pas sur ce site.

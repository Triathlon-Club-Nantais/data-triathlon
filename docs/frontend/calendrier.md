# Calendrier des épreuves à venir (`/calendrier`, #2023)

Renvoyé depuis `frontend/AGENTS.md`, table « Où lire quoi ».

- Source de vérité : le [site de Clément](https://tcn-calendrier-2027.cldudouyt.workers.dev/),
  lu par `GET /api/events`. Rien n'est copié en base ; veille et signalements restent chez lui.
- `lib/calendar/fetch-races.ts` (serveur) : revalidation au bout d'une heure (une entrée
  périmée est encore servie une fois, le temps d'être rafraîchie), délai de 5 s, ni cookie ni
  `serverFetch`. Flux illisible : `null`, jamais un calendrier vide.
- `lib/calendar/races.ts` : validation (entrée invalide écartée, URL https seulement), statuts
  (reprend `src/lib/status.ts` du site source : sans preuve, date et lien, « non vérifié »),
  filtres, export `.ics` (mêmes UID que celui du site source).
- Recherche, filtres et vue sont dans l'adresse (`q`, `departement`, `discipline`, `inscriptions`,
  `vue=carte`, #2179), lus à l'ouverture et écrits par `replaceState` avec l'état d'historique
  existant : Next n'y voit pas de navigation. Une valeur qu'aucune épreuve ne porte est ignorée.
- `app/calendar/races/route.ts` : `GET /calendar/races` rend les `Race` de `fetchRaces()`, 503 sans
  corps si le flux est illisible. Sans garde d'accès (flux public à sa source, aucune donnée du club).
  Lue par `lib/queries/calendar.ts` dans trois cas : ouverture de la recherche d'épreuve cible,
  arrivée par `?epreuve=` (`SeasonGoals.tsx`, #2036), objectif à venir ou en attente qui porte un identifiant du
  calendrier (`GoalRaceStatus.tsx`, #2173). Mon espace sans tel objectif ne la lit pas.
- `GoalRaceStatus.tsx` (carte de l'objectif majeur et onglet Objectifs, jamais la fiche publique) :
  état des inscriptions par `statusLabel`, « S'inscrire », date changée. L'objectif ne prend la
  nouvelle date que sur un geste. Lu aussi après la date de l'objectif, pour signaler un report
  ou une annulation plutôt que d'attendre des résultats. Calendrier en panne ou épreuve absente du flux : rien ne s'affiche.
- `components/calendar/RecentRaces.tsx` (page d'ajout, #2309) : épreuves des 14 jours avant aujourd'hui,
  lues côté serveur sous `Suspense`, avec un lien vers `/resultats` de la veille au lendemain. Aucun
  rapprochement avec les épreuves en base. Calendrier en panne ou fenêtre vide : rien ne s'affiche.
- « En faire mon objectif » (#2174) mène à `/mon-espace?onglet=objectifs&epreuve=<id>`, compte
  rattaché et épreuve de la saison en cours non annulée (`goalCandidates`). `SeasonGoals` relit
  l'épreuve par son identifiant, ouvre le formulaire puis retire le paramètre. Une épreuve déjà visée
  est montrée à la place : même identifiant, ou même date et même nom pour un objectif sans
  identifiant (#2203).
- L'identifiant d'une épreuve vient du site source : il est opaque, jamais découpé ni interprété.
  Un objectif le garde dans `calendar_race_id`.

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

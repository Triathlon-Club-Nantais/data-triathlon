# Fiche publique d'un athlète

Renvoyé depuis `backend/app/api/AGENTS.md`.

## `public_page` de `GET /athletes/{id}` (#1692)

Champ additif `{hidden, links, goal, pinned_participation_id}`, neutre (`[]`, `[]`,
`null`, `null`) sans réglage, sans compte rattaché et sur une fiche anonyme
(`opposition_service.is_anonymous`). `hidden` ⊂ `best_times`, `progression`,
`comparison` : un bloc est masqué dès qu'**un** compte rattaché le masque. Liens,
objectif public et résultat épinglé ne sortent que pour **exactement un** compte
rattaché. L'épingle est revérifiée à la lecture contre les résultats **validés**
de la réponse (la FK est inerte en SQLite) : réattribué, anonymisé, supprimé ou
en attente, il disparaît sans trace, même pour un bénévole.

## `GET /club/upcoming-races` (#1955)

« Ils préparent », sur la page Club : les épreuves cibles à venir dont l'objectif
porte `shared_with_club`, consentement distinct de `public`. Regroupées par date et
par nom (casse, accents et ponctuation ignorés), relues à chaque appel. N'y figurent
jamais : une personne opposée, une fiche rattachée à plusieurs comptes, un mineur. Sans
date de naissance, il faut une catégorie adulte sur un résultat validé hors relais ;
sans preuve, la fiche est écartée. Ni temps visé ni « majeur » dans la réponse.

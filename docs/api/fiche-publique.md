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
jamais : une personne opposée, une fiche rattachée à plusieurs comptes ou qui porte un
libellé d'équipe, un mineur. Une date de naissance de mineur écarte la fiche, qu'elle
vienne d'elle, de la demande d'adhésion du compte ou d'un profil de la section jeunes au
même nom. Sans date sur la fiche, il faut une catégorie adulte sur un résultat validé (ni
relais, ni épreuve jeune, ni duo parent et enfant) et aucune catégorie jeune, cadet ou
junior ; sans preuve, la fiche est écartée. Le front lit la route sans cache. Ni temps visé ni « majeur » dans la réponse.

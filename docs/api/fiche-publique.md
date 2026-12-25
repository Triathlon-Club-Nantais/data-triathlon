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
jamais : un compte qui n'est plus adhérent (`membership.is_member`), une personne
opposée, une fiche rattachée à plusieurs comptes ou qui porte un
libellé d'équipe, un mineur. Une date de naissance de mineur écarte la fiche, qu'elle
vienne d'elle, de la demande d'adhésion du compte (en attente ou refusée) ou d'un profil
de la section jeunes au même nom, variantes de fusion comprises ; un profil sans date
l'écarte aussi. Sans date sur la fiche, il faut une catégorie adulte sur un résultat
validé (ni relais, ni duo parent et enfant), et aucun résultat dans une épreuve jeune, cadet ou junior, ni
sous un libellé non reconnu comme adulte (`club_upcoming_races._is_adult_label`), relais
et saisies en attente compris. Un nouveau libellé adulte s'ajoute là : tant qu'il manque,
il cache un adulte, jamais l'inverse. Le front lit la route sans cache. Ni temps visé ni « majeur » dans la réponse.

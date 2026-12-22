# Le compte connecté (`/auth/me`) et les groupes

Renvoyé depuis `backend/app/api/AGENTS.md`.

`GET /auth/me` rend en plus `permissions`, `roles` et `groups` (#197), **sans
exiger de pouvoir** : elle ne porte que sur soi. C'est la contrepartie de
`GET /admin/permissions`, qui exige `roles:read` — non par secret, les codes
vivant dans un dépôt public, mais parce que son seul usage est de composer un
rôle.

Elle rend aussi `can_administer` (#1109) et `can_supervise` (#1297), ajouts
additifs. Le critère vit dans le catalogue, pas dans le front : `Permission.kind`
(`administration` par défaut, `supervision`, `consultation`) remplace l'ancien
marqueur `consultation=True`. `can_administer` est vrai si la session porte un
pouvoir `administration` ; `can_supervise` se dérive des pouvoirs
`kind="supervision"` (jeunes, validation des crédits bénévoles), qui ne comptent
plus pour `can_administer`. Un code inconnu ne compte pour aucun des deux
(`permissions.administers`, `permissions.supervises`). Les gardes `/admin` et
`/encadrement` lisent ces drapeaux ; un nouveau pouvoir se classe en posant
`kind`, sans toucher au front. Le callback SSO mène au premier espace ouvert
(`/admin`, sinon `/encadrement`, sinon `/`). Le front les lit sans
repli, et l'ancien front ne connaît pas `/encadrement` : backend et front sortent
**ensemble** (#1297). Backend seul, un compte jeunes seul est refusé à l'ancien
`/admin/jeunes` et le callback SSO l'envoie vers un `/encadrement` en 404 ; front
seul, `can_supervise` est indéfini et `/encadrement` refuse tout le monde.

`GET /auth/me/teammates` (#1701), `GET /auth/me/volunteer-actions` (#1696),
`GET /auth/me/identities` (#1663) et `GET /auth/me/team-results` (#1773) ne portent, comme `GET /auth/me`, que sur soi : liste vide quand aucun athlète
n'est rattaché à son compte ; la seconde rend `MyVolunteerActionOut`, sans
identité de fiche ni auteur de la déclaration. `GET /auth/me/volunteer-declarations`
(#1672) rend l'autre face : les déclarations **faites par le compte**
(`declared_by_user_id`), tous statuts, pour toute fiche, avec le nom de la fiche
créditée ; elle ne dépend pas d'un rattachement.

`POST /auth/me/opposition` et sa prévisualisation (#1673) ne visent que la fiche rattachée à la session ; sans fiche, `403` ; `409` quand le nom est partagé avec une autre personne connue du club, qui doit alors écrire au club.

**Les sept ressources de `/admin/groups` (#197) n'ajoutent aucun mécanisme.**
Elles reprennent `require_permission` à l'identique, route par route, et se
classent d'elles-mêmes dans le filet d'inventaire par la règle du préfixe — ni
`test_public_routes_still_open.py` ni `test_permissions_catalogue.py` n'ont eu à
bouger. Un groupe **n'accorde rien** : la garde ne les lit jamais, et
`tests/test_auth/test_groups_grant_nothing.py` l'établit par AST.

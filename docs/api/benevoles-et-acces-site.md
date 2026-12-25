# Page bénévoles et mot de passe du site

Renvoyé depuis `backend/app/api/AGENTS.md`.

## Page bénévoles

**Exception par pouvoir (#1272)** : un connecté qui détient
`benevole_access:manage` (superutilisateur compris) passe sans le cookie, ses
écritures journalisées à **son** `user_id` (`volunteer_access.actor_user_id`).
Tout autre appelant garde le même 401, jamais un 403. La garde rend donc
`User | None` ; les écritures la prennent en paramètre, les lectures en
`dependencies=`. Le client des tests `tests/test_api/` porte une session
superutilisateur : `test_volunteers_api.py` la retire pour éprouver le bénévole.
Le front masque à cet admin « Se déconnecter » de la page ; en
contrepartie `POST /auth/logout` efface aussi le cookie bénévoles, qui sinon
survivrait à sa déconnexion sur un poste partagé.
`specs/20261009-161930-benevole-sso-bypass/`.

**Le mot de passe est géré depuis le back-office, plus une variable
d'environnement** (`specs/20260815-173645-admin-mdp-benevoles/`) : trois
routes sous `admin_volunteer_access.py`, gardées par le pouvoir dédié
`benevole_access:manage` (`GET`/`PUT /admin/benevoles/access`,
`POST /admin/benevoles/access/generate`), lisent et écrivent la table
`benevole_access_config` — une seule ligne à tout instant, absence = accès
non configuré (fail-closed). Stocké **haché et salé** (`hashlib.scrypt`,
jamais en clair, jamais récupérable), avec un `session_secret` distinct qui
sert de clé au cookie signé HMAC-SHA256 : ce n'est plus le mot de passe lui-
même qui signe le cookie (research.md §D2 de cette dernière feature), ce qui
permet de préserver la propriété d'#271 — changer le mot de passe invalide
tous les cookies d'un coup (seule révocation retenue, aucune identité
individuelle à révoquer) — sans jamais avoir besoin de relire le mot de passe
en clair. `services/volunteer_access.replace_password` est le seul point
d'écriture des trois champs secrets, toujours ensemble.
Le cookie expire aussi **côté serveur** 30 jours après la connexion, sans renouvellement
(`volunteer_access.VOLUNTEER_SESSION_TTL_SECONDS`, #1534), lus sur son
horodatage signé : posé sans `max_age`, il survivait sinon à toute
restauration de session du navigateur.

Deux d'entre elles délèguent à `admin_actions.update_course`/
`.reassign_participation` (déjà livrées pour `/admin/*`) sous le `user_id`
d'un **compte système** (« Bénévoles (accès partagé) », seedé par migration,
jamais par le code applicatif) — `AdminActionLog.user_id` est une FK `NOT
NULL`, et il n'y a pas d'identité individuelle à y mettre (sauf admission
par pouvoir, ci-dessus). **Quatre sont une
logique neuve** (#437) : `validate_participation`
(`is_pending_validation → false`), `reject_participation`/
`unreject_participation` (bascule `is_rejected`, jamais `is_pending_validation`
— cf. `app/models/participation.py`), et `update_participation_fields`
(dossard/place/club/catégorie, conflit de dossard détecté par lecture
préalable). Les deux routes restantes, `GET /benevoles/queue` et
`GET /benevoles/rejected`, lisent directement le repository sans passer par
`admin_actions` ; ni l'une ni l'autre ne filtre par club ou par portée : les
bénévoles valident les saisies de tous les clubs, pas seulement du leur.

**La neuvième est `GET /benevoles/athletes`** (revue de #513) — recherche
d'athlètes par nom, rendue en `AthleteBrief`, plafonnée à 20 résultats. C'est le
jumeau volontaire de `GET /athletes` : la réattribution d'une participation
(`ParticipationPanel`) a besoin de chercher un athlète, mais la page bénévoles
est une route sœur du groupe gardé côté front et un bénévole n'a que le mot de
passe **bénévoles**, jamais celui du site. Exempter `athletes` de
`require_site_access` aurait rouvert toute la recherche d'athlètes à l'anonyme ;
une route sous `/benevoles/` la garde derrière la garde que le bénévole possède
déjà. Elle rend `AthleteBrief`, donc sans `birth_date`.

**La dixième est `GET /benevoles/queue/history`** (US13, #466) — lecture seule
de l'arriéré de la file par jour et du délai moyen de résolution, pour le
graphique de la page bénévoles. Même garde, aucune écriture.

**La onzième est `GET /benevoles/queue/published`** (#2153) : pour chaque saisie
en attente, le résultat publié de même rang général et de même temps total, à
trois jours près, ou sans limite de date si la même personne y figure (porteuse
ou équipière). Le nom de l'épreuve ne compte pas. Une indication, aucune
décision.

La pastille « Validation des épreuves » du rail ne passe plus par ce routeur :
`GET /admin/badge-counts` (#1385) lit le même cookie par
`deps.has_volunteer_cookie`, sans 401.

## Mot de passe d'accès au site

`site_access.py` (`POST`/`DELETE /site-access/session`, `GET` pour la
vérification) et `admin_site_access.py` (`GET`/`PUT /admin/site-access`,
`POST /admin/site-access/generate`) reprennent, secret par secret, le même
duo que `volunteers.py`/`admin_volunteer_access.py` — même patron de mot de
passe haché+salé (`hashlib.scrypt`) et de cookie signé HMAC, gardé par le
pouvoir dédié `site_access:manage`. Deux différences assumées, pas un
doublon à fusionner : ce mot de passe ferme **tout** le site (posé en
`dependencies=` à l'inclusion de chaque sous-router dans `v1/router.py`,
plutôt qu'une garde route par route) et non la seule page bénévoles, et
`POST /site-access/session` porte `site_access_rate_limit` — cette route est
désormais la seule porte publique non authentifiée du site, et son
`hashlib.scrypt` à chaque tentative en fait un levier de déni de service sans
ce plafond (revue finale, § « Plafond de débit » de
`docs/superpowers/specs/2026-08-20-mot-de-passe-site-design.md` ; le seau est
devenu **dédié** en revue de #513, cf. § « Plafonds de débit par IP »).

La longueur maximale du mot de passe est **une seule constante partagée**,
`schemas/site_access.MAX_PASSWORD_LENGTH`, que `site_access_config.py` importe :
les deux bouts doivent s'accorder, sans quoi l'administration accepte un mot de
passe que la connexion refuse en 422 — un accès configuré et inutilisable
(relevé en revue de #513).

**`DELETE /site-access/session` est le seul geste qui retire le cookie de site**
(#1057) : le lien « Oublier le code d'accès sur cet appareil » du pied de page
front, visible de tous (connectés ou non) là où le code a été accepté, l'appelle
puis rejoue la page sur place, où la garde du site rend le formulaire du code
sans perdre l'URL. `POST /auth/logout` (SSO)
**n'y touche pas**, et c'est voulu : la session SSO et le code d'accès sont deux
secrets distincts, l'un personnel, l'autre commun à tous les adhérents, et un
contributeur qui se déconnecte reste un adhérent qui consulte le site.

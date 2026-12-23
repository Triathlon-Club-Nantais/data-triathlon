# Configuration de l'authentification

Renvoyé depuis `backend/app/services/auth/AGENTS.md`. Pour ouvrir la connexion sur
un poste de développement : [démarrage local](demarrage-local.md).

**Onze réglages `AUTH_*`** (`backend/README.md` pour le tableau,
`docs/ci-cd.md` pour les valeurs par environnement) : `AUTH_SESSION_SECRET_KEY`
(≥ 32 caractères ou le démarrage échoue ; **vide = non configuré**, état
légitime), `AUTH_GITHUB_CLIENT_ID` / `_SECRET`, les quatre `AUTH_ENTRA_*`
(`SUBDOMAIN`, `TENANT_ID`, `CLIENT_ID`, `CLIENT_SECRET`), `AUTH_REDIRECT_BASE_URL`
(origine de l'**interface**, jamais celle de l'API, et **sans défaut**),
`AUTH_COOKIE_SECURE` (dont le nom des cookies est **dérivé** : `__Host-` exige
`Secure`), `AUTH_SESSION_TTL_DAYS`, `AUTH_STATE_TTL_SECONDS`. Ils étaient huit :
`AUTH_ALLOWED_EMAILS` est passée en base (#170, section dédiée plus bas).

**Deux** de ces réglages sont **transverses** — la clé de signature et l'origine
de retour —, et ce sont eux qu'éprouve `Settings.auth_is_configured` ; les
secrets d'un fournisseur restent derrière son propre `is_configured()`. Les
mêler masquerait un second fournisseur pourtant
configuré et obligerait à modifier ce garde à chaque ajout, ce que FR-033
proscrit. Les **deux** gardes sont éprouvées à l'entrée du parcours, socle
d'abord : sans la clé, `joserfc` levait un `ValueError` nu qui ressortait en
**500** — une page technique dans un navigateur en pleine navigation, là où le
contrat impose un 503 lisible.

`AUTH_REDIRECT_BASE_URL` est dans ce garde pour une raison mesurée : elle part
dans le `redirect_uri` enregistré chez le fournisseur. Avec un défaut localhost,
un déploiement qui l'oubliait paraissait **pleinement configuré** — la page de
connexion affichait son bouton — pendant que GitHub répondait par sa propre page
d'erreur. Le visiteur ne revenait jamais, aucun code de l'ensemble fermé ne se
déclenchait, et rien n'était journalisé côté backend.

**Une installation non configurée le dit au démarrage, en développement.** Sur
une base SQLite, `main._warn_if_auth_unconfigured` journalise les réglages
transverses absents et les fournisseurs non configurés — sans rien changer au
comportement, FR-036 restant intact. Le silence complet coûtait une session de
diagnostic : un `backend/.env` nommé `.env.local` (la convention du **frontend**)
n'est pas lu par `pydantic-settings`, et le seul symptôme était un
`/auth/methods` à `[]`. Le discriminant est `is_sqlite`, déjà employé comme garde
« environnement jetable » par `scripts/reset_db.py`, et **pas** un neuvième
réglage ; en production le silence est délibéré. L'avertissement nomme les
fournisseurs par leur **slug** seul : le contrat `IdentityProvider` n'énumère
aucun mécanisme, et deviner `AUTH_<SLUG>_CLIENT_ID` le replacerait dans l'usine.

**La garde `/admin` ne ferme que si une connexion est possible.** Sans les
secrets, `/auth/me` rend 401 pour tout le monde : rediriger ferait de cet écran,
ouvert jusqu'ici, une impasse pour **tous** — l'inverse de FR-036. Elle
distingue donc « anonyme avéré » (401) de « on ne sait pas » (backend
injoignable), et ne redirige que dans le premier cas, `/auth/methods` non vide.

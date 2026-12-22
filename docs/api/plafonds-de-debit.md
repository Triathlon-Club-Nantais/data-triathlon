# Plafonds de débit par IP

Renvoyé depuis `backend/app/api/AGENTS.md`.

Onze routes sont plafonnées par IP, **route par route** comme les
gardes de pouvoir — `api/deps.scrape_rate_limit` sur `POST /scrape/event` et
`POST /scrape/event/stream`, `api/deps.authorize_rate_limit` sur
`GET /auth/{provider}/authorize`, `api/deps.public_write_rate_limit` sur
`POST /admin/pending-providers` et `POST /participations`,
`api/deps.site_access_rate_limit` sur `POST /site-access/session` (#509),
`api/deps.volunteer_login_rate_limit` sur `POST /benevoles/session` (#917),
`api/deps.csp_report_rate_limit` sur `POST /csp-reports` (#1168), et
`api/deps.volunteer_action_rate_limit` sur `POST /volunteer-actions` (#1397),
`api/deps.team_search_rate_limit` sur `GET /auth/me/team-results` (#1773, seau dédié `team_search`, 120/h),
et `api/deps.callback_rate_limit` sur `GET /auth/{provider}/callback` (seau dédié `callback`, bornes de
`authorize`). Ce dernier est appelé dans le corps de la route : un plafond atteint y redirige vers la page
de connexion au lieu de rendre un 429.

**Depuis #509**, les cinq premières restent anonymes **côté RBAC** — aucune
session, aucun pouvoir — mais exigent désormais le mot de passe partagé du
site comme le reste de l'API (`require_site_access`, posé à l'inclusion dans
`v1/router.py`) : un visiteur qui ne l'a jamais entré ne les atteint plus du
tout, plafond ou pas. La sixième, `POST /site-access/session`, est par
construction hors de cette garde — c'est elle qui la satisfait. La septième,
`POST /benevoles/session`, en est exemptée par choix (`volunteers` figure dans
`_EXEMPT_FROM_SITE_GUARD`). Ces deux plafonds sont donc les seuls qui
bornent encore un vrai anonyme, sans garde en amont. Celui des bénévoles a son
seau `benevole_login` (30/h), plus serré que `site_access` : même scrypt par
tentative, mais une poignée de bénévoles seulement, et ici la force brute
compte, l'admin pouvant poser à la main un mot de passe de 8 caractères.

La huitième, `POST /csp-reports` (#1168), borne elle aussi un vrai anonyme :
son router est exempté de la garde du site, le navigateur envoyant ses
rapports sans cookies. Elle n'écrit que des logs, et son seau `csp_report`
(120/h) ne suffit pas à les borner seul : un lot `report-to` de 64 Kio peut
porter près de 2 000 éléments, d'où le plafond de lignes par requête de
`services/csp_report.MAX_VIOLATIONS_PER_REQUEST`.

La neuvième, `POST /volunteer-actions` (#1397), est derrière la garde du site
et écrit une déclaration en attente par appel (description jusqu'à 10 000
caractères). Son seau `volunteer_action` (30/h) est **dédié** par la règle
réciproque ci-dessus : elle n'est dans le geste d'aucune écriture de
`public_write`, et partager ce seau couplerait la saisie d'une saison à la
déclaration d'un bénévolat.

Le SSE prend `optional_user` et journalise son appelant : il ne le faisait pas,
et un import lancé depuis là ne laissait aucune trace de qui l'avait demandé.

**Ce que le plafond des écritures publiques borne, et ce qu'il ne borne pas**
(A04-3, #398) : `POST /admin/pending-providers` et `POST /participations`
écrivent en base sans session, et ce qui les encadrait ne bornait que ce qu'un
anonyme **publie** — le `provider_hint` déduit pour l'une, la quarantaine
`is_pending_validation` pour l'autre. La base grossissait quand même, et la
fiche d'un athlète réel restait polluable. **Aucune des deux ne se ferme** :
le signalement anonyme (#267) et la saisie sans compte (#270) sont des choix
délibérés que `tests/test_auth/test_public_routes_still_open.py` nomme. C'est
aussi pourquoi `PendingProviderCreate.url` est un `HttpUrl` et non un `str` :
sans forme imposée, la colonne `TEXT` en face accepte n'importe quelle taille.
Le signalement suivant toujours un import échoué, l'URL est déjà passée par
`ScrapeRequest` — la contrainte ne coûte rien à l'appelant légitime.

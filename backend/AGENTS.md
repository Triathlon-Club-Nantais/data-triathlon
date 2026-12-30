# Architecture backend

Archi en couches, le flux ne traverse qu'une direction
(`api → services → repositories → DB`). Le squelette de dossiers est dans
`README.md` ; ce fichier porte les **nuances** qui ne se lisent pas dans
l'arborescence, et chaque dossier qui a ses propres pièges porte son
`AGENTS.md` (`app/api/`, `app/cli/`, `app/core/`, `app/models/`,
`app/scrapers/`, `app/services/auth/`).

- `app/main.py` — usine `create_app()` : CORS, handlers d'erreurs, montage
  routers. **L'ordre des `add_middleware` y porte du sens** : la pile s'empile à
  l'envers, donc le premier monté est le plus proche du routeur.
  `SecurityHeadersMiddleware` l'est à dessein, pour voir le schéma déjà réécrit
  par `ClientAddressMiddleware` (#396).
- `app/serve.py` — le démarrage d'un service : `alembic upgrade head` puis `uvicorn`
  dans un seul processus (#2132), en appelant leurs points d'entrée en ligne de
  commande. Les migrations ne vont **pas** dans le lifespan : le développement et
  les tests les joueraient aussi.
- **Adresse du client** (`core/client_address.py`, #1533), clé de tous les
  plafonds par IP, à travers `rate_limit_key` (le /64 d'une IPv6, #1552 ;
  `scope["client"]` garde l'adresse exacte pour les journaux). Mesuré sur la preview le 16/10/2026 : `X-Forwarded-For`
  arrive en `<écrit par l'appelant>, <IP vue par Cloudflare>, <bord
  Cloudflare>, <saut Render>`, chaque proxy ajoutant à droite, et le rewrite
  Vercel transmet l'en-tête du visiteur sans le réécrire. Deux réglages :
  `TRUSTED_PROXY_COUNT` (défaut `3`, l'entrée retenue est la troisième en
  partant de la droite ; une chaîne plus courte garde l'adresse de la socket,
  `0` ignore l'en-tête) et `FRONTEND_PROXY_SECRET` (vide par défaut). Ce
  secret, joint par `frontend/proxy.ts` sous `X-Frontend-Proxy-Secret` aux
  seuls appels `/api/*`, autorise `X-Vercel-Forwarded-For`, que Vercel écrase
  avec l'IP du visiteur. **Sans lui, les plafonds ne tiennent pas par le
  front** : chaque appel y compte sous une IP de sortie de Vercel tirée d'un
  pool AWS (mesuré : 31 appels, aucun 429), et le backend le dit par un
  WARNING au démarrage. **Le même secret sur le projet Vercel et le service
  Render**, sinon le front ne l'envoie pas ou le backend l'ignore. Un écart
  entre l'entrée retenue et `CF-Connecting-IP` sort aussi en WARNING : la
  plateforme a changé de nombre de sauts, re-mesurer avant de toucher
  `TRUSTED_PROXY_COUNT`.
- `app/core/` — `config.py` (pydantic-settings), `logging.py`, `database.py`,
  `exceptions.py`, `time.py`, `club.py` (appartenance au TCN : match à
  l'**égalité** sur une liste de libellés — cf. #76), `discipline.py`
  (disciplines fédérales vs trail / course à pied / cyclisme, par liste
  d'**exclusion**), `counter_scope.py` (les deux listes que ces deux modules
  lisent — voir `app/core/AGENTS.md`), `http.py` (**toute** sortie
  HTTP y passe, garde SSRF sur la requête et chaque redirection — #49, #101),
  `security_headers.py` (en-têtes de sécurité sur **toute** réponse — jumeau du
  `headers()` de `frontend/next.config.ts`, parce que les backends Render sont
  joignables directement ; sans la CSP, traitée à part — #396),
  `origin_guard.py` (403 sur toute écriture same-site ou cross-site, et sur les exports d'un
  profil jeune et de l'assiduité d'un groupe, `GET` qui écrivent au journal :
  `Sec-Fetch-Site` d'abord, `Origin` à défaut, confronté à `CORS_ORIGINS` et à
  `AUTH_REDIRECT_BASE_URL` — #946).
- `app/models/` — SQLAlchemy **normalisé** ; l'inventaire tenu à jour vit dans
  `app/models/AGENTS.md`.
- `app/schemas/` — DTO Pydantic v2 (entrée/sortie).
- `app/repositories/` — `*_repository.py` : **seule couche qui construit des requêtes sur la Session** (les services peuvent commit/flush/rollback, jamais requêter). Les lectures des
  participations tiennent en trois modules : `participation_repository`,
  `club_stats_repository` (lectures du club : stats, podiums, meilleurs temps,
  coéquipiers) et `event_listing_repository` (agrégation des épreuves). Les deux
  derniers importent les filtres communs du premier, jamais l'inverse.
- `app/services/` — logique métier. **Un service n'importe aucun symbole
  `_privé` d'un autre service** (#937, tenu par `tests/test_service_boundaries.py`) :
  ce qui sert ailleurs devient public. Modules : `mapping`, `cache` (TTL), `scrape_service`,
  l'import (#1186, #1946) : `import_service` (orchestration, transaction,
  verrou d'URL), `import_dispatch` (validation d'URL, dispatch vers le fournisseur,
  cache TTL ; `registry_scrape_event_all`, le point de substitution des tests, y est
  lu) et `import_persistence` (`persist_steps`, seul point d'entrée de l'écriture,
  avec `import_fields` pour la fusion des champs et les clés d'identité, et
  `import_passes` pour les passes de lot), `course_rescrape_service` (re-scrape admin et bascule de
  source, #118, #285), `large_import` (#2001 : au-delà de 1000 participants Klikego, les routes
  d'import confient l'épreuve au batch et répondent `error_kind` `deferred`, ou `deferral_failed`), `scrape_marker` (#2000 : une épreuve n'est scrapée qu'une
  fois à la fois **dans le process**, au formulaire de recherche et au fragment près, `heat=` compris chez Klikego hors
  import d'un seul heat ; la route
  d'import et les deux gestes admin le posent), `stats_service`, `geocode_service`, `weather_service` (#1370), plus les batches CLI
  (`sheet_source`, `batch`, `bulk_import_service`, `rescrape_service`,
  `progress`), `sse_relay` (le thread de travail et le battement des trois flux
  SSE, dont `app/api/sse.py` fait la mise en forme, #1017), `auth/` (socle SSO), `volunteer_access` (#271 — mot de passe
  partagé, cookie signé HMAC ; distinct du socle SSO) et `site_access` (#509 —
  mot de passe partagé du site entier, même patron, secret et table propres),
  tous deux au-dessus du socle neutre `shared_password`
  (hachage/signature HMAC et génération des secrets, communs, #1561). **Les
  appelants s'adressent directement à `shared_password`** pour ces calculs : les
  deux modules de domaine ne gardent que ce qui leur est propre — nom du cookie,
  TTL, `replace_password` — leurs délégations d'une ligne ayant été supprimées en
  revue de #513.
  Côté jeunes (#1291) : `training_group_service` (groupes et appartenances),
  `training_recurrence_service` (séances récurrentes hebdomadaires) et
  `training_session_service.sync_group_enrolment`, **seule** règle d'inscription
  d'office : elle ne touche qu'une séance à venir sans appel commencé, ajoute les
  membres actifs des groupes visés et ne retire que les inscrits d'office
  (`added_manually` faux). Appelée, de façon synchrone, sur ce qui change
  seulement (groupes ou date d'une séance, le seul membre ajouté ou retiré, les
  séances qu'un changement de fin d'adhésion fait basculer, #1967) :
  une resynchronisation complète à chaque écriture réinscrivait un jeune retiré
  à la main.
- `app/cli/` — Typer, **couche mince** (zéro logique métier).
- `app/api/` — `deps.py` + `v1/` (routers fins : validation + délégation au service),
  agrégés dans `v1/router.py`, montés sous `/api/v1`. Une future API v2 vivra dans `v1/`→`v2/`.
- `app/scrapers/` — `registry.py` (registre **Protocol**) + un module par provider.
- `alembic/` — migrations (révision initiale = schéma complet).
- `tests/` — `test_repositories/`, `test_services/`, `test_api/`, `test_cli/`…
  **La suite tourne en parallèle par défaut** (`addopts = "-n 4"`, #508) : la sortie
  de plusieurs workers s'entrelace et `--pdb` ne s'attache plus. `-n 0` rétablit
  les deux, au prix de ~23 s sur la suite complète (35 s → 58 s) — et l'ôte des
  ~1,35 s que xdist coûte à une exécution d'un seul fichier. Les tests
  `integration` héritent aussi du `-n 4` : les lancer avec `-n 0` pour ne pas
  quadrupler le débit sortant vers les fournisseurs.
  **La suite ne lit jamais `backend/.env`** (#911) : `tests/conftest.py` coupe
  sa lecture et force, avant tout import de `core/database.py`, une SQLite
  jetable et un jeton PostHog vide (`tests/test_unit_isolation.py` le garde).
  Un test qui a besoin d'une variable la pose par `monkeypatch.setenv`.
  **Ni aucune résolution DNS** : `getaddrinfo` y échoue tout de suite, hors
  `localhost` et adresses littérales (fixture `_sans_resolution_dns`). Il n'a
  pas de délai, et un résolveur qui calait figeait la suite entière (CI du
  07/10). Un test qui traverse le garde SSRF bouchonne `http._resolve`.
  **Les tests marqués `migrations`** : désélectionnés hors `--migrations`, voir `docs/tests-boucle.md`.

**Cache TTL** — `services/cache.py` : `is_fresh(course)` → 10 min si course en
cours (une participation **finisher** sans `total_time`, ou n'importe laquelle
le jour de l'épreuve et le lendemain, #913), sinon 30 j. Deux consommateurs,
tous deux dans `import_dispatch` : `cached_result`, le court-circuit global par
URL (sauté par `force=True`), et `_make_cache_probe`, la sonde par heat du
fan-out Klikego (#156). Réglable via
`CACHE_TTL_IN_PROGRESS_SECONDS` / `CACHE_TTL_FINISHED_SECONDS`.

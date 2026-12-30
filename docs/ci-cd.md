# CI/CD — Render (backend) + Vercel (frontend)

Pipeline gratuit où **rien ne se déploie sans CI verte**, avec deux flux :

| Déclencheur | Environnement | Backend (Render) | Frontend (Vercel) |
|---|---|---|---|
| **`workflow_dispatch`** (Actions → *Deploy* → **Run workflow**, sur `main` ou une branche de PR) | preview / test | service Render preview (deploy hook) | `--prod` sur le projet `data-triathlon-preview` |
| **Tag `v*` sur `main`** | production | service Render prod (deploy hook) | `--prod` sur le projet `data-triathlon` |

**Les deux flux déploient en production — de deux projets Vercel différents.**
Ce n'est pas une coquille : un *preview deployment* change d'URL à chaque
exécution, alors que chaque projet a un domaine de production stable. Router la
preview vers la production d'un second projet est ce qui lui donne une URL fixe,
donc une URL de retour SSO enregistrable et une protection de déploiement qui
tient (#172). Le ciblage ne passe par aucune variable dédiée : les deux jobs
déclarent déjà un *environment* GitHub, et le `VERCEL_PROJECT_ID` défini sur
l'environment `preview` surcharge celui du dépôt.

Toute PR déclenche la CI seule (aucun déploiement), et un merge dans `main`
aussi (#1572) : la preview se déploie à la main, comme la production, mais sans
tag.

## Workflows GitHub Actions

- **`.github/workflows/ci.yml`** — source unique des contrôles qualité,
  réutilisable (`workflow_call`) et déclenché sur `pull_request` et
  `merge_group` (#920), plus un `workflow_dispatch` pour relancer la CI à la
  main (**Actions** → *CI* → **Run workflow** → branche) quand elle ne s'est pas
  déclenchée seule ; l'exécution porte alors sur la branche, pas sur sa fusion
  avec `main`.
  - `changes` : filtre de chemins (#1705). Sur `pull_request` seulement, une
    PR ne lance que les jobs de l'application touchée (`backend/**` ou
    `frontend/**`, `.github/**` lançant les deux) ; tout autre événement
    (`merge_group`, `workflow_dispatch`, `workflow_call` de `deploy.yml`) lance
    tout. Le même job exécute les tests des hooks Claude (`.claude/hooks`) et de
    `ci-ok.sh` (`.github/scripts/test-ci-ok.sh`), sur tout événement.
  - Backend : `uv run ruff check .` + `uv run pytest -m "not integration"
    --migrations --splits 2 --group N` (Python 3.13), en matrice de deux
    runners que `pytest-split` équilibre d'après `backend/.test_durations`
    (#1707) ; `--migrations` réintègre les tests Alembic désélectionnés en
    local. Détail : `docs/tests-boucle.md`.
  - `backend-audit` : `uv audit` sur `uv.lock`, en `continue-on-error` et hors
    du check requis (#920). Une advisory publiée après coup le rend rouge sur
    toutes les PR sans bloquer la merge queue, ni les bumps Dependabot qui la
    corrigent. Un audit rouge se lit donc sur la PR, il ne s'impose pas.
  - Backend sur PostgreSQL 16 (`backend-postgres`, #947) : `alembic upgrade head`,
    `alembic check`, `downgrade -1` puis `upgrade head`, et `tests/test_repositories`
    contre une base de service, plus le test de deux imports concurrents sans
    deadlock (#980). Les fixtures y basculent quand `TEST_POSTGRES_URL`
    est posée ; sans elle, la suite locale reste sur SQLite, sans serveur.
    Le schéma y est posé une fois par session et les tables vidées entre deux
    tests (#1249) : recréé à chaque test, il coûtait l'essentiel du job.
  - Frontend : `npm run lint` (eslint) + `npm test` (vitest) + `npm run build`
    (typecheck TS strict + build Next/RSC).
  - `ci-ok` : agrégateur (`.github/scripts/ci-ok.sh`), en échec dès qu'un job
    amont (hors audit) n'est pas `success`, avec une seule tolérance :
    `skipped` sur une `pull_request` pour un job dont l'application n'a pas
    changé. **C'est le seul check requis** (voir « Merge queue » plus bas).
- **`.github/workflows/deploy.yml`** : déclenché sur `push` de tags `v*` et sur
  `workflow_dispatch` (plus sur `main` depuis #1572). Appelle `ci.yml` puis,
  **seulement si la CI passe** (`needs: ci`), lance `deploy-preview` (sur
  `workflow_dispatch`, quelle que soit la ref choisie, tag compris) ou
  `deploy-production` (sur `push` d'un tag `v*` seulement). Un dispatch exécute
  le `deploy.yml` de la ref choisie : sur un tag posé avant #1572 (`v0.8.8` et
  antérieurs), l'ancienne version du fichier lancerait encore la production, et
  seule l'approbation requise de l'environment `production` l'arrête. Ne pas
  lancer *Deploy* depuis un ancien tag.
- **`.github/workflows/render-sleep.yml`** — suspend et reprend les deux
  services Render pour tenir les 750 h/mois du plan free (#528, décision #530).
  `workflow_dispatch` seul, lancé par trois timers Azure : le coucher de la
  preview à chaque heure (#560), le coucher et le lever nocturnes de la
  production (#1010, #1157). Voir « Veille des services Render » plus bas.
- **`.github/workflows/pages.yml`** — publie ce site de documentation
  (`docs/`) sur GitHub Pages. Sur `pull_request`, le job `build` seul valide que
  le site compile ; sur `main`, `deploy` publie. Il remplace le workflow
  implicite « pages build and deployment » du mode *legacy*, qui ne se
  déclenchait qu'après merge : un bloc JSX dans un plan `docs/superpowers/`
  avait ainsi cassé le rendu Liquid directement sur `main`.
- **`.github/workflows/scraper-drift.yml`** (#958) : veille des fournisseurs.
  Le lundi à 3h17 UTC (et en `workflow_dispatch`), il lance
  `uv run pytest -m integration -n 0`, les tests qui appellent les vrais sites
  de chronométrage. Hors de `ci.yml` à dessein, il ne bloque aucune PR et ne
  demande aucun secret applicatif. En échec, il ouvre l'issue « Scraper drift:
  integration tests failing » (labels `scraper`, `quality`), ou la complète d'un
  commentaire si elle est déjà ouverte, avec la liste des tests en échec. Seul
  besoin au-delà de la lecture : `issues: write`.
- **`.github/workflows/notify-failure.yml`** (#922) : réutilisable
  (`workflow_call`), appelé sur un échec planifié de `batch.yml` ou un échec
  d'un lancement des timers Azure de `render-sleep.yml`. Voir « Destinataire
  de la notification d'échec » plus bas.

**Chaque job porte un `timeout-minutes`** (#1071), sans quoi il hérite des
360 minutes par défaut de GitHub : une étape figée (registre npm ou PyPI muet,
test en attente, `vercel build` bloqué) garderait sinon le groupe de
`concurrency` pris pendant 6 h. Les valeurs laissent une large marge sur les
durées observées : 15 min pour les jobs de `ci.yml` (~1 min, 20 pour `backend-postgres`), 30 min pour
`deploy-preview`/`deploy-production` (1 à 3 min, plus les retries curl vers
Render et jusqu'à 15 min d'attente du déploiement Render, #921), 10 min pour ceux de `pages.yml`, 30 min pour `scraper-drift.yml`. L'attente d'approbation de
l'environment `production` ne compte pas dans ce délai.

Le gating repose sur `needs: ci` : si un job CI échoue, le job de déploiement
n'est jamais exécuté. Et le front n'est publié que **devant un backend en
ligne** (#921) : après le deploy hook, `.github/scripts/wait-render-deploy.sh`
retrouve le déploiement Render du commit (`GET /v1/services/{id}/deploys`),
l'attend jusqu'à `live` (15 min au plus), puis interroge `/api/v1/version`
dans le même délai jusqu'à ce qu'il rende la version poussée (l'ancienne
instance répond encore quelques secondes après `live`, #1655). `build_failed`, `update_failed`,
`pre_deploy_failed`, `canceled` ou `deactivated` font échouer le job avant
Vercel. Sur un `workflow_dispatch` depuis une branche de PR, si Render ne sait
pas déployer ce commit hors de `main`, l'attente échoue au bout du délai : le
job le dit, au lieu de publier un front devant le backend de `main`. Côté Render, c'est **Auto-Deploy = No dans les réglages du
service** qui empêche tout déploiement automatique hors hook.

**Le front est construit avant la bascule du backend** (#1931), en preview comme
en production : `vercel pull` et `vercel build` précèdent tout appel à Render, et
il ne reste que `vercel deploy --prebuilt` une fois le backend en ligne. Un build
en échec laisse l'ancien backend et l'ancien front en place. Une publication
refusée par Vercel (quota, #1452) laisse encore le nouveau backend derrière
l'ancien front : relancer le job.

**Le site publié est contrôlé après la publication** (#1951), en preview comme
en production, par `.github/scripts/smoke-site.sh` : l'accueil, `/resultats`,
une épreuve, un athlète et `/login` doivent répondre 200 **et** porter un texte
que ni le formulaire du code ni un rendu en échec n'ont. L'épreuve et l'athlète
sont lus dans l'API à l'exécution. Les reprises durent 4 min au plus. Un échec
rend le job rouge, sans rien retirer de ce qui est publié : voir « Retour
arrière ». Les journaux ne nomment que le contrôle et le statut HTTP.

Deux secrets d'**environment** (`preview` et `production`) le règlent :

- `SITE_ACCESS_CODE` : le code d'accès du site de cet environnement. Absent,
  seuls `/login` et le formulaire du code sur l'accueil sont contrôlés, avec un
  avertissement. À reposer quand le code change dans `/admin/acces`, sans quoi
  le déploiement suivant rougit.
- `AUTH_REDIRECT_BASE_URL` : l'URL publique du site, comme pour les batches.
  Absent, la production vise `https://data.triathlon-club-nantais.com` et la
  preview n'est **pas contrôlée** (avertissement).

```bash
# gh demande la valeur : elle ne passe ni par la ligne de commande ni par l'historique du shell.
gh secret set SITE_ACCESS_CODE --env preview
gh secret set SITE_ACCESS_CODE --env production
gh secret set AUTH_REDIRECT_BASE_URL --env preview
```

**Les déploiements de production passent un à un** (#1933), par le groupe fixe
`deploy-production` avec
[`queue: max`](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency) :
aucun run en cours n'est interrompu, aucun run en attente n'est annulé. Un tag
resté sans approbation peut retenir les suivants : le refuser ou annuler son run.
Relancer le run d'un ancien tag le redéploie, à dessein.

> **`render.yaml` n'est appliqué par personne.** Les deux services ont été créés
> à la main, pas depuis un Blueprint : Render ne lit jamais ce fichier, et la
> configuration qui fait foi est celle du dashboard. Le fichier est maintenu à
> jour comme base de référence, mais toute modification y est **sans effet** —
> la reporter dans le dashboard, sur les deux services. Ce décalage a un coût
> mesuré : c'est #162, où le `buildCommand` du fichier prétendait écrire un
> fichier `VERSION` qui n'a jamais existé.

## Mise en place côté plateformes (manuel)

### Render (offre gratuite) — 2 services web

Deux services existent désormais dans le workspace « Triathlon Club Nantais »,
région Frankfurt, plan free, runtime python :

| Rôle | Service | Accès |
|---|---|---|
| **PROD** | `triathlon-backend-production` | dashboard Render → service `triathlon-backend-production` → Settings |
| **PREVIEW** | `triathlon-backend-preview` (créé via MCP) | dashboard Render → service `triathlon-backend-preview` → Settings |

> Les IDs de service (`srv-…`) et les URLs publiques sont visibles dans le
> dashboard Render ; ils ne sont volontairement pas committés ici (dépôt public).

> **Le service de prod ne s'appelle pas `data-triathlon`** — c'est le nom du
> dépôt. Ce tableau l'a écrit jusqu'ici, comme `render.yaml` avant #259 ; le
> constat est celui de l'audit OWASP du 16/08/2026. Le *slug* du service, lui,
> est `data-triathlon-vq6u`, d'où l'URL `.onrender.com`. La distinction n'est
> plus documentaire depuis `render-sleep.yml`, qui résout les services **par
> leur nom** via l'API : un nom faux y sort rouge, il ne vise pas à côté.

#### La commande de démarrage

Sur les deux services, **Settings → Start Command** :

```bash
uv run --no-sync python -m app.serve --host 0.0.0.0 --port $PORT
```

`app.serve` joue les migrations puis sert, dans un seul processus (#2132) : un échec
de migration arrête le processus sans jamais servir. Le changement se fait **à la
main**, preview d'abord, et seulement quand le code déployé sur le service contient
`app/serve.py` : sinon le démarrage échoue (`No module named app.serve`). La même
précaution vaut pour le déploiement d'une branche ou d'une version antérieure sur un
service déjà changé. L'ancienne commande,
`uv run --no-sync alembic upgrade head && uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port $PORT`,
marche toujours : la remettre le temps d'un retour arrière.

Réglages restants à faire **dans le dashboard** (non supportés par le MCP) :

**Service PROD `triathlon-backend-production`** :
1. **Settings → Auto-Deploy = No** (en prod on ne déploie que sur tag via hook).
   *Relevé dans le dashboard le 11/10/2026 (#951) : Auto-Deploy « Off »,
   conforme à `autoDeploy: false` de `render.yaml`. Les déploiements de prod
   arrivent tous par « Deploy Hook ».*
2. Vérifier que `DATABASE_URL` (Azure PG Flexible, prod) est bien présent.
3. Copier l'URL du **Deploy Hook** (Settings → Deploy Hook) → secret `RENDER_DEPLOY_HOOK_PROD`.

**Service PREVIEW `triathlon-backend-preview`** :
1. **Settings → Root Directory = `backend`** (créé avec un rootDir vide — le MCP
   ne permet pas de le définir ; sans ça le build échoue : pas de `pyproject.toml`
   ni de `uv.lock` à la racine du repo).
2. Renseigner `DATABASE_URL` (Supabase preview).
3. Copier l'URL du **Deploy Hook** (Settings → Deploy Hook) → secret `RENDER_DEPLOY_HOOK_PREVIEW`.
4. Renseigner `DB_POOL_SIZE=3` et `DB_MAX_OVERFLOW=3` (#1734, budget plus bas).

> Le premier déploiement automatique du service preview à sa création échoue
> (rootDir vide + `DATABASE_URL` absent) : sans gravité, il sera correct après
> ces réglages et le premier hook.

**`DOCS_ENABLED` — un seul service la porte** (#399). Elle commande `/docs`,
`/redoc` et `/openapi.json`, et le code les **ferme par défaut** : la production
n'a donc rien à saisir, et c'est le service **preview** qui déclare
`DOCS_ENABLED=true` dans ses variables. Le sens du défaut n'est pas anodin —
`render.yaml` n'étant appliqué par personne, un défaut ouvert aurait fait
dépendre le correctif d'une saisie au dashboard, et une saisie oubliée ne se
voit pas (c'est exactement ce qu'a coûté #162). Vérification après déploiement :
`GET /docs` doit rendre **404** en production et **200** en preview.

**`POSTHOG_PROJECT_TOKEN`, production seule** (#1033). Elle active la capture
serveur et l'autocapture d'exceptions (`backend/app/core/analytics.py`). Même
règle que les `NEXT_PUBLIC_POSTHOG_*` de Vercel (#426) : renseignée sur
`triathlon-backend-production` uniquement, **vide sur la preview**. Il n'existe
qu'un projet PostHog, et le trafic de test fausserait les statistiques du club.
Vide, les captures sont ignorées en silence.

**`CORS_ORIGINS` — celle dont une erreur ne se voit pas** (#402, constat A05-3 de
l'audit OWASP). Elle liste, en CSV, les origines autorisées à appeler l'API
depuis un navigateur. Le défaut du code ouvre les quatre origines locales
(`127.0.0.1` et `localhost`, ports 3000 et 5173 —
`backend/app/core/config.py`) : inutilisable en production, et pourtant **sans
aucun symptôme**. L'interface proxifie `/api/*` par un rewrite Next
(`frontend/next.config.ts`), donc ses appels partent en *same-origin* et
n'exercent jamais CORS. Mesuré le 16/08/2026 : la production ne renvoie aucun
en-tête `Access-Control-Allow-*`, et une origine hostile reçoit un 400 au
preflight. `allow_credentials` n'est jamais activé (`backend/app/main.py`), donc
aucun cookie ne peut partir en cross-origin.

| Variable | PROD | PREVIEW | Local |
|---|---|---|---|
| `CORS_ORIGINS` | origine de production du projet Vercel `data-triathlon` | origine de production du projet Vercel `data-triathlon-preview` | défaut du code (les quatre origines locales) |

À saisir **tout de même**, sur les deux services : le jour où un appel direct au
backend existe, l'oubli tombe côté navigateur. Et la valeur ne vit que dans le
dashboard Render, où rien ne la garde — un `*` posé « pour déboguer » ouvrirait
l'API à toute origine, et c'est justement l'absence de symptôme qui ferait durer
l'ouverture : aucune revue ne la voit passer, aucun écran ne s'en plaint. #402 ne
corrige pas le comportement, qui est bon, mais ce défaut de traçabilité.

**`DB_POOL_SIZE` et `DB_MAX_OVERFLOW`, preview seule** (#1734). Le pooler
Supabase en mode session (port 5432, imposé par #1136) plafonne à
**15 clients** : au-delà, le pooler refuse avec `FATAL: (EMAXCONNSESSION) max clients reached in
session mode - max clients are limited to pool_size: 15`. Les défauts du code
(`15 + 10 = 25`, dimensionnés pour Azure en #585) dépassent ce plafond à eux
seuls. Constaté le 20/10/2026 : pendant un déploiement, l'ancienne instance
reste en ligne avec son pool, et l'`alembic upgrade head` de la nouvelle n'a
plus de place (déploiement `update_failed`). Même cause pour les 500 d'une
rafale de 60 requêtes parallèles, quand l'instance seule ouvrait plus de 15
connexions.

| Variable | PROD | PREVIEW | Local |
|---|---|---|---|
| `DB_POOL_SIZE` | absente (défaut du code, `15`) | `3` | défaut du code |
| `DB_MAX_OVERFLOW` | absente (défaut du code, `10`) | `3` | défaut du code |

Le budget pendant l'`alembic upgrade head` d'un déploiement, pour une instance à
`3 + 3 = 6` connexions :

| Qui | Connexions |
|---|---|
| ancienne instance, en charge | 6 |
| `alembic upgrade head` de la nouvelle (`NullPool`, une seule) | 1 |
| un batch `batch-preview` (sa session, plus une par chronométreur, `--max-concurrent-hosts` vaut 4 par défaut) | 5 |
| **total** | **12 sur 15** |

Une fois la nouvelle instance en ligne, avant l'arrêt de l'ancienne : les 3
connexions que l'ancienne garde au repos (le débordement se referme à la
restitution, pas le pool), les 6 de la nouvelle et le batch font **14**. Le
compte suppose l'ancienne instance au repos : si elle sert encore une rafale
pendant que la nouvelle en sert une autre et qu'un batch tourne, on atteint
6 + 6 + 5 = 17, et le pooler refuse le surplus. Cas jugé trop rare sur une
preview pour descendre plus bas. Le batch, lui, n'a pas de `DB_POOL_SIZE` : ses
5 connexions ne tiennent qu'à `--max-concurrent-hosts`, et le relever sur la
preview impose de refaire ce compte. Les connexions manuelles (`psql` vers le
pooler) comptent aussi.

Ce réglage borne enfin le pool de threads des routes synchrones à 6
(`_thread_limit_for`, `backend/app/main.py`) : une rafale de lectures attend un
thread au lieu de se voir refuser une connexion. Les imports en cours y
échappent (leurs threads ouvrent leur propre session) : quelques imports longs
peuvent occuper tout le pool, et une lecture rend alors 500 après
`DB_POOL_TIMEOUT_SECONDS` (5 s). Acceptable sur la preview.

### Rester sous les 750 h du plan free — la décision (#530)

Les deux services web se partagent **750 h d'instance par mois** pour tout le
workspace : au-delà, Render suspend l'ensemble des services free jusqu'au mois
suivant. Trois pistes ont été posées ; voici celle qui est retenue et pourquoi
les autres ne le sont pas.

**Retenu — suspendre les deux environnements par routine `schedule`** (piste 1,
mise en œuvre dans #528). C'est la seule option qui ne change ni d'hébergeur, ni
de compte, ni de facture : on garde la main sur la configuration serveur — c'est
l'objection qui a ouvert cette décision —, le coût reste nul, et un retour en
arrière tient dans la suppression d'un workflow. Elle s'appuie sur ce qui existe
déjà : l'API Render `suspend`/`resume` et le secret `RENDER_API_KEY` du dépôt.
La fenêtre horaire, le sort de la preview et la validation du couple
suspend/resume sur le plan free relèvent de #528, pas d'ici.

**Écarté — un second compte Vercel sur un alias Google** (piste 2). Vérifié, pas
supposé : les *Fair Use Guidelines* de Vercel (consultées le 23/08/2026) posent
que « circumventing or otherwise misusing Vercel's limits or usage guidelines is
a violation of our fair use guidelines », et renvoient aux conditions générales.
Ouvrir un second compte gratuit pour le même projet est précisément un
contournement de quota : le risque n'est pas la suspension du nouveau compte
seul, mais des deux — donc de la production. S'y ajoutent un coût de migration
non nul (deux projets, domaines, `VERCEL_TOKEN` / `VERCEL_ORG_ID` /
`VERCEL_PROJECT_ID`, URL de retour SSO #172, protection de déploiement) et un
accès suspendu à un alias détenu par une seule personne. Le rapport risque/gain
ne tient pas.

**Écarté — migrer le backend chez Vercel.** On y perd la main sur la
configuration serveur et le déploiement devient plus exigeant, pour un service
qui scrape et travaille en tâche de fond — pas le profil d'une fonction.

**Repli, si la mesure d'usage de #528 montre un dépassement malgré la routine** :
passer **un seul** des deux services (la production) sur un plan payant Render,
et laisser la preview sur le free. À ne décider que sur des heures relevées.

> Reste ouvert : le relevé d'usage réel (dashboard Render → workspace → *Usage*)
> demandé par #528. Il ne conditionne pas la décision ci-dessus — il conditionne
> le repli.

### Vercel (offre Hobby) — 2 projets

**`CRON_SECRET`** (#1021) : à poser sur les **deux** projets, avec la même valeur
que l'appelant (l'Azure Function keep-warm, `infra/azure-functions/coldstart/`,
App Setting `CRON_SECRET`, cf. `infra/azure-functions/AGENTS.md`). La route
`GET /api/cron/keep-warm` exige `Authorization: Bearer $CRON_SECRET`. Sans
secret, elle répond 503 sur Vercel (`VERCEL_ENV` défini) plutôt que de s'ouvrir
à tous ; l'auth n'est ignorée qu'en développement local. La cadence (10 min,
7 h-23 h UTC) se règle côté Azure, pas dans `vercel.json`.

| Rôle | Projet Vercel | Ciblé par |
|---|---|---|
| **PROD** | `data-triathlon` | environment GitHub `production` (secret de dépôt) |
| **PREVIEW** | `data-triathlon-preview` | environment GitHub `preview` (secret d'environment) |

À faire **sur chacun des deux projets**, team « Triathlon Club Nantais » :

1. **Root Directory = `frontend`**.
2. **Aucun déploiement par l'intégration Git** : rien à régler, c'est
   `frontend/vercel.json` qui le porte (`"git": { "deploymentEnabled": false }`,
   #1589), lu dans le Root Directory par les deux projets. La CLI de
   `deploy.yml` reste le **seul** chemin de déploiement, et ce réglage ne la
   touche pas : il ne coupe que les déploiements déclenchés par un commit.
   Raison : l'*Ignored Build Step* utilisé avant annulait chaque déploiement
   Git, mais un déploiement annulé compte quand même dans le quota gratuit de
   100 par jour ; chaque fusion en brûlait deux (un par projet), jusqu'au
   « Deployment rate limited » du 16/10/2026. Le fichier ne porte que la clé
   `git` : toute clé de build ou de routage changerait aussi `vercel build`.
   L'ancien *Ignored Build Step* du dashboard (Settings → Build and
   Deployment) reste sur « Automatic » : passé à « Don't build anything », il
   n'aurait plus d'effet mais se prendrait pour le mécanisme en place (remis à
   « Automatic » sur les deux projets le 19/10/2026).
3. Relever `VERCEL_ORG_ID` et `VERCEL_PROJECT_ID` (non committés, dépôt public) :
   - via la CLI : `vercel link` puis lire `.vercel/project.json`
     (`orgId` → `VERCEL_ORG_ID`, `projectId` → `VERCEL_PROJECT_ID`) ;
   - ou dans le dashboard : Project → Settings → General.
4. Variables d'environnement **Production** du projet — c'est celles-là que
   lisent les deux jobs, chacun déployant en `--prod` de son propre projet :
   - `data-triathlon` : `BACKEND_URL` / `API_URL` → backend Render **prod** ;
   - `data-triathlon-preview` : `BACKEND_URL` / `API_URL` → backend Render
     **preview**. Sans ça, la preview taperait la base de production ;
   - `data-triathlon` **seul** : `NEXT_PUBLIC_POSTHOG_PROJECT_TOKEN` /
     `NEXT_PUBLIC_POSTHOG_HOST` (`https://eu.posthog.com`, cloud EU — RGPD),
     valeurs dans PostHog → Project settings → API keys. **À ne pas saisir sur
     `data-triathlon-preview`** : il n'existe qu'un projet PostHog, et le trafic
     de test n'a rien à faire dans les mêmes statistiques que celui du club
     (#426). Absentes, l'app tourne normalement, juste sans analytics et sans un
     mot en console (garde dans `instrumentation-client.ts`).
   - les deux projets : `FRONTEND_PROXY_SECRET` (#1533), **la même valeur
     que sur le service Render qu'il appelle**, un secret propre à chaque
     paire (`python -c "import secrets; print(secrets.token_urlsafe(32))"`).
     `frontend/proxy.ts` le joint aux seuls appels `/api/*`, et le backend
     n'accepte qu'alors `X-Vercel-Forwarded-For`, l'IP du visiteur. **Absent
     d'un côté ou de l'autre, les plafonds par IP ne tiennent plus par le
     front** : chaque appel y compte sous une IP de sortie de Vercel tirée
     d'un pool (mesuré sur la preview : 31 appels, aucun 429). Le site marche,
     la protection non ; le backend l'annonce par un WARNING au démarrage
     (`backend/AGENTS.md`, « Adresse du client ») ;
   - `data-triathlon-preview` **seul** : `FAVICON_VARIANT=preview` (#665).
     `VERCEL_ENV` vaut `production` sur les deux projets — inutilisable pour
     distinguer prod et preview côté favicon — d'où cette variable dédiée,
     lue par `frontend/app/icon.tsx`. Absente (donc en prod et en local),
     l'icône reste l'orange de marque.
5. Sur `data-triathlon-preview` seul : configurer la protection de déploiement /
   SSO sur son URL fixe, désormais stable.
6. **Région des fonctions = `cdg1` (Paris)** (#1433) : Settings → Functions →
   Function Region. Les backends Render sont à Francfort (`render.yaml`) ; à la
   région par défaut (`iad1`, Washington), chaque `serverFetch` traverse
   l'Atlantique et le TTFB gagne une à deux centaines de millisecondes (mesuré
   sur la preview le 15/10/2026). Rien dans le dépôt ne fixe la région, et le
   réglage ne prend effet qu'au déploiement suivant. Contrôle :
   `curl -sI <url>/cgu | grep x-vercel-id` rend `cdg1::cdg1::…`.

Puis, une fois pour le compte : créer un **`VERCEL_TOKEN`** (Account Settings →
Tokens), commun aux deux projets.

> `VERCEL_PROJECT_ID` porte le **même nom sur les deux environments GitHub**, avec
> une valeur différente de part et d'autre : chaque job ne voit que celle de
> l'environment qu'il déclare. D'où l'absence d'un `VERCEL_PROJECT_ID_PREVIEW` et
> de toute ligne `env:` dupliquée dans `deploy.yml`.

### Authentification SSO (#114) — variables par environnement

**Neuf** des onze réglages `AUTH_*` sont **documentés** dans `render.yaml` : en
`sync: false`, à deux exceptions près — `AUTH_SESSION_SECRET_KEY` en
`generateValue: true` et `AUTH_COOKIE_SECURE` en `value: "true"`. Les deux durées
de vie (`AUTH_SESSION_TTL_DAYS`, `AUTH_STATE_TTL_SECONDS`) n'y figurent pas et
restent aux défauts du code (7 j / 600 s). Tous se renseignent **côté backend** —
le frontend n'en porte aucun, il ne fait que proxifier `/api/*`.

> **Aucun de ces réglages ne s'applique tout seul, sur aucun des deux services.**
> Ce fichier n'est lu par personne (voir plus haut) : `generateValue` n'a jamais
> joué, et la clé de session a été **saisie à la main** en production comme en
> preview. Les déclarations ci-dessus disent quelle valeur poser, pas qui la
> pose.

| Variable | PROD | PREVIEW | Local |
|---|---|---|---|
| `AUTH_SESSION_SECRET_KEY` | **à saisir à la main** | **à saisir à la main** | `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `AUTH_GITHUB_CLIENT_ID` / `_SECRET` | application OAuth « prod » | application OAuth « preview » | application OAuth « local » |
| `AUTH_ENTRA_SUBDOMAIN` / `_TENANT_ID` / `_CLIENT_ID` / `_CLIENT_SECRET` (#1323) | tenant du club, application `data-triathlon-prod` (son propre secret), **après le constat FR-021 seulement** | même tenant, application `data-triathlon-preview` (son propre secret), à poser en premier | vides (l'URI de retour locale n'est pas enregistrée) |
| `AUTH_REDIRECT_BASE_URL` | URL de production de `data-triathlon` | URL de production de `data-triathlon-preview` | `http://127.0.0.1:3000` |
| `AUTH_COOKIE_SECURE` | `true` | `true` | `false` |
| `AUTH_SESSION_TTL_DAYS` / `AUTH_STATE_TTL_SECONDS` | défauts (7 j / 600 s) | défauts | défauts |
| `SITE_ACCESS_SESSION_TTL_DAYS` (#509, hors SSO — code d'accès au site) | défaut (90 j) | défaut | défaut |

> **Régénérer `AUTH_SESSION_SECRET_KEY` ne ferme aucune session.** C'est
> l'attente naturelle, et elle est fausse : le jeton de session est **opaque et
> vérifié en base**, il n'est pas signé — cette clé ne signe que le jeton
> d'état. Une rotation n'interrompt donc que les parcours de connexion en cours
> (600 s de fenêtre), et croire l'inverse ferait tenir une fuite pour colmatée.
> Pour fermer réellement les sessions, il y a désormais un outil et non une
> procédure (#169) : `/admin/acces` depuis le back-office — par adresse ligne à
> ligne, globale en bas de page —, ou `uv run python -m app.cli revoke-sessions
> --all` sur le serveur, ce second chemin restant praticable le jour où c'est du
> back-office qu'on se méfie. Pour une seule personne :
> `revoke-sessions --email <adresse>`. Ne plus passer par `psql` : c'est ce que
> #169 a retiré.
>
> Corollaire : personne n'a besoin de connaître cette clé, d'où le
> `generateValue` en production. La saisir à la main n'apporte aucun levier
> qu'on n'ait déjà, et fait transiter un secret par un presse-papiers.

Trois points qui coûtent cher s'ils sont découverts en production :

- **une application OAuth GitHub n'accepte qu'une seule URL de retour**, port
  compris. Il faut donc **une application par environnement** : prod, preview,
  et une par développeur. Le retour vise l'**interface**
  (`<origine>/api/v1/auth/github/callback`), jamais le backend Render — le
  cookie d'état est posé sur l'origine de l'interface et ne serait pas renvoyé
  autrement, faisant échouer **tout** retour de parcours en `state_mismatch` ;
- **les *preview deployments* de Vercel sont hors périmètre** : leur URL change à
  chaque exécution, donc aucune URL de retour stable ne peut être enregistrée
  chez GitHub. C'est précisément pourquoi le job `deploy-preview` déploie en
  production du projet `data-triathlon-preview` (#172) : la connexion ne
  fonctionne que sur cette URL fixe. Le site public, lui, reste entier partout ;
- **la liste d'autorisation n'est plus une variable d'environnement** (#170) :
  elle vit dans la table `allowed_emails`, éditable depuis `/admin/acces` sans
  redéploiement. Depuis #1322 elle ne conditionne plus la connexion : une
  adresse certifiée hors liste ouvre un compte sans rôle, et seul un compte
  désactivé est refusé (`account_not_allowed`). L'amorçage d'une installation
  neuve passe par `uv run python -m app.cli allow-email --email <adresse>` puis
  `grant-role`.

### Ajouter une adresse autorisée sans passer par `/admin` (#170)

La liste d'autorisation vit en base depuis #170. Sa mise en production est
**terminée** : la migration `a107b77b53e8` a repris ce que portait
`AUTH_ALLOWED_EMAILS` (livrée en v0.2.0), la reprise a été constatée dans
`/admin/acces`, et la variable a été retirée du blueprint comme des deux services
Render (#259). Ne pas la réintroduire — `Settings` porte `extra="ignore"`, elle
serait ignorée en silence.

Reste le cas d'une **liste vide** : installation neuve, ou base repartie de zéro.
Le rattrapage **n'est pas** `allow-email` : les deux services backend tournent en
`plan: free`, qui n'ouvre aucun shell. Il faut passer par SQL, et la base
diffère selon l'environnement :

- **Production** : `psql` sur `tcndatabdd.postgres.database.azure.com`, après
  avoir ouvert une règle de pare-feu temporaire pour son IP (voir
  `docs/infra-azure.md`, « Règles de firewall en place »), à refermer ensuite.
  La console SQL de Supabase viserait la preview : la prod resterait sans accès.
- **Preview** : la console SQL de Supabase.

```sql
INSERT INTO allowed_emails (email, created_at)
VALUES ('votre.adresse@exemple.fr', now())
ON CONFLICT (email) DO NOTHING;
```

L'adresse doit être écrite **en minuscules et sans espaces** : c'est la forme
normalisée que le code compare, et une majuscule y serait invisible et
silencieuse. Une connexion suffit ensuite à créer le compte, puis `grant-role`
depuis un environnement qui a un shell.

### Secrets GitHub

Presque tous sont des **secrets d'environment** — Settings → Environments →
`preview` / `production` → *Environment secrets* — et non des secrets de dépôt.
Un job ne voit que ceux de l'environment qu'il déclare, plus ceux du dépôt.

| Secret | Portée | Usage |
|---|---|---|
| `RENDER_DEPLOY_HOOK_PREVIEW` | environment `preview` | URL du deploy hook Render preview |
| `RENDER_DEPLOY_HOOK_PROD` | environment `production` | URL du deploy hook Render prod |
| `RENDER_API_KEY` | **dépôt** | Clé d'API Render — injecte `APP_VERSION` avant chaque hook (#162) |
| `VERCEL_TOKEN` | les deux environments | Token CLI Vercel |
| `VERCEL_ORG_ID` | les deux environments | ID de l'organisation Vercel |
| `VERCEL_PROJECT_ID` | les deux environments | ID du projet Vercel — **valeurs différentes** (cf. plus bas) |
| `SITE_ACCESS_CODE` | les deux environments | Code d'accès du site, pour le contrôle après publication (#1951) |
| `AUTH_REDIRECT_BASE_URL` | environment `preview` (facultatif sur `production`) | URL publique du site, même contrôle |

`RENDER_API_KEY` se crée dans le dashboard Render → *Account Settings* → **API
Keys** ; sa valeur n'est affichée qu'à la création. Elle est portée par le compte
et couvre les deux services, d'où une **saisie unique au niveau dépôt**.

C'est le seul secret dans ce cas, et le compromis est à connaître : c'est aussi
le plus puissant du lot — un deploy hook ne sait que déclencher un déploiement,
cette clé écrit sur toute l'infrastructure Render du workspace. Un secret de
dépôt est lisible par **tout workflow de n'importe quelle branche**, là où un
secret d'environment `production` protégé par une *required reviewer* ne se
délivre qu'après approbation. La déplacer sur les deux environments (même valeur,
saisie deux fois) resserre cette portée sans rien changer au workflow.

À ne pas confondre avec les `RENDER_DEPLOY_HOOK_*`, qui ne sont **pas** des
jetons d'API : un deploy hook déclenche un déploiement et rien d'autre, il
n'ouvre aucun accès à `api.render.com/v1`. D'où une clé distincte pour écrire
`APP_VERSION`.

Le service visé, lui, ne se saisit pas : il est **extrait du deploy hook**
(`…/deploy/srv-…`), ce qui interdit par construction de pousser la version prod
sur la preview. Sans la clé — ou avec une clé révoquée — le job échoue et rien
n'est déployé : ce n'est pas un secret optionnel.

`VERCEL_PROJECT_ID` est le seul dont la **valeur** diffère d'un environment à
l'autre : l'ID de `data-triathlon-preview` sur `preview`, celui de
`data-triathlon` sur `production`. C'est ce qui route la preview vers le second
projet Vercel (#172) sans qu'aucun job n'ait à nommer sa cible.

`VERCEL_TOKEN` et `RENDER_API_KEY` **n'expirent pas** et n'ont pas de rotation
programmée : c'est un choix, pas un oubli (#259). Une rotation régulière sur une
infrastructure tenue par une poignée de bénévoles coûterait plus qu'elle ne
protège, le jour où la clé n'est plus valable étant un déploiement qui échoue —
bruyamment, sans rien casser en production. Les deux se révoquent en revanche
**immédiatement** au moindre doute de fuite (dashboard Vercel / Render →
*Account Settings*), la révocation ne touchant aucun service en marche.

### GitHub Pages (documentation) — une seule bascule

Le dépôt était en mode *legacy* (Settings → Pages → « Deploy from a branch »,
`main` + `/docs`). Après merge de `pages.yml`, basculer la source **une fois** :

```bash
gh api --method PUT repos/Triathlon-Club-Nantais/data-triathlon/pages \
  -f build_type=workflow
```

ou Settings → Pages → Source → *GitHub Actions*. Tant que la bascule n'est pas
faite, `deploy-pages` échoue : le service refuse un déploiement par workflow
quand la source est encore une branche. Aucun secret à créer — le
`GITHUB_TOKEN` du workflow suffit, avec les `permissions:` déclarées dedans
(`pages: write`, `id-token: write`), le défaut du dépôt étant `read`.

Le site publie `docs/` moins ce que `docs/_config.yml` exclut : `superpowers/`
et `test/` sont des documents de travail, ils restent lisibles dans le dépôt.
Pages est figé sur **Jekyll 3.10**, sans `render_with_liquid` — un fichier
publié qui ouvre une variable Liquid (deux accolades ouvrantes, courant dans les
blocs JSX) casse le build, y compris à l'intérieur d'un bloc de code : Liquid
passe avant Markdown. L'exclusion est ce qui met les plans à l'abri ; dans une
page **publiée**, il faut entourer le passage des balises Liquid `raw` /
`endraw`.

### Code scanning — CodeQL, deux analyses distinctes (#394)

Deux analyses CodeQL tournent en parallèle sur le dépôt, sans lien l'une avec
l'autre malgré un nom de mécanisme partagé (« dynamic/github-code-scanning/codeql ») :

- **`code-quality`** — déjà en place avant #394, non désactivable depuis
  l'API ni l'UI classique de default setup : c'est une fonctionnalité distincte
  (aperçu « Code quality »), dont les alertes ne sont exposées par aucune route
  REST (constaté dans le sondage `docs/superpowers/specs/2026-08-04-code-quality-codeql-sondage.md`).
- **`code-scanning` (sécurité)** — activée par #394. `GET
  /repos/…/code-scanning/default-setup` répondait `"state": "not-configured"` :
  le dépôt n'avait **aucun SAST** malgré l'analyse qualité qui tournait déjà
  (constat A08-1 de l'audit OWASP). Activée via :

  ```bash
  gh api --method PATCH repos/Triathlon-Club-Nantais/data-triathlon/code-scanning/default-setup \
    --input - <<'JSON'
  {
    "state": "configured",
    "query_suite": "default",
    "languages": ["python", "javascript-typescript", "actions"],
    "runner_type": "standard"
  }
  JSON
  ```

  Vérifié après coup : `code-scanning/alerts` et `code-scanning/analyses`
  rendent désormais du contenu (3 analyses, une par langage), là où ils
  répondaient `404 no analysis found` avant l'activation — c'est la default
  setup qui ne tournait pas, pas une question de filtrage. Le paramètre
  `query_suite` de cette API n'accepte que `default` / `extended` : il n'existe
  pas de valeur « security-and-quality » à ce niveau, contrairement au
  paramètre `queries:` d'un workflow CodeQL explicite — la distinction
  sécurité/qualité est portée par deux mécanismes séparés, pas par un choix de
  suite sur l'un des deux.

  Le langage `actions` est inclus : les requêtes de sécurité GitHub Actions
  (injection de commande, cache poisoning, permissions manquantes…) relèvent
  du même A08 (intégrité logicielle) que le constat d'origine.

**Non traité par #394, à noter pour qui reprendrait le sujet** : la propriété
d'organisation `github-codeql-config-file`, qui doit fusionner
`.github/codeql/codeql-config.yml` (filtrage `backend/alembic/versions` et
`backend/tests/fixtures`) dans la configuration générée, n'a jamais été posée
sur ce dépôt — `GET /repos/…/properties/values` n'en rend aucune trace (réponse
`[]`, aucune valeur explicite déclarée). Vérifié après l'activation de #394 :
le groupe de log « Augmented user configuration file contents » du run de
sécurité ne contient aucun `paths-ignore`. C'est un reste du sondage du
2026-08-04 (§7, « reste à faire ») jamais posé, indépendant de #394 : la poser
demanderait un `PATCH /repos/…/properties/values` au niveau organisation, hors
périmètre d'un chore sur un seul dépôt.

### SAST dans le lint — ruff `S` (flake8-bandit)

CodeQL vit côté GitHub ; le second filet vit dans la CI et sur le poste du
développeur. `S` est activé dans `backend/pyproject.toml` : bandit est **déjà
embarqué dans ruff**, donc aucune dépendance ni job de CI en plus, et
`uv run ruff check .` (déjà bloquant) suffit à le faire tourner.

Les deux outils ne voient pas les mêmes choses — à l'activation, **6 des 7
constats de ruff `S` étaient invisibles pour CodeQL**, et les 6 alertes CodeQL
ouvertes sont invisibles pour ruff. Ce qui a été traité :

- `S314` — `xml.etree` sur les flux scrapés (timepulse, wiclax) : parsing
  basculé sur **defusedxml**, qui refuse les bombes d'entités.
  `backend/tests/test_xml_hardening.py` verrouille le comportement.
- `S105` / `S104` — faux positifs sur des constantes d'URL, et le bind
  `0.0.0.0` volontaire du serveur de dev : `# noqa` motivés sur place.

`tests/**` est neutralisé via `per-file-ignores` : les tests ne sont pas une
frontière de confiance, et `S101` (`assert`) y sort 5347 fois.

### Merge queue de `main` : le check requis `ci-ok` (#920)

Le ruleset `main` (id 18000488) porte une merge queue (`ALLGREEN`) et une règle
`required_status_checks` sur le seul contexte `ci-ok`. Sans cette règle,
`ALLGREEN` n'attend rien : la queue fusionnait sans CI. Un agrégateur plutôt que
la liste des jobs, pour que renommer un job ou changer la matrice des shards ne
casse pas la règle.

```bash
# Poser la règle (à refaire si le ruleset est recréé)
gh api repos/Triathlon-Club-Nantais/data-triathlon/rulesets/18000488 > /tmp/ruleset.json
jq '{name, target, enforcement, conditions, bypass_actors,
     rules: (.rules + [{type: "required_status_checks", parameters: {
       strict_required_status_checks_policy: false,
       required_status_checks: [{context: "ci-ok"}]}}])}' /tmp/ruleset.json \
  | gh api -X PUT repos/Triathlon-Club-Nantais/data-triathlon/rulesets/18000488 --input -
```

Vérification : mettre une PR en queue et constater un run `merge_group` de
`ci.yml`, que la queue attend avant de fusionner.

### Environments GitHub — requis, et un garde-fou optionnel

Les *Environments* `preview` et `production` sont **nécessaires** : les deux jobs
les déclarent, et c'est `preview` qui porte le `VERCEL_PROJECT_ID` du projet
preview (voir plus haut).

L'environment `production` porte une **required reviewer** (tjarrier,
cldudouyt, MathieuHerrmann) : un tag `v*` déclenche la CI, mais la mise en
production attend une validation manuelle, et `prevent_self_review` interdit à
l'auteur du tag de s'approuver lui-même.

**Seul un tag `v*` posé sur `main` part en production** (#960), par trois verrous :

1. **Ruleset de tags** (target `tag`, motif `refs/tags/v*`) : création, mise à
   jour et suppression réservées aux admins (bypass list). Un collaborateur
   `write` ne peut plus poser de tag de release.
2. **Politique de déploiement de `production`** : *Selected branches and tags*,
   règle de tag `v*`. Les secrets de l'environment ne sont exposés à aucune
   autre ref, pas même un `workflow_dispatch` depuis une branche.
3. **Contrôle d'ascendance** dans `deploy-production` :
   `git merge-base --is-ancestor "$GITHUB_SHA" origin/main` avant tout appel
   Render ou Vercel. Défense en profondeur seulement : un push de tag exécute le
   `deploy.yml` du commit taggé, qui peut l'avoir retiré. Les points 1 et 2 sont
   la vraie barrière.

```bash
repo=repos/Triathlon-Club-Nantais/data-triathlon
# 1. Ruleset de tags (bypass : rôle Admin du dépôt, actor_id 5)
jq -n '{name: "release tags", target: "tag", enforcement: "active",
  conditions: {ref_name: {include: ["refs/tags/v*"], exclude: []}},
  rules: [{type: "creation"}, {type: "update"}, {type: "deletion"}],
  bypass_actors: [{actor_id: 5, actor_type: "RepositoryRole", bypass_mode: "always"}]}' \
  | gh api -X POST $repo/rulesets --input -
# 2. Politique de l'environment, et pas d'auto-approbation
gh api -X PUT $repo/environments/production --input - <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true},
 "prevent_self_review": true,
 "reviewers": [ …reviewers actuels, à relire avant envoi… ]}
JSON
gh api -X POST $repo/environments/production/deployment-branch-policies -f name='v*' -f type=tag
```

## Batches de production — `batch.yml` (#47)

Les batches de mise à jour des résultats (`rescrape-db`, import d'une liste
d'URL) ne tournent **pas** dans le service web : celui-ci est sur l'offre
gratuite, un seul process, et un batch de plusieurs dizaines de minutes y
priverait le site public de sa ressource. Ils tournent sur un runner GitHub
Actions, qui lance la CLI.

### Après le premier rescrape timepulse d'un environnement (#1004)

Une épreuve timepulse importée avant le 27/08 porte un nom nu, et son premier
rescrape crée à côté d'elle les épreuves qualifiées par parcours (#674) : les
mêmes résultats sont alors comptés deux fois. Une fois ce rescrape réussi,
depuis `backend/` et sur la base concernée :

```bash
uv run python -m app.cli purge-timepulse-duplicates            # liste, n'écrit rien
uv run python -m app.cli purge-timepulse-duplicates --yes --by-email <adresse admin>
```

Seule une épreuve dont **chaque** dossard nommé est repris par une épreuve
qualifiée de même URL et même date est supprimée, journalisée au nom de
`--by-email`. La commande devient sans objet une fois les deux bases nettoyées.

### Reprise des doublons d'athlètes : `reconcile-athletes` (#906, epic #1146)

Geste **ponctuel**, à lancer une fois l'epic #1146 déployée (migrations
`b7e41c9d2a58` à `e1f3a5c7b9d2` appliquées), depuis `backend/` et sur la base
concernée, par la même ouverture de pare-feu que ci-dessus. Preview d'abord,
production ensuite :

```bash
uv run python -m app.cli reconcile-athletes --json > simulation.json    # le plan, rien d'écrit : à relire
uv run python -m app.cli reconcile-athletes --yes --by-email <adresse admin> --plan-from simulation.json --json > application.json
uv run python -m app.cli reconcile-athletes --json                      # contrôle : "operations" vide
```

- **Relire la simulation** avant d'appliquer : `families` donne les volumes par
  famille (ordres de grandeur attendus en production d'après les mesures du
  2026-09-24 : ~2 950 fusions de noms virgulés, ~1 930 de mêmes clés, quelques
  milliers d'inversions et de concaténations), `operations` chaque geste, `review`
  ce qui restera à trancher dans `/admin/identites`.
- **`--plan-from` applique exactement le plan relu**, pas un plan recalculé
  sur une base qui a bougé entre-temps ; une transaction par opération, donc une
  interruption ne laisse aucune fusion à moitié faite. Après un Ctrl-C, relancer
  une **nouvelle simulation** puis l'appliquer : elle ne contient plus ce qui est
  fait. `errors` liste les opérations devenues impossibles entre-temps (fiche
  supprimée, nouvelle épreuve commune, fiche tenue par un import : `409`).
- **La progression sort sur stderr** (phases du calcul, puis une ligne toutes les
  100 opérations), à garder visible : en production, l'application compte
  plusieurs milliers de transactions à distance. `--no-progress` la coupe.
- **Contrôle SC-001** après coup, en lecture seule : la requête de #907 (groupes
  par clé désaccentuée) ne doit plus rendre que les groupes laissés en revue, et
  `SELECT count(*) FROM athletes WHERE homonym_rank > 0` ne plus compter que de
  vrais homonymes (deux dossards sur une même épreuve).

### La production exécute la version déployée (#1929)

`batch.yml` vient toujours de `main`, mais un batch de **production** exécute la
CLI du tag en ligne : le workflow lit
`https://data.triathlon-club-nantais.com/api/v1/version`, puis se place sur ce
tag (`.github/scripts/checkout-deployed-version.sh`) avant d'installer les
dépendances. La preview reste sur `main`.

Version illisible (backend éteint ou front en panne), valeur qui n'est pas un tag
`vX.Y.Z`, tag introuvable ou hors de `main` : le job échoue avant toute écriture,
sans repli sur `main`. Une commande ajoutée au workflow mais absente de la version
déployée échoue à son étape (« No such command »), avec une annotation qui la
nomme : publier un tag. Il en va de même d'une option nouvelle (« No such
option »), sans annotation.

### Deux environments dédiés : `batch-preview` et `batch-production`

Un par base. Les deux environments ne portent **pas les mêmes secrets** parce
qu'ils ne visent pas la même infrastructure : la preview vit sur Supabase, la
production sur Azure PostgreSQL Flexible Server (voir `docs/infra-azure.md`).

| Secret | Portée | Usage |
|---|---|---|
| `DATABASE_URL` | environment `batch-preview` | Base de preview (Supabase, hôte pooler) |
| `DATABASE_URL` | environment `batch-production` | Base de production (Azure PG Flexible) |
| `AZURE_CLIENT_ID` | environment `batch-production` | Fédération OIDC — service principal `gh-batch-data-triathlon` |
| `AZURE_TENANT_ID` | environment `batch-production` | Tenant du service principal |
| `AZURE_SUBSCRIPTION_ID` | environment `batch-production` | Souscription contenant le serveur PG |
| `AZURE_RESOURCE_GROUP` | environment `batch-production` | RG du serveur PG (`TCN_Data_BDD`) |
| `AZURE_POSTGRES_SERVER` | environment `batch-production` | Nom du serveur (`tcndatabdd`) |
| `SLACK_DIGEST_WEBHOOK_URL` | environment `batch-production` | Webhook Slack du bureau pour le point hebdomadaire (#1363), distinct de `SLACK_OPS_WEBHOOK_URL` (ops, secret de dépôt) |
| `AUTH_REDIRECT_BASE_URL` | environment `batch-production` | URL publique du site, pour lier les épreuves du point hebdomadaire (sans lien si vide) et purger le cache des épreuves en fin de batch (sautée si vide ; à poser aussi sur `batch-preview` pour la preview) |

C'est l'environment, et lui seul, qui décide de la base écrite : rien dans le
script du workflow ne la nomme. La cible est choisie par l'entrée `target`, avec
un défaut `preview` — un lancement manuel distrait ne doit pas écrire chez les
adhérents — et un repli sur `production` quand aucune entrée n'est fournie,
c'est-à-dire pour les exécutions **planifiées**.

Les cinq secrets `AZURE_*` ne sont ni sensibles au sens strict (ce sont des
identifiants publics de la souscription) ni des jetons long-lived. Ils sont
posés en secrets pour que rien de l'infrastructure Azure ne fuite dans les
logs GHA. Le seul secret à vrai dire *puissant* est l'accès Azure lui-même, et
il n'existe que sous forme de jeton OIDC éphémère, émis par GitHub à ce job
précis et accepté par Azure via le federated credential dont le `subject`
mentionne l'environment nominativement.

Côté application, la cible n'est **pas** un choix offert dans l'écran : elle vient
du réglage `GITHUB_BATCH_TARGET` de l'instance. L'administration de la preview
écrit dans la base de preview, celle de la production dans la sienne ; un champ
dans le formulaire permettrait à l'une d'écrire chez l'autre.

**Environment dédié, et non `Production`** — deux raisons, toutes deux
constatées sur le dépôt :

- `Production` **ne porte pas** de `DATABASE_URL` : ses secrets sont les jetons
  de déploiement (Render, Vercel). L'URL de la base vit côté Render, en variable
  de service. Il n'y a donc rien à réutiliser ;
- `Production` porte une **`required_reviewers` active**. Un job qui la déclare
  ne démarre qu'après approbation humaine — excellent pour un déploiement,
  rédhibitoire pour une action déclenchée depuis un écran : le batch resterait
  en attente pendant que l'interface annonce « en cours ».

Et pas un **secret de dépôt** non plus : il serait lisible par tout workflow de
n'importe quelle branche (cf. le compromis assumé de `RENDER_API_KEY` plus
haut), ce qui est la pire portée pour la base de production.

Ce qui contrôle l'accès ici, c'est d'abord la **politique de branche** des deux
environments (#903) : *Deployment branches and tags → Selected branches → `main`*.
Un job qui déclare `batch-production` ou `batch-preview` depuis une autre ref
(un `workflow_dispatch` sur une branche, un workflow modifié dans une PR) est
refusé à l'entrée de l'environment, avant d'avoir vu `DATABASE_URL` ou obtenu
un jeton OIDC. Rien ne casse : le backend dispatche toujours sur `REF = "main"`
(`backend/app/services/batch_runs.py`), et le `schedule` tourne sur la branche
par défaut. Le pouvoir `batch:run` décide ensuite, côté application, qui peut
lancer un batch depuis l'écran.

```bash
for env in batch-production batch-preview; do
  gh api -X PUT repos/Triathlon-Club-Nantais/data-triathlon/environments/$env \
    -F 'deployment_branch_policy[protected_branches]=false' \
    -F 'deployment_branch_policy[custom_branch_policies]=true'
  gh api -X POST repos/Triathlon-Club-Nantais/data-triathlon/environments/$env/deployment-branch-policies \
    -f name=main -f type=branch
done
```

Vérification : `batch.yml` depuis `main` avec `target: production`,
`mode: rescrape`, `limit: 1`, `dry_run: true` passe ; le même dispatch depuis une
autre branche est refusé.

### L'hôte de la base : viser le **pooler**, pas la connexion directe

C'est le piège de cette configuration côté Supabase, et il ne se devine pas.

Les runners GitHub hébergés **n'ont pas d'IPv6**, alors que l'hôte de connexion
directe de Supabase (`db.<ref>.supabase.co`) résout en IPv6 seule sur les projets
récents. Une `DATABASE_URL` pointant dessus donne un **échec de connexion
réseau** au démarrage du batch, sans le moindre rapport apparent avec le code.

Le secret doit donc porter l'hôte du **pooler** (`…pooler.supabase.com`),
joignable en IPv4, en mode *session* (port 5432) et non *transaction*
(port 6543) : ce dernier ne supporte pas les instructions préparées côté
serveur, que psycopg 3 crée de lui-même dès qu'une requête a tourné cinq fois
sur une connexion (#1136). En transaction, les connexions actives échoueraient
sur `prepared statement "_pg3_…" already exists`.

Vérification, à faire **avant** tout batch réel : lancer `batch.yml` en
`mode: rescrape`, `limit: 1`, `dry_run: true`. Vert en moins d'une minute.

### L'hôte Azure : ouvrir le pare-feu au run (#243)

Le serveur PostgreSQL de production est un Azure Flexible Server protégé par
liste d'IP (voir `docs/infra-azure.md` pour l'inventaire). Les runners GHA
hébergés n'ont ni IP fixe, ni range assez étroit pour un allowlist statique :
`api.github.com/meta` publie plusieurs milliers d'adresses. Deux options
écartées, chacune pour une bonne raison :

- **« Allow public access from any Azure service »** — trop large sur une base
  d'adhérents, exposerait à toute VM Azure tierce.
- **Self-hosted runner** — sur-dimensionné pour quelques exécutions par jour et
  réintroduit la dépendance à une machine.

La voie retenue est une **ouverture *just-in-time*** : un step ajoute l'IP du
runner en règle firewall nommée `gh-batch-<run_id>`, un dernier step la
supprime en `if: always()`. La règle est donc imputable à une exécution
précise, et refermée même en cas d'échec du batch.

**Authentification Azure par OIDC**, sans secret long-lived. Le service
principal `gh-batch-data-triathlon` porte un rôle custom scopé au serveur —
`PG Firewall Rule Writer (tcndatabdd)`, actions `firewallRules/{read,write,delete}`
et rien de plus — et un federated credential dont le `subject` mentionne
`batch-production` : le jeton n'est délivré qu'à ce job. Toute la mise en
place tient dans quatre commandes `az`, décrites dans l'issue #243.

Diagnostic si le batch échoue au step `Open Azure firewall` :

- `azure/login` KO → `subject` du federated credential ne correspond pas
  exactement à `repo:Triathlon-Club-Nantais/data-triathlon:environment:batch-production`,
  ou `AZURE_CLIENT_ID` / `AZURE_TENANT_ID` erronés.
- `az … firewall-rule create` KO → l'assignation de rôle n'est pas visible
  (propagation courte, mais réelle), ou le scope ne cible pas le serveur.

Vérification, à faire **avant** tout batch réel : lancer `batch.yml` en
`target: production`, `mode: rescrape`, `limit: 1`, `dry_run: true`. Vert en
moins d'une minute. Pendant l'exécution, la règle `gh-batch-<run_id>` est
visible via `az postgres flexible-server firewall-rule list -g TCN_Data_BDD -s tcndatabdd` ;
après, elle a disparu.

### Lancer un batch sans l'interface

C'est le repli quand l'interface d'administration est indisponible, et c'est
aussi la seule voie tant que la partie applicative n'est pas déployée : onglet
**Actions** → *Batch* → **Run workflow**, puis renseigner le mode et ses options.
Les entrées y sont les mêmes que celles envoyées par l'interface.

Deux propriétés du workflow à connaître avant d'y toucher :

- **aucune entrée n'est interpolée dans un script** — elles transitent par `env:`
  et sont lues citées. Une valeur d'entrée vient d'un fichier téléversé par un
  humain, et un `run:` la substituerait avant le shell, sur une machine qui
  détient la base de production. `backend/tests/test_workflows.py` tient la
  règle ;
- **un seul batch à la fois par base** (`concurrency: batch-<cible>`), et un job
  borné à deux heures. Le groupe porte la cible : un batch de preview
  n'empêche pas un batch de production, ce sont deux bases. Sans la borne de
  durée, une exécution coincée rendrait tout lancement impossible six heures
  durant.

Le bilan sort en **trois** formes : les 200 derniers Ko du rapport texte dans le
résumé de l'exécution, le rapport entier en artefact `rapport-<id>`, et la charge
`--json` en artefact `bilan-<id>.json` (90 jours chacun). Un batch dont
**toutes** les épreuves échouent sort en code 1 et rend l'exécution rouge ; un
échec partiel reste vert, avec le détail des épreuves fautives dans le bilan.

Le résumé est borné parce que la plateforme refuse **en entier** un
`$GITHUB_STEP_SUMMARY` de plus d'1 Mo : il ne tronque pas, il perd tout. Le
journal de scraping d'une seule épreuve suffit à l'atteindre (mesuré à 1029 Ko
sur le run 31202351491), d'où l'artefact séparé.

### Les gros imports partent sur le batch (#2001)

Un import lancé depuis le site d'un événement Klikego de plus de 1000 participants
lance `batch.yml` (mode `urls`) au lieu de tourner dans le process web. Il faut
donc `GITHUB_BATCH_TOKEN` et `GITHUB_BATCH_TARGET` sur l'instance : sans jeton, la
personne lit que l'épreuve est trop grande et rien n'est importé. Ce chemin
n'exige aucune session. Le bornent : le plafond de débit d'import, un batch déjà en
cours, un lancement par minute et des quotas sur 24 h glissantes (en mémoire du
process, un redémarrage les remet à zéro) :

| Demandeur | Ses lancements | Refus dès que le total du site atteint |
| --- | --- | --- |
| Visiteur, ou compte non adhérent | 2 par adresse IP | 10 |
| Adhérent connecté | 5 par compte | 25 |

Le total compte tous les lancements, les deux publics confondus. L'adresse IP est la
clé des plafonds de débit (`rate_limit_key`) : **sans `FRONTEND_PROXY_SECRET`**, les
visiteurs passés par le front partagent des adresses de sortie Vercel.

**Avant de poser un tag qui porte ce chemin**, vérifier que le service de production
a `GITHUB_BATCH_TARGET=production` : le défaut est `preview`, et l'épreuve partirait
dans la mauvaise base. Ces lancements portent un `correlation_id` en `web-` : leur
échec alerte l'équipe (`notify-failure.yml`), et `/admin/batches` les dit « Visiteur ».

### Le jeton d'accès à la plateforme

Le réglage `GITHUB_BATCH_TOKEN` de l'instance porte un jeton **fine-grained**,
restreint à ce dépôt, avec la seule permission `actions: write`.

**Cette permission vaut pour tout le dépôt, pas pour `batch.yml`** (#1058). Son
détenteur peut :

- déclencher **n'importe quel** workflow à `workflow_dispatch`, avec les entrées
  de son choix : `batch.yml` avec `target=production`, `render-sleep.yml` avec
  `action=suspend` sur la production ;
- annuler ou relancer des exécutions ;
- supprimer des exécutions, leurs journaux et leurs artefacts, dont les
  `rapport-<id>` et `bilan-<id>` qui gardent la trace des batches ;
- activer ou désactiver des workflows. Désactiver `render-sleep.yml` arrête la
  veille des deux services : entre 23 h 15 et 2 h 15 UTC, la production reste
  éteinte jusqu'au prochain déploiement (le dispatch de `Render-wake` échoue et
  alerte Slack, #1320) ; le reste du temps, le quota part en silence.

**Risque résiduel accepté** : la frontière preview/production tient à
`GITHUB_BATCH_TARGET` et au pouvoir `batch:run`, donc à l'application, jamais au
jeton. Un jeton qui fuit depuis n'importe quelle instance, preview comprise,
lance un batch sur la production, `batch-production` n'ayant volontairement aucun
reviewer. La protection est donc celle des variables Render et des journaux.

**Un jeton distinct par instance Render** (#1058) : la preview et la production
portent chacune leur propre `GITHUB_BATCH_TOKEN`, jamais le même. Révoquer celui
de la preview (fuite, départ d'un exploitant) ne coupe donc pas les lancements de
la production, et inversement. Ce découpage ne réduit pas la portée de chaque
jeton, qui reste celle décrite ci-dessus : il borne seulement ce qu'une
révocation emporte. Nommer chaque jeton d'après son instance dans l'écran
*Fine-grained tokens* (par exemple `batch-preview`, `batch-production`) suffit à
savoir lequel régénérer.

**Vide est un état légitime**, même politique que les réglages `AUTH_*` : le
lancement s'annonce alors non configuré et le reste du site est intact. Les deux
refus possibles portent des messages **distincts**, et c'est ce qui rend le
diagnostic possible sans accès aux journaux :

| Message rendu | Cause |
|---|---|
| « Le lancement de batches n'est pas configuré sur ce site. » | réglage absent |
| « Le jeton d'accès … est expiré ou révoqué. » | 401/403 de la plateforme |

Un jeton fine-grained expire — un an au plus. Le régénérer se fait dans
*Settings → Developer settings → Fine-grained tokens*, puis mise à jour du
réglage sur Render. Aucune autre action n'est requise : le workflow, lui, ne
connaît pas ce jeton.

**Ce sont les seules échéances de l'infrastructure** (une par instance), et elles
ne se recopient pas ici : une date écrite dans un document diverge à la première
régénération. La source qui fait foi est l'écran *Fine-grained tokens*, qui
affiche l'expiration de chaque jeton ; GitHub prévient par courriel une semaine
avant. Le jour où l'une tombe sans avoir été vue, le symptôme est borné à son
instance : l'écran de lancement des batches refuse en nommant la cause (tableau ci-dessus), et rien d'autre du site
ne bouge (#259).

### Passage hebdomadaire : `schedule` (#47, #1271)

```yaml
schedule:
  - cron: "0 3 * * 1"   # lundi 3 h UTC
```

Une occurrence planifiée ne lance **que** quatre étapes, en production : la purge
de rétention (#1158), la relecture des licenciés (#1202), le balayage des
athlètes orphelins (`purge-orphans`, #1271), puis le point de la semaine
(`weekend-digest`, #1363, étape « Post weekend digest »). Ce dernier poste sur
le webhook Slack du bureau les podiums des membres du club de la semaine écoulée et le nombre d'éléments à traiter par file (#1952),
ne dépend d'aucune étape précédente, et un échec Slack rougit le run (donc
`notify-failure`). Une épreuve importée à partir du lundi attend le point suivant (#2129).
Elle ne lance
**ni** `rescrape-db` **ni** le géocodage (#1271) : les étapes « Run batch » et
« Geocode new courses » portent `github.event_name != 'schedule'`, et le résumé
comme les artefacts du batch sont sautés avec elles. Sept runs planifiés du
17/08 au 28/09/2026 ont échoué sans manquer à personne, et le lancement manuel
depuis `/admin/batches` (modes `rescrape` et `urls`) couvre la reprise à la
demande. Elle met à jour les participations existantes, temps, rangs et splits
compris (détail et protections : `backend/app/cli/AGENTS.md`).

Une occurrence planifiée ne porte **aucune entrée** : c'est la raison du repli
`|| 'production'` sur `environment` et `concurrency`. Sans lui, le cron
hériterait du défaut `preview` et ne purgerait jamais la base réelle, une panne
qu'on ne découvre qu'en cherchant pourquoi les durées publiées ne sont plus
tenues.

Une occurrence planifiée est soumise au même verrou de concurrence qu'un
lancement manuel : elle est ignorée si un batch tourne déjà. C'est voulu.

**Deux pièges, tous deux silencieux :**

1. **GitHub désactive les workflows planifiés d'un dépôt sans activité depuis
   60 jours** (D13). Rien ne casse, rien n'est notifié : le cron cesse
   simplement de se déclencher. Un dépôt actif ne le rencontre pas, mais une
   période creuse suffit. La seule parade est de le constater, d'où le rappel
   de suivi à J+30 et le contrôle de SC-007 (quatre échéances consécutives sans
   intervention).
2. **La durée.** Le job est borné à 120 minutes, et l'import paie aujourd'hui
   deux requêtes par participant contre une base distante (issue #258) : une
   reprise **manuelle** complète peut atteindre la borne. Elle sort alors
   **rouge**, ce qui est bruyant et donc acceptable ; la borner au besoin par
   `provider`, `older_than` ou `limit`.

**Les licenciés du club se relisent avant la reprise** (#1202) : l'étape
« Sync club members » lance `sync-club-members`, qui relit la page FFTri du
club et remplace la saison en cours (rattachements manuels gardés), puis
recalcule ce qui compte pour le club. Jamais en mode `urls` ni en dry-run. Elle
tourne même si la purge de rétention a échoué, et son propre échec (page
illisible) rougit le run sans empêcher la reprise. Rapport dans le résumé du
run, section « Licenciés du club ».

**Le géocodage suit la reprise manuelle** (#975) : l'étape « Geocode new
courses » lance `geocode-courses --limit 300` après une reprise réussie, jamais
sur la planification, en mode `urls` ni en dry-run. C'est le seul passage qui
remplit la carte des épreuves (`GET /stats/events-geo` ne géocode plus à la
volée). Nominatim coûte 1 à 2 s par épreuve : la borne tient l'étape à une
dizaine de minutes, et le reste passe à la reprise suivante. Elle est en
`continue-on-error`, pour qu'un Nominatim muet ne fasse pas rougir un batch
dont les épreuves ont abouti.

**Les athlètes orphelins sont balayés chaque semaine** (#1271) : l'étape
« Purge orphan athletes » lance `purge-orphans` (`athlete_repository.delete_orphans`),
sur la **seule** planification. Ce balayage ne tournait qu'en fin de
`rescrape-db`, que la planification ne lance plus. Les chemins d'édition
(suppression, fusion, reprise d'une épreuve) nettoient déjà leurs propres
candidats ; seule la réassignation d'un dossard par un import web d'une épreuve
déjà en base laisse une fiche vidée, visible à 0 résultat dans la recherche
jusqu'au balayage suivant. Un lancement manuel reste inchangé : sa reprise
balaie déjà en fin de batch. Un import concurrent qui rattache un orphelin
(#1100) reporte le balayage au passage suivant, sans rougir le run. Rapport
dans le résumé du run, section « Athlètes orphelins ».

**Destinataire de la notification d'échec** (#922) : la plateforme ne notifie
que l'auteur de la dernière modification du fichier de cron, et la reprise a
échoué six lundis de suite sans que personne réagisse. `batch.yml` et
`render-sleep.yml` portent donc un job `notify` qui, sur un échec **planifié**
de `batch.yml` ou d'un lancement des timers Azure de `render-sleep.yml` (entrée
`alert`, #1010), appelle `notify-failure.yml` : il ouvre l'issue « Scheduled workflow
failing: <workflow> » (label `ops`), ou la complète si elle est déjà ouverte, au
plus une fois toutes les 12 heures (le coucher de la preview est horaire).
Gratuit, sans compte tiers ; seul besoin au-delà de la lecture, `issues: write`
sur ce job. Fermer l'issue une fois la cause corrigée : l'échec suivant en
rouvrira une.

**Slack** : chaque ouverture ou complément d'issue `ops` est aussi posté dans
le canal Slack d'ops, par le secret de dépôt `SLACK_OPS_WEBHOOK_URL` (webhook
entrant). Les appelants passent `secrets: inherit` à `notify-failure.yml`. Sans
le secret, ou si Slack ne répond pas, l'issue reste le seul canal et le job
n'échoue pas.

**Moniteur externe** : UptimeRobot, offre gratuite, compte
`it.triathlonclubnantais@gmail.com`. Deux moniteurs HTTP toutes les 5 min,
alertes **par e-mail** à cette adresse. L'intégration Slack (comme tout webhook)
est réservée aux offres payantes : refusée par l'API le 01/10 (`021-003`).

- **Front production (Vercel)** sur `https://data.triathlon-club-nantais.com/` ;
- **Backend production (Render)** sur
  `https://data-triathlon-vq6u.onrender.com/api/v1/health`.

La fenêtre de maintenance programmée d'UptimeRobot est payante. Le moniteur du
backend est donc **mis en pause par les timers Azure** autour de l'extinction
voulue (`infra/azure-functions/AGENTS.md`) : `Render-sleep` le met en pause
avant le coucher, `Render-wake` le réactive une fois `/api/v1/health` en ligne,
ou au bout de 10 min, pour qu'un lever raté se voie. Il couvre ce que `notify`
ne voit pas : un service tombé hors de tout workflow.

## Veille des services Render — `render-sleep.yml` (#528, #560)

Les deux services web se partagent **750 h d'instance par mois** sur tout le
workspace : au-delà, Render suspend l'ensemble des services free jusqu'au mois
suivant. Le mois faisant 730 h, deux services éveillés en permanence en
réclament 1460. Le workflow les couche, par l'API Render (`POST
/v1/services/{id}/suspend` et `/resume`, 202, jeton `RENDER_API_KEY` déjà présent
au niveau dépôt).

**Deux régimes, et c'est délibéré** :

| Service | Coucher | Lever |
|---|---|---|
| **production** | timer Azure `Render-sleep` à 23 h 15 (#1010) | timer Azure `Render-wake` à 2 h 15 (#1010, #885) |
| **preview** | timer Azure `Render-sleep-preview` à la minute 45 **de chaque heure** (#560, #1319) | **jamais par timer** : `deploy.yml` la reprend avant son deploy hook |

**Déclenché par Azure, sans `schedule` d'Actions** (#1157). Les trois timers
(`infra/azure-functions/AGENTS.md`) lancent le workflow par `workflow_dispatch`
avec `alert: true`. Le `schedule` d'Actions est *best effort* sans garantie de
délai : remesuré sur #842 puis #885, le lever de 2 h 15 démarrait avec 2 à 5 h
de retard, et le cron horaire de la preview ne passait que 4 à 7 fois par jour
au lieu de 24 (occurrences perdues, pas seulement retardées). Les crons sont
restés en secours jusqu'à la validation des timers, puis ont été retirés après
onze nuits consécutives sans échec (relevé du 13/10 au 24/10/2026 : 23 runs de
production et 276 couchers horaires de la preview, tous partis à la minute et
verts). Avec eux sont tombées les gardes qui ne servaient qu'au `schedule` :
l'abstention d'un coucher de production retardé après le lever, et le repli sur
un nom de cron inconnu.

La preview ne se rallume que pour servir la vérification post-déploiement, puis
se recouche au passage horaire suivant. C'est là qu'est le gros du quota : la
fenêtre nocturne seule ne rend que ~90 h par mois et par service (3 h par nuit
depuis #885), quand une preview qui ne s'éveille qu'à la demande en rend
plusieurs centaines.

**Le budget, avec le lever de 2 h (#885).** La production dort 3 h par nuit,
soit ~91 h sur un mois de 730 h : elle consomme ~639 h, et il reste **~111 h
par mois à la preview** (~3 h 40 par jour) avant d'atteindre 750 h. C'est le
compteur Render qui fait foi.

**Pourquoi chaque heure et non la nuit** (#560). Le régime d'origine ne
recouchait la preview qu'au coucher nocturne : une journée à plusieurs merges
sur `main`, donc plusieurs `deploy-preview`, la laissait éveillée du premier
déploiement jusqu'à la nuit, soit potentiellement une journée entière au
compteur. Elle ne reste désormais éveillée qu'une heure au plus après un
déploiement (~1 h 15 avec le délai de grâce ci-dessous). Le coucher nocturne
vise la **production seule** : suspendre un service déjà suspendu n'aurait rien
coûté, mais deux mécanismes qui se chevauchent se lisent moins bien qu'un seul.

**Le coucher horaire ne coupe jamais un déploiement**, et ce n'est pas un pari
sur ce que fait l'API Render d'un `suspend` reçu en plein build (question
ouverte que la documentation publique ne tranche pas). Avant tout `suspend`, le
job lit l'état du service et de son dernier déploiement (`GET
/v1/services?name=…`, qui porte déjà `suspended`, puis `GET
/v1/services/{id}/deploys?limit=1`) et **s'abstient** dans trois cas :

| Constat | Décision |
|---|---|
| Service déjà `suspended` | rien à faire : le passage horaire est muet, pas rouge |
| Dernier déploiement `created`, `queued` ou `*_in_progress` | reporté à l'heure suivante |
| Dernier déploiement terminé depuis moins de `GRACE_MINUTES` (15) | reporté à l'heure suivante |

Le délai de grâce couvre la vérification post-déploiement et l'écart entre le
`finishedAt` de Render et le service réellement prêt à répondre. Le `resume`, lui,
ne s'abstient **jamais** : il part même sur un service annoncé éveillé, parce que
laisser la production éteinte sur la foi d'un champ périmé coûte plus cher qu'un
appel inutile.

**Heure UTC, pas heure de Paris.** Les timers s'évaluent en UTC (pas de
`WEBSITE_TIME_ZONE` sur la Function App) : la coupure de production tombe entre
minuit et 3 h l'hiver, 1 h et 4 h l'été. Viser Paris à la minute demanderait
une bascule saisonnière à entretenir, pour une fenêtre qui reste nocturne dans
les deux cas.

**Minute 45 pour la preview, 15 pour la production.** `concurrency` ne garde
qu'un run en attente : si un run est déjà en cours (un lancement manuel, par
exemple), un coucher de la preview lancé à la même minute que le lever de
2 h 15 pourrait faire annuler celui de la production
(`Render-sleep-preview/run.ps1`).

**La procédure de vérification ci-dessous n'est pas touchée** : le `resume`
précède le deploy hook dans `deploy.yml`, sur les deux environnements. C'est
nécessaire (un deploy hook envoyé à un service suspendu ne le rallume pas), et
c'est aussi le filet d'un lever manqué : un déploiement rallume toujours sa
cible, même si `Render-wake` n'est pas passé. Le `workflow_dispatch` manuel
(`action: resume`, `target: production`) est l'autre parade. Un dispatch que
`Render-wake` ne parvient pas à lancer (jeton expiré) alerte le canal Slack
d'ops depuis Azure (#1320).

**Ce workflow ne déclare aucun environment, et c'est la condition pour qu'il
fonctionne.** L'environment `Production` porte une *required reviewer* (cf.
« Environments GitHub » plus haut) : un job qui le déclarerait, comme le fait
`deploy.yml` pour lire son deploy hook, mettrait le lever de 2 h en attente
d'une approbation humaine, donc laisserait le site éteint jusqu'au clic, tous
les matins. D'où la résolution des services **par leur nom** via
`GET /v1/services`, qui ne demande que `RENDER_API_KEY`, secret **de dépôt**.

Le prix de ce choix est que les noms vivent dans le workflow. Ils n'y sont pas
un secret (ce document les porte déjà en clair, à la différence des `srv-…`),
et un renommage dans le dashboard fait sortir le job **rouge** plutôt que de le
laisser viser un autre service : le filtre `name` de l'API n'étant pas une
égalité, le workflow n'agit que sur une correspondance exacte et **unique**.

**À constater au premier passage réel**, dans cet ordre (la documentation
publique de Render ne répond à aucun de ces points) :

1. **Sur la preview d'abord** (`workflow_dispatch` → `suspend`, `target:
   preview`), que suspend/resume est bien ouvert au plan **free**. Si l'API le
   refuse, tout le dispositif tombe et le repli est le plan payant sur la seule
   production (décision #530).
2. Ce que voit un visiteur pendant la fenêtre coupée : Render ne sert pas de page
   de maintenance, l'appel échoue en erreur de connexion. Vérifier que le front
   Vercel rend une erreur lisible et non une page blanche.
3. **Un cycle complet du régime horaire** (#560) : après un déploiement de la preview,
   voir sur le dashboard Render la preview réveillée par `deploy.yml`, le
   déploiement aller au bout sans être interrompu, puis le passage horaire
   suivant (celui d'après la grâce de 15 min) la recoucher. Et vérifier que les
   passages des heures suivantes sortent **verts et muets** (« déjà suspendu »).
4. **Le rythme d'appels**, 24 h/24 : deux `GET` puis au plus un `POST`
   par heure, ce qui reste très en deçà de tout rate-limit documenté par Render,
   mais, comme le reste de cette liste, non confirmé.

Le code rendu quand le service est **déjà** dans l'état demandé ne se constate
plus : depuis #560 le job lit `suspended` avant d'agir et n'envoie pas le
`suspend` dans ce cas. La question ne se poserait à nouveau que si ce champ
mentait.

Et le relevé qui reste dû : **les heures d'instance réellement consommées**
(dashboard Render → workspace → *Usage*), avant et après un mois plein de
routine. C'est lui qui dira si la routine suffit ou s'il faut basculer la
production sur un plan payant.

## Publier une version

```bash
# Preview : Actions → Deploy → Run workflow, branche main (ou celle d'une PR)
gh workflow run deploy.yml --ref main

# Production : taguer un commit de main
git checkout main && git pull
git tag v0.1.0
git push origin v0.1.0
```

## Migration qui n'obtient pas son verrou (#1983)

Sur PostgreSQL, `alembic/env.py` pose `lock_timeout = 5s` : une modification de
table qui attend derrière une longue transaction (import, batch) abandonne au
lieu de faire attendre toutes les lectures derrière elle. Le journal Render porte
`canceling statement due to lock timeout`, toute la montée de version est annulée
(une seule transaction), `uvicorn` ne démarre pas, le déploiement échoue et
[l'ancienne instance continue de servir](https://render.com/docs/deploys). Le
front n'est pas publié.

Quoi faire :

1. Attendre la fin de l'import ou du batch en cours (onglet Actions → *Batch*).
2. Relancer : **Actions** → le run *Deploy* en échec → **Re-run failed jobs**.
3. Si l'échec se répète, chercher la transaction qui tient le verrou :

   ```sql
   SELECT pid, state, now() - xact_start AS age, left(query, 80)
   FROM pg_stat_activity
   WHERE xact_start IS NOT NULL ORDER BY xact_start;
   ```

## Délais PostgreSQL (#1889)

| Qui | Connexion | Instruction | Verrou |
|---|---|---|---|
| API (web, imports compris) | 5 s | 60 s | défaut du serveur, borné par endroits dans le code |
| CLI de batch, scripts | 5 s | défaut du serveur | défaut du serveur |
| Migrations | 5 s | aucune | 5 s |

Valeurs dans `app/core/database.py` et `alembic/env.py`. La limite d'instruction
porte sur **chaque requête SQL**, pas sur la durée d'une requête HTTP ni d'un
import. L'attente d'un verrou consultatif (un import qui attend le précédent sur
la même URL) y échappe. Elle est posée par un `SET` après connexion, pas par le
paramètre de démarrage `options` qu'un pooler peut refuser ; elle suppose le
pooler Supabase en mode *session*, déjà imposé (#1136).

Vérification sur la preview, après déploiement : le service démarre, une page de
résultats se charge et un import aboutit. Une instruction interrompue laisse
`canceling statement due to statement timeout` dans le journal Render.

## Retour arrière après une migration (#1930)

La voie normale reste un **correctif en avant**. Tant que la migration d'une
nouvelle version échoue, rien n'est appliqué et l'ancienne instance continue de
servir. Si la migration **réussit** et que l'application plante ensuite,
l'ancienne instance ne sert que **jusqu'à son prochain redémarrage**, qui
échouera sur la révision inconnue : agir avant la veille de 23 h 15 UTC (preview :
à la minute 45 de l'heure).

### Migrations en deux temps

Une version **ajoute** (colonne nullable ou avec défaut serveur, table, index) ;
la suppression ou le renommage de ce que le code précédent lit encore part dans
la **version suivante**. L'ancienne instance sert pendant que la nouvelle migre,
les batches de production tournent sur la version déployée et ceux de la preview
sur `main`.

### Ce qui ne suffit pas

Le démarrage joue `alembic upgrade head` puis sert l'API. Une version
antérieure à la migration ne connaît pas la révision inscrite en base : Alembic
s'arrête et le service ne démarre pas. Il en va de même du
[Rollback du dashboard Render](https://render.com/docs/rollbacks), qui rejoue la
commande de démarrage (et coupe l'Auto-Deploy ; sur le plan gratuit, l'artefact
d'une ancienne version expire après 7 jours). Une version sans `app/serve.py`
demande en plus de remettre l'ancienne
[commande de démarrage](#la-commande-de-démarrage).

### Procédure

Entre la descente du schéma et la mise en ligne de la version précédente, **tout
redémarrage de la version fautive** relance `alembic upgrade head` et annule la
descente (réveil après 15 min sans trafic, reprise d'un service suspendu). On
lance donc le redéploiement d'abord et on descend le schéma au dernier moment.

Préparer avant de commencer :

- un **second relecteur** disponible : l'environment `production` interdit à
  celui qui lance le run de l'approuver ;
- hors de la veille de 23 h 15 à 2 h 15 UTC. Sinon, réveiller le service
  **avant** la descente (Actions → *render-sleep* → `resume`, `production`) :
  `deploy.yml` le reprendrait sinon après elle ;
- la révision cible, tête de la version à remettre en ligne :
  `git switch --detach <tag-précédent> && cd backend && uv run alembic heads` ;
- aucun autre run *Deploy* de production en cours ou en attente d'approbation
  (les refuser ou les annuler) : ils passent dans une file unique.

Si la version fautive **n'a pas de migration**, sauter l'étape 3.

1. **Suspendre les écritures** : ne lancer aucun batch, il tournerait avec la
   version fautive. Si le passage planifié du lundi 3 h UTC risque de tomber
   pendant l'opération, désactiver *Batch* dans Actions, et le réactiver ensuite.
2. **Lancer le redéploiement, sans l'approuver** : **Actions** → *Deploy* → le run
   du tag précédent → **Re-run all jobs**, puis attendre que `deploy-production`
   demande l'approbation. GitHub n'autorise la relance que
   [30 jours](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs) ;
   au-delà, poser un nouveau tag sur le **commit du tag précédent** (création des
   tags `v*` réservée aux admins) :

   ```bash
   git tag vX.Y.Z '<tag-précédent>^{commit}' && git push origin vX.Y.Z
   ```

   Dans les deux cas, c'est le `deploy.yml` **de ce commit** qui s'exécute : un
   tag antérieur à #1931 et #1933 construit le front après la bascule du backend
   et ne passe pas par la file.
3. **Redescendre le schéma depuis le code récent**, seul à connaître la
   migration. Relire d'abord les `downgrade` concernés : une colonne ou une table
   supprimée emporte ses données, et une migration de données dont le
   `downgrade` est vide ne les rétablit pas.

   ```bash
   # Depuis la version fautive, avec l'URL de la base visée
   # (dashboard Render ; jamais celle restée dans backend/.env) :
   git switch --detach <tag-fautif> && cd backend
   DATABASE_URL='<url de la base visée>' uv run alembic downgrade <révision>
   ```

   La base Azure n'accepte que les IP autorisées : ajouter la sienne au pare-feu
   **avant** l'étape 2, puis la retirer (`docs/infra-azure.md`). La descente a le
   même `lock_timeout` que la montée ; la relancer si elle échoue.
4. **Approuver aussitôt** le run de l'étape 2. La version fautive sert un schéma
   qu'elle ne connaît plus jusqu'à la mise en ligne, construction du front
   comprise. Le run pousse l'`APP_VERSION` précédente, que les batches liront, et
   publie backend puis front.

   **Si le déploiement Render échoue sur `Can't locate revision`**, la version
   fautive a redémarré et remonté le schéma : **Re-run failed jobs**, attendre la
   demande d'approbation, refaire la descente, approuver.
5. **Annuler le commit fautif sur `main`** avant le tag suivant et avant tout
   batch ou déploiement de preview, qui partent de `main`.

En preview : *Run workflow* sur la branche ou le tag voulu, sans approbation ;
descendre le schéma dès le lancement, et relancer de même sur
`Can't locate revision`.

Panne du front seul : [Instant Rollback](https://vercel.com/docs/instant-rollback)
dans Vercel (plan Hobby : la version immédiatement précédente). Il coupe
l'attribution automatique du domaine de production : après le correctif,
promouvoir le nouveau déploiement.

### Dernier recours : restaurer la base Azure

Quand la descente est impossible ou que des données sont détruites. La
[restauration à un instant donné](https://learn.microsoft.com/en-us/azure/postgresql/backup-restore/concepts-backup-restore)
(21 jours) crée un **nouveau serveur**, sans écraser l'ancien ; tout ce qui a été
écrit après l'instant choisi y manque, et il coûte tant que les deux existent. Il
faut ensuite :

- **avant tout changement de `DATABASE_URL`**, rejouer les effacements (ci-dessous) ;
- recopier les règles de pare-feu et les paramètres du serveur, qui ne suivent pas ;
- changer `DATABASE_URL` sur le service Render avec **Save only**
  ([« Save and deploy »](https://render.com/docs/configure-environment-variables)
  redémarrerait la version fautive sur la base restaurée), et dans
  l'environment GitHub `batch-production` ;
- pointer `AZURE_POSTGRES_SERVER` sur le nouveau serveur et lui redonner le rôle
  `PG Firewall Rule Writer`, scopé à l'ancien (`docs/infra-azure.md`) ;
- refaire l'alerte de stockage, puis redéployer (étapes 2 et 4, sans descente si
  l'instant restauré précède la migration).

#### Rejouer les effacements après une restauration

La base restaurée contient de nouveau ce qui a été effacé après l'instant choisi,
et son journal d'administration s'arrête à cet instant : la trace des effacements
n'existe plus que dans la **base remplacée**. Ne pas la supprimer avant la fin.
Les commandes se lancent depuis `backend/`, avec `DATABASE_URL` posé sur la base
indiquée, sur le code de la version **qui sera remise en ligne** : son schéma est
celui de la base restaurée, ce qui n'est pas le cas de la version fautive après
une migration. L'extrait ci-dessous ne tourne pas sur `v0.9.2` ou antérieure ;
les effacements se rejouent alors à la main après la mise en ligne.

1. **Figer la base remplacée** : suspendre le service (Actions → *render-sleep* →
   `suspend`, `production`) et désactiver *Batch* dans Actions, hors de la veille
   de 23 h 15 à 2 h 15 UTC (le réveil planifié relancerait le service).
2. **Relever sur la base remplacée** (`SELECT` seul, résultats gardés hors du
   dépôt), avec l'instant restauré en UTC :

   ```sql
   SELECT created_at, user_id, action, entity_id, payload FROM admin_action_log
   WHERE action IN ('youth_profile.log_entry_delete', 'youth_profile.delete',
                    'youth_profile.measurement_delete',
                    'account.delete', 'member_emails.remove', 'opposition.apply')
     AND created_at >= '<instant restauré, UTC>'
   ORDER BY created_at;
   ```

   La purge de rétention n'est pas au journal, ni les tests supprimés avant que
   leur suppression y entre. Lancer aussi ces requêtes sur **les deux bases** et comparer : un `id`
   présent sur la restaurée et absent de la remplacée a été effacé (sauf si
   l'incident lui-même l'a détruit : ne pas le rejouer).

   ```sql
   SELECT id, membership_ended_on FROM personal_profiles ORDER BY id;
   SELECT id, profile_id FROM profile_measurements ORDER BY id;
   SELECT id, season FROM member_emails ORDER BY id;
   ```

   Une `membership_ended_on` saisie ou changée après l'instant se reporte aussi.
   Les adresses d'adhérents absentes (un import en retire sans les nommer au
   journal) vont dans `MEMBER_EMAILS`.
3. **Relever les noms des personnes opposées**, avant de toucher aux comptes. Le
   journal n'en porte aucun : les prendre dans les demandes écrites reçues par le
   club. Un adhérent qui s'est opposé lui-même se retrouve sur la base restaurée,
   par le `user_id` de la ligne `opposition.apply` ; si son compte a été effacé
   ensuite, ce `user_id` est le compte système et il faut chercher parmi les
   `entity_id` des `account.delete` :

   ```sql
   SELECT u.id, a.id AS athlete_id, a.nom, a.prenom
   FROM users u JOIN athletes a ON a.id = u.athlete_id
   WHERE u.id IN (<user_id et entity_id relevés>);
   ```

   Cette requête rend aussi des personnes qui ne se sont pas opposées. Une fiche
   encore présente sur la base remplacée (`SELECT id FROM athletes WHERE id IN
   (...)`) n'est pas opposée : l'écarter. Une fiche absente peut aussi venir d'une
   fusion (`athlete.merge` au journal) : le vérifier, l'opposition est sans retour.

4. **Rejouer sur la base restaurée, avant qu'elle serve**, en remplissant les
   listes (un identifiant absent est ignoré) :

   ```bash
   DATABASE_URL='<url de la base restaurée>' uv run python - <<'EOF'
   from datetime import date

   from app.core.exceptions import NotFoundError
   from app.core.database import session_scope
   from app.repositories import profile_repository, user_repository
   from app.services import counter_scope, member_emails_service, opposition_service
   from app.services import profile_service, volunteer_access
   from app.services.auth import accounts

   LOG_ENTRIES = []  # (entity_id, log_entry_id du payload), ex. [(7, 31)]
   MEASUREMENTS = []  # youth_profile.measurement_delete et id absents de la base remplacée
   PROFILES = []  # youth_profile.delete et id absents de la base remplacée
   MEMBERSHIP_ENDS = {}  # ex. {7: "2025-06-30"}
   MEMBER_EMAILS = []  # entity_id des member_emails.remove
   ACCOUNTS = []  # entity_id des account.delete
   OPPOSITIONS = []  # (nom, prénom, requested_on), ex. [("NOM", "Prénom", "2027-01-05")]

   with session_scope() as db:
       counter_scope.load_from_db(db)
       actor = user_repository.get(db, volunteer_access.system_user_id(db))
       for profile_id, entry_id in LOG_ENTRIES:
           if profile_repository.get_log_entry(db, profile_id, entry_id):
               profile = profile_repository.get(db, profile_id)
               profile_service.delete_log_entry(db, actor, profile, entry_id, may_empty=True)
       for profile_id, measurement_id in MEASUREMENTS:
           if profile_repository.get_measurement(db, profile_id, measurement_id):
               profile = profile_repository.get(db, profile_id)
               profile_service.delete_measurement(db, actor, profile, measurement_id, may_empty=True)
       for profile_id in PROFILES:
           if profile := profile_repository.get(db, profile_id):
               profile_service.delete_profile(db, actor, profile)
       for profile_id, ended in MEMBERSHIP_ENDS.items():
           if profile := profile_repository.get(db, profile_id):
               profile_service.update_profile(
                   db, actor, profile, membership_ended_on=date.fromisoformat(ended)
               )
       for entry_id in MEMBER_EMAILS:
           try:
               member_emails_service.remove(db, entry_id=entry_id, user_id=actor.id)
           except NotFoundError:
               pass
       db.commit()
       for nom, prenom, requested_on in OPPOSITIONS:
           opposition_service.apply(
               db, actor, nom=nom, prenom=prenom, requested_on=date.fromisoformat(requested_on)
           )
       for user_id in ACCOUNTS:
           if user := user_repository.get(db, user_id):
               accounts.force_delete_account(db, user, dry_run=False)
       db.commit()
   EOF
   ```

   Puis `uv run python -m app.cli purge-retention` (purge les fins d'adhésion et
   les durées échues) et, s'il a tourné depuis l'instant,
   `uv run python -m app.cli anonymize-youth`, en simulation puis avec `--yes`
   (`docs/cli/reprises.md`).
5. **Sur la base remplacée**, `uv run python -m app.cli entra-deletions --since
   <date du dernier nettoyage de l'annuaire>` et traiter la liste : un compte créé
   puis supprimé après l'instant n'apparaît que là.
6. Basculer, redéployer, réactiver *Batch*, puis supprimer l'ancien serveur.

**Si la base remplacée est perdue ou illisible**, la trace des effacements
postérieurs à l'instant restauré est perdue avec elle. Restent la purge de
rétention et les demandes écrites reçues hors du site (courriel, courrier), à
réappliquer à la main. Ne sont plus récupérables : les effacements faits sans
demande écrite, les signalements de retrait envoyés depuis le site après
l'instant, les fins d'adhésion saisies après lui et les identifiants Entra des
comptes créés puis supprimés depuis.

La preview (Supabase) se répare par la descente, ou en repartant d'une base vide.

## Vérification

1. Ouvrir une PR → `changes`, puis les jobs de l'application touchée
   (`backend` ou `frontend`, les deux si `.github/**` change) passent, les
   autres sont `skipped`, puis `ci-ok`.
2. Lancer un `workflow_dispatch` de *Deploy* sur `main` → `deploy.yml` enchaîne
   `ci` puis `deploy-preview` : hook Render preview, attente de `live` et de la
   version (#921), puis déploiement sur l'URL fixe de `data-triathlon-preview`.
   Relancer une fois : **la même URL**.
3. Sur cette preview, vérifier qu'on interroge bien le backend Render *preview*
   (footer de version + une lecture API).
4. `git tag v0.1.0 && git push --tags` → `ci` puis `deploy-production`
   (hook Render prod + déploiement sur `data-triathlon`, inchangé).
5. **Fermer la boucle de version** (#162), la seule vérification qui éprouve les
   deux moitiés du correctif : `curl -s <URL prod>/api/v1/version` doit rendre le
   tag — et non « dev », ni le tag précédent —, et le déploiement affiché dans le
   dashboard Render doit porter le **commit taggé**, pas le HEAD de `main`. Le
   premier valide l'écriture d'`APP_VERSION`, le second le `&ref=` du hook. Un
   déploiement relancé à la main depuis le dashboard, lui, réutilise
   l'`APP_VERSION` en place : il annoncerait le tag précédent sur du code plus
   récent. Après une telle relance, retaguer ou corriger la variable à la main.
6. Sur une CI volontairement cassée (erreur ruff/test), confirmer que le job de
   déploiement **n'est pas exécuté**.

# Analytics produit — PostHog

Deux sources écrivent dans le même projet PostHog, cloud **EU** (`eu.posthog.com`,
choix RGPD : les données restent en zone UE) : le **frontend** (#339) et le
**backend** (`backend/app/core/analytics.py`). Un même geste n'est émis que par
l'une des deux : le serveur quand l'événement mesure une opération persistée,
qu'il compte une seule fois et hors de portée des bloqueurs (#1033).

## Câblage frontend

- **Init** — `frontend/lib/posthog.ts`, déclenché par
  `frontend/instrumentation-client.ts` (hook Next.js dédié, tourne avant tout
  rendu client) au repos du navigateur. **`posthog-js` n'est jamais importé
  statiquement** (#1394) : ~100 Ko gzip partaient dans le JS initial de chaque
  page, preview comprise. `withPostHog` le charge par `import()` et l'initialise
  une fois ; un appel antérieur attend l'init, dans l'ordre d'émission, puis
  tout appel devient synchrone. `lib/posthog.test.ts` échoue sur tout import
  de valeur depuis `posthog-js` (`import type` reste permis). Le cookie
  d'accord (`syncConsentCookie`), lui, se pose toujours au chargement, sans
  attendre la bibliothèque. Prix accepté de l'init différée (3 s au plus) :
  une exception levée avant elle, hydratation comprise, échappe à Error
  Tracking, et une visite partie avant elle ne compte pas de page vue. Les web
  vitals, lus en `buffered`, ne perdent rien. Un accord donné avant l'init
  ouvre l'autocapture tout de suite. `/login` charge la bibliothèque dès son
  affichage : chargée au clic, `login_initiated` partirait après la navigation.
  Sans `NEXT_PUBLIC_POSTHOG_PROJECT_TOKEN` /
  `NEXT_PUBLIC_POSTHOG_HOST`, `posthog-js` n'est pas téléchargé : l'app tourne
  normalement, juste sans analytics — et **sans rien logguer**, l'absence de
  variable étant un réglage attendu, pas une erreur (#426). Variables et valeurs :
  `docs/ci-cd.md`.
- **Seule la production est instrumentée.** Le local (variables vides par défaut
  dans `.env.local.example`) et la **preview** (variables non saisies sur le
  projet Vercel `data-triathlon-preview`) n'envoient aucun événement : il
  n'existe qu'un projet PostHog, et y mélanger le trafic de test fausserait les
  statistiques du club. C'est ce qu'a tranché #426, contre son propre titre — le
  constat de départ prenait l'absence de variable en preview pour un oubli de
  configuration.
- **Proxy** — `frontend/next.config.ts` route `/ingest/*` vers PostHog EU au
  lieu d'appeler `eu.i.posthog.com` en direct depuis le navigateur : les
  bloqueurs de pub ciblent le domaine PostHog, pas le domaine du site.
- **Consentement** (#1159) : sans accord, PostHog mesure **sans cookie**
  (`cookieless_mode: "on_reject"`, `opt_out_capturing_by_default`), sans
  autocapture ni `identify()` : la mesure exemptée de consentement par la CNIL.
  `AnalyticsConsentBanner` (layout racine) propose la mesure détaillée ; le
  choix vit dans `localStorage` (`tcn-analytics-consent`, six mois,
  `lib/analytics-consent.ts`) et se change depuis `/confidentialite`. Un accord
  donné en cours de visite ouvre les cookies tout de suite, l'autocapture au
  chargement suivant. **Prérequis** : le mode sans cookie doit être activé dans
  les réglages du projet PostHog, sinon les événements sans cookie sont
  ignorés.
- **Web vitals** (#1318) : LCP, INP, CLS et FCP, attribution comprise pour CLS,
  INP et LCP (#1874) : l'élément en cause arrive sous forme de sélecteur CSS
  (`attribution.largestShiftTarget` pour le CLS), sans texte.
- **Écrans réservés** (#1904) : sous `/admin`, `/benevoles` et `/encadrement`,
  le `before_send` de `lib/posthog.ts` jette tout événement dont les propriétés
  portent un élément (`$elements`, `$elements_chain` ou `$el_text` : clics,
  clics morts, glissés morts, et ceux qu'une version future de posthog-js
  ajoutera ; et les clés `$product_tour_step_element_*` d'une visite guidée),
  parce que l'élément emporte son texte et ses `aria-label`, qui
  citent des noms et des adresses, ainsi que `$copy_autocapture` (texte copié).
  Le tri suit la forme de l'événement, pas une liste de noms. Un clic mort part
  jusqu'à 3 s après le geste : son horodatage est comparé à la sortie de l'écran
  réservé, sans quoi il échapperait au tri après un changement de page. Pages vues,
  événements métier, erreurs et cartes de chaleur (des coordonnées, sans texte)
  restent mesurés. Sous `/encadrement/jeunes` (#1307), `$exception` est jeté
  aussi : un message d'erreur peut citer un nom de mineur.
- **URL sans query string ni fragment** (#1530) : le même `before_send` coupe
  `?…` et `#…` de toute propriété dont la clé finit par `url` ou `referrer`, à
  toute profondeur : `$current_url`, `$referrer`, leurs copies `$initial_*`
  (`$set_once`) et `$session_entry_*`, `$external_click_url`, et dans les web
  vitals `$current_url`, `navigationURL` et `attribution.url`. Il en va de
  même des clés finissant par `href` (`attr__href` d'un lien cliqué, relatif
  compris), `filename` et `abs_path` (trace d'exception), des `href="…"` de
  `$elements_chain`, et des clés de `$heatmap_data` (une URL par page), dont
  les points sont fusionnés. Raison : `ResultsFilters` met `name=<athlète>` dans l'URL de
  `/resultats`, `RaceFinishers` la recherche `q=`. **Aucun paramètre n'est
  gardé**, même non identifiant (`seasons`, `scope`, `rank`) : une liste
  blanche se tient à la main et un paramètre ajouté plus tard fuirait par
  défaut ; le choix de saisons a déjà son événement (`season_changed`).
  `$pathname` reste entier : ses identifiants (`/athletes/123`,
  `/encadrement/jeunes/7`) sont des clés numériques opaques, sans nom, que seul un
  accès à l'application relie à une personne, et l'analyse par écran en a
  besoin. Les paramètres de campagne (`utm_*`, `gclid`…) que posthog-js lit
  dans l'URL restent : le club n'en émet pas. Le replay est coupé
  (`disable_session_recording`), rien à y filtrer.
- **Identité de session** : `frontend/app/providers.tsx` (`PostHogSessionSync`).
  Un seul effet observe `useSession()` : `posthog.identify()` dès qu'une
  session existe **et que la mesure détaillée est acceptée**, `posthog.reset()` dès qu'elle vaut `null` et que PostHog
  tient encore le navigateur pour identifié (`$user_state`, persisté), quelle
  qu'en soit la cause (déconnexion, 401, expiration, révocation, compte supprimé).
  Un autre appareil oublie donc un compte supprimé à sa visite suivante (#2027) ;
  une panne de `/auth/me` ne remet rien à zéro, et un visiteur anonyme non plus.
  Centraliser ici plutôt que dans le bouton « Se déconnecter » est ce qui couvre
  les sorties de session qui ne passent pas par ce bouton. `reset()` efface aussi
  l'accord ou le refus côté PostHog : le choix du site est reposé aussitôt.
  Propriétés de personne posées par cet `identify` : `email`, `name`, `roles`,
  et depuis #1374 deux booléens, `is_member` (statut adhérent dérivé, #1322) et
  `has_claimed_athlete` (fiche rattachée, #1325). Rejouées à chaque changement
  de session, elles suivent un rattachement ou un détachement. Aucune ne nomme
  la fiche. **Cohortes et rétention** se construisent dans l'interface PostHog :
  *People → Cohorts → New cohort*, « Person property `is_member` = true »
  (ou `has_claimed_athlete`), puis *Product analytics → Retention* filtré sur
  cette cohorte. Seules les personnes qui ont accepté la mesure détaillée y
  figurent.
- **Capture** — `frontend/lib/posthog.ts` (`captureEvent`) passe
  `posthog.capture()` par `withPostHog`, donc par la garde sur le token, pour ne pas dupliquer ce `if`
  à chaque site d'appel ni laisser `posthog-js` logguer un `console.error` par
  clic quand les variables d'env manquent.

## Câblage backend

- **Init** : `init_posthog`, appelé dans le lifespan de `backend/app/main.py` à
  partir de `POSTHOG_PROJECT_TOKEN`. Vide, aucune capture ne part, sans erreur.
  **Production seule**, comme côté Vercel : la variable reste vide sur le service
  Render de preview (`docs/ci-cd.md`).
- **Capture** : `capture_event(event, distinct_id=…, properties=…)`. Le
  `distinct_id` est `str(user.id)`, le même identifiant que le
  `posthog.identify()` du front, ou `ANONYMOUS_DISTINCT_ID` (`"anonymous"`) sans
  session.
- **Consentement côté serveur** (#1359) : le backend ne lit pas `localStorage`.
  Le front recopie l'accord dans le cookie technique `tcn_analytics_consent`
  (`granted`, expire avec l'accord, `syncConsentCookie` de `lib/analytics-consent.ts`,
  appelé à chaque choix et au chargement), qui accompagne toute requête
  `/api/*` puisque le rewrite Next la sert sur la même origine, retour de
  connexion compris. `AnalyticsConsentMiddleware` le lit une fois par requête ;
  sans la valeur `granted`, `capture_event` remplace tout `distinct_id` par
  `ANONYMOUS_DISTINCT_ID` et `set_person_properties` n'envoie rien. La garde
  vit dans ces deux fonctions, pas aux sites d'appel : une route ajoutée plus
  tard en hérite. Hors requête (tâche de fond, CLI), aucun accord n'est connu,
  donc tout part anonyme. Un appel direct au backend Render, sans le cookie,
  reste anonyme lui aussi.
  Tout événement émis sous `ANONYMOUS_DISTINCT_ID` porte
  `$process_person_profile: false` (#1865) : compté, mais sans profil de
  personne, pour ne pas cumuler tous les anonymes en un seul visiteur.
- **Erreurs non gérées** (« Error Tracking »), vers le cloud EU. Deux chemins :
  - **Requête HTTP** (#1932) : Starlette intercepte l'exception d'une route, que
    l'autocapture du SDK ne voit donc pas. `ErrorTrackingMiddleware` l'envoie
    puis la relance (réponse 500 inchangée). Seuls le **type** et la **pile**
    partent, sans message, sans cause chaînée, sans variable locale ni corps de
    requête : le détail se lit dans les journaux Render. Sous
    `ANONYMOUS_DISTINCT_ID`, sans profil de personne.
  - **Hors requête** (`sys.excepthook`, `threading.excepthook`) :
    `enable_exception_autocapture=True`, avec la trace et le message. Le risque
    résiduel est documenté dans `backend/app/core/analytics.py`.

  Les `DomainError`, gérées, n'y arrivent jamais.

## Événements suivis

Premier jet d'instrumentation — la liste des événements métier à suivre reste
à affiner avec le club (hors périmètre de #339).

### Frontend (`frontend/`)

| Événement | Où | Props |
|---|---|---|
| `login_initiated` | `app/login/page.tsx` | `provider` |
| `results_import_started` | `ImportStreamProvider.tsx` (formulaire et relance depuis le toast) | `provider` |
| `results_import_failed` | idem, et `ImportStreamProvider.tsx` écran démonté | `reason` |
| `results_import_deferred` | idem `results_import_failed` : épreuve partie sur le batch (#2001), pas un échec | aucune |
| `results_import_completed` | `ImportStreamProvider.tsx` | `imported_count`, `skipped_count`, `course_count`, `cached` |
| `manual_result_submitted` | `components/scrape/ManualResultForm.tsx` | `event_type` |
| `season_changed` | `components/dashboard/SeasonSelector.tsx` | `season_count`, `seasons` |
| `results_filter_applied` | `components/results/ResultsFilters.tsx` | `filter_count`, `has_*_filter` |
| `error_screen_shown` | `components/tcn/ErrorScreen.tsx` | `digest`, `during_nightly_sleep` (vrai pendant la veille nocturne du backend, panne attendue) |
| `site_access_gate_shown` | `components/site-access/SiteAccessGate.tsx` | `mode` : `sur_place` (rendu par le layout à la place de la page demandée) ou `page` (`/acces`) |
| `site_access_granted` | idem | aucune |
| `site_access_failed` | idem | `reason` : `invalid_code` (401), `rate_limited` (429), `other` ; jamais le code saisi |

### Backend (`backend/app/api/v1/`)

| Événement | Où | Props |
|---|---|---|
| `login_started` | `auth.py` | `provider` |
| `user_logged_in` | `auth.py` | `provider` |
| `user_login_failed` | `auth.py` | `provider`, `reason` |
| `user_logged_out` | `auth.py` | — |
| `feedback_submitted` | `feedback.py` | `feedback_type`, `has_page_url`, `is_authenticated` |
| `event_scraped` | `scrape.py` | `provider`, `imported`, `updated`, `skipped`, `cached` |
| `event_scrape_failed` | `scrape.py` | `provider`, `error_kind` |
| `event_scrape_deferred` | `scrape.py` : épreuve partie sur le batch (#2001) | `provider` |
| `participation_created` | `participations.py` | `event_type`, `is_relay` |
| `participation_deleted` | `participations.py` | `participation_id` |
| `participation_reassigned` | `admin_data.py` | `participation_id` |
| `participation_teammates_set` | `admin_data.py` | `participation_id`, `teammates` |
| `course_deleted` | `admin_data.py` | `course_id` |
| `athlete_updated` | `admin_data.py` | `fields_changed` |
| `course_source_deleted` | `admin_course_sources.py` | `course_id`, `source_id` |
| `batch_launched` | `admin_batches.py` | `mode`, `dry_run`, `has_limit` |
| `batch_launched_from_file` | `admin_batches.py` | `url_count`, `dry_run` |

**Issue d'un import** (#1367, #1867) : `event_scraped` et `event_scrape_failed`
partent des deux routes d'import, la bloquante et le flux SSE (celle de
l'interface), une fois par import, d'où un taux d'échec par chronométreur.
`provider` est le slug du registre (vide si aucun ne reconnaît l'URL), jamais
l'URL. `error_kind` ne porte jamais le message, qui peut citer une URL ou un
nom. Ses valeurs (#1869) :
`invalid_url` (adresse mal formée), `unsupported_provider` (aucun fournisseur ne
la reconnaît), `unsupported_url` (fournisseur reconnu, forme d'URL non gérée),
`results_unavailable` (résultats introuvables, pas encore publiés ou illisibles
chez le fournisseur), `scraper` (autre échec de lecture : réseau, format de page
inattendu, bug du scraper),
`persistence` (enregistrement), `already_running` (épreuve déjà en cours
d'import dans le process, rien n'est relancé) et `unexpected`. `cached` signale un court-circuit du cache TTL, qui n'a rien scrapé et
ne compte donc pas dans un taux de succès. Les deux routes émettent sous
l'utilisateur quand l'accord est donné, sous `ANONYMOUS_DISTINCT_ID` sinon. Le
flux SSE lit l'accord dans la requête et le transmet à son thread. Un refus du
plafond de débit (429) n'émet rien. Côté front,
`results_import_failed` part une seule fois par import, écran monté ou non
(`ImportStreamProvider.test.tsx`).
`results_import_completed` part de même une seule fois pour tout import abouti,
doublon ou ignoré compris (#1868) : `cached` y signale le doublon tel que l'écran
le dit (`estDoublon`, cache du serveur ou participants tous déjà en base), alors
que celui d'`event_scraped` ne signale que le cache.

**Entonnoir de connexion** (#1866) : `login_started` part de `GET /auth/{provider}/authorize`
quand le départ vers le fournisseur aboutit, puis le retour émet `user_logged_in` ou
`user_login_failed`. `reason` est une valeur fermée d'`ERROR_CODES`
(`services/auth/errors.py`), `provider_error` pour une exception inattendue ; un retour
refusé par le plafond de débit n'émet rien. Le départ et l'échec n'ont pas de compte :
ils partent sous `ANONYMOUS_DISTINCT_ID`, donc l'entonnoir se lit en nombres
d'événements par fournisseur, pas personne par personne.

`feedback_submitted` et `user_logged_out` partaient aussi du front : chaque
envoi et chaque déconnexion comptaient double. Seul l'émetteur serveur reste
(#1033).

**Ni URL brute ni message libre dans une propriété** (#1528) : l'URL peut
porter une query string, le message d'erreur citer une URL ou un nom.
`results_import_started` porte le slug du fournisseur détecté par
`/scrape/detect` (`null` si la détection n'a pas encore répondu ou ne reconnaît
rien), `results_import_failed` une cause fermée, `reason`, qui vaut `lecture`,
`plafond`, `service`, `coupure` (flux ouvert puis arrêté sans phase finale), `en_cours` ou `trop_grande` (`motifEchec` de `lib/import-outcome.ts`, la cause qui
choisit déjà le toast). Le détail par type d'erreur serveur vit dans
`event_scrape_failed.error_kind`. Aucune PII athlète dans ces événements : le scraping
mono-athlète a été retiré, seul l'import d'épreuve complète existe, et
`athlete_updated` ne porte que les **noms** des champs modifiés.

`login_initiated` seul a besoin d'un transport spécial
(`{ transport: "sendBeacon", send_instantly: true }`) : le clic déclenche une
navigation `<a href>` immédiate vers le backend, qui court-circuiterait la
file batchée par défaut de `posthog-js`.

## Self-driving (hors scope #339)

PostHog propose une couche d'ops automatisée (scouts, Replay Vision, inbox de
signaux) au-delà du simple SDK. Sa configuration a été posée via l'assistant
PostHog et documentée dans `docs/local/posthog-self-driving-report.md`
(gitignoré — état d'un dashboard externe, pas une contractuelle du dépôt ;
régénérable en relançant l'assistant PostHog si besoin).

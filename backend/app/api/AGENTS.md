# API de lecture : portée club, disciplines, pagination

## Où lire quoi

Ce fichier se charge dès qu'un fichier de `backend/app/api/` est lu : il ne porte que les
invariants, pièges et interdits. Le détail vit ailleurs, lu sur renvoi. Lire la
page de la ligne concernée **avant** de toucher à ce qu'elle nomme.

| Avant de toucher à | Lire |
| --- | --- |
| `validated_clause`, un compte ou un agrégat de participations, les résultats en attente | `docs/api/resultats-en-attente.md` |
| Classement d'épreuve, `/summary`, filtres (`category`, `club`, `gender`), recherche par nom, `split_gap` | `docs/api/classement-epreuve.md` |
| `/admin/courses/{id}/…` (sources, bascule, re-scrape, fusion) | `docs/api/courses-sources-fusion.md` |
| Une route plafonnée, `api/deps.*_rate_limit`, `POST /csp-reports` | `docs/api/plafonds-de-debit.md` |
| Le schéma d'entrée de `POST /participations`, un identifiant (`DbId`) | `docs/api/saisies-et-identifiants.md` |
| `/auth/me*`, `can_administer`/`can_supervise`, `/admin/groups` | `docs/api/compte-connecte.md` |
| `volunteers.py`, `site_access.py`, leurs mots de passe | `docs/api/benevoles-et-acces-site.md` |
| `public_page` de `GET /athletes/{id}`, `GET /club/upcoming-races` | `docs/api/fiche-publique.md` |
| Révocation, `admin_data.py`, doublons, journal, qualité | `docs/api/admin-donnees.md` |
| Retours utilisateurs, statistiques d'une participation | `docs/api/feedback-stats.md` |

## Contrat publié

Une route, un paramètre ou un schéma modifié se régénère dans
`backend/openapi.json` : `uv run python scripts/export_openapi.py`.
`tests/test_openapi_contract.py` échoue sinon, et
`frontend/lib/api/contract.test.ts` vérifie que chaque appel des clients d'API du
front existe dans ce fichier (#1948).

## Portée club et disciplines

Deux paramètres traversent l'API de lecture, sur le même patron que `seasons` :

- `scope=club` — restreint aux membres du TCN. Remplace l'ancien `club`, un
  texte libre cherché en sous-chaîne : c'est lui qui laissait la définition du
  club chez l'appelant, et un `%nantais%` comptait les clubs d'athlétisme
  nantais (#76). Sur les listes d'athlètes (`GET /athletes`, `/athletes/search`,
  `/athletes/season-activity`), une fiche est du club par son club de fiche
  ou par une licence rattachée (`club_members`), pour l'une des saisons
  demandées s'il y en a (`athlete_repository._club_record`, #1231).
- `GET /athletes/search` ne propose pas les fiches qui ne désignent personne
  (« Anonyme <épreuve>-<dossard> » sans prénom ; « ?DOSSARD » en tête du nom
  ou du prénom, quelle que soit la casse, #2092) ;
  `GET /athletes` et la recherche du back-office les trouvent. Le choix d'athlète
  du formulaire de bénévolat passe donc par `/athletes/search` (#2096), et
  `POST /volunteer-actions` répond `404` sur une telle fiche (#2114). Une
  fiche sans nom (aucune lettre ni chiffre) en fait partie. Demander ou valider
  son rattachement, et accepter une déclaration en file, répondent `409`.
- `federal_only=true` — retire les disciplines hors fédération triathlon
  (`trail`, `course-a-pied*`, `cyclisme*`). **Défaut à `false` : l'API reste
  neutre.** Ce sont le dashboard et la page club qui l'activent, via le toggle
  « Inclure les autres disciplines » — et, depuis #502, `GET /athletes/{id}`,
  qui reçoit `seasons`/`federal_only` de Mon espace. Un défaut à `true` amputerait silencieusement tout futur appelant.

## Résultats en attente de validation : exclus par construction (#270)

Un résultat créé par `POST /participations` porte `is_pending_validation=True`
(forcé par la route, jamais par le client) et reste invisible de tout agrégat
public jusqu'à ce qu'un bénévole le valide. Il s'affiche sur
la fiche de son athlète (FR-019) et, depuis #1273, sur son épreuve (voir plus
bas), **à un bénévole seul depuis #1519** (voir « Une saisie en attente n'est
lisible que des bénévoles »). **Aucun paramètre pour lever l'exclusion** :
contrairement à `scope`/`federal_only`, ce n'est pas une préférence
d'affichage mais un invariant d'intégrité, et le Principe V est en violation
assumée sur ce point (justifiée dans `plan.md` §Complexity Tracking de la
feature).

`app/core/validation.py` (`validated_clause`) est le point
**unique** de la règle, sur le patron de `core/club.tcn_clause` et
`core/discipline.federal_clause`. Appliqué à trente-six fonctions (dont `list_for_athlete`, décrite plus bas), réparties sur
cinq repositories (le tableau ne liste que les principales) :

Tableau des fonctions et exceptions : `docs/api/resultats-en-attente.md`.

## Une saisie en attente n'est lisible que des bénévoles (#1519)

**Changement de contrat assumé (Principe IV).** Publique depuis FR-019 et
#1273, une saisie en attente laissait un visiteur constater par une seconde
requête qu'une saisie nommant une personne opposée n'avait rien gardé (#1514).
Un **bénévole** est l'appelant qu'admet `require_volunteer_access` : cookie
bénévoles valide ou pouvoir `benevole_access:manage`, lu sans lever par
`api/deps.is_volunteer`. Pour tout autre appelant :

| Surface | Public | Bénévole |
| --- | --- | --- |
| `GET /participations/{id}` d'une ligne en attente ou refusée | `404` « Résultat introuvable. », celui d'un identifiant absent | `200` |
| `pending_participations` de `GET /courses/{id}` | `[]` | les lignes |
| `GET /courses/events` | épreuve à résultats en attente seuls absente, `pending_count` à `0` | inchangé (#1273) |
| `GET /athletes/{id}` et son CSV | lignes validées seules | en attente et refusées comprises |

Aucune forme de réponse ne change, seul le contenu rendu au public. Le front
relaie le cookie bénévoles depuis son rendu serveur (`serverFetch`) ; une
session SSO seule n'y suffit pas, elle n'est pas relayée (#586).

**`POST /participations` ne rend aucun identifiant (#1724).** Ses `id`,
`athlete.id` et `course.id`, réutilisés pour une personne non opposée et neufs
sinon, trahissaient l'annulation. La réponse (`ParticipationSubmitted`) est la
saisie reçue plus `is_pending_validation: true`, bâtie sur la seule requête :
la même qu'une personne soit opposée ou non. Changement de contrat assumé au
titre du Principe IV, noté dans les notes de version de v0.9.0 (#1613).

## Classement d'une épreuve : paginé, et l'ordre est en base (#163)

`GET /courses/{id}` rendait **tout** le classement — 1811 participations, 1,15 Mo
sur l'épreuve du ticket. Il est désormais **paginé par défaut** (20), avec
`page`, `q` (nom ou prénom) et `scope`. Mesuré : 1178 Ko → 14,6 Ko, soit 81×.

Trois choses à ne pas défaire :

- **`page_size=all` est l'échappatoire, et elle est contractuelle.** C'est elle
  qui rend le changement de défaut acceptable au regard du Principe IV : rien de
  ce que la route rendait ne devient inatteignable. La retirer ferait de ce
  changement la « modification silencieuse de v1 » que la constitution proscrit.
  Toute autre valeur hors de 1–200 est une erreur d'usage (422), jamais une
  interprétation silencieuse. La clé de réponse reste `participations`, pas
  `items`.
- **L'ordre d'affichage est une propriété de la requête**, plus du navigateur.
  Il vivait dans `raceOrder.orderParticipations` pendant que le SQL triait sur
  `rank_overall` seul : invisible tant que tout arrivait d'un coup, faux dès
  qu'on découpe. `participation_repository._display_order` en est la **seule**
  définition — finishers par rang (non classés en fin), puis DNF, DSQ, DNS par
  temps (temps absents en fin), départage par nom. `orderParticipations` et
  `countOutcomes` ont été **supprimées**, pas seulement débranchées : appelées
  sur une tranche de vingt lignes, elles trieraient dans le vide et annonceraient
  « 20 partants », sans erreur. Les clés « valeur absente » de l'`ORDER BY` sont
  des booléens `0/1` et non un `NULLS LAST` — SQLite place les `NULL` en tête,
  PostgreSQL en queue. `list_for_course` n'est **pas** touchée : elle sert le
  chemin d'import (`import_service`, `quality.analyze`), pas l'affichage.
- **`GET /courses/{id}/summary` n'accepte aucun paramètre.** La synthèse porte
  sur l'épreuve entière — décomptes ventilés, genre, catégories (8), clubs (9),
  histogramme, `split_keys` — et c'est ce qui garantit que chercher un nom ne
  fait pas tomber l'histogramme à une barre. Elle fixe aussi les colonnes de
  splits du tableau : les déduire des vingt lignes affichées les ferait changer
  d'une page à l'autre. Deux requêtes bornées : les participations (six
  colonnes, aucun objet ORM hydraté), puis la carte des alias de club (#635) ;
  l'agrégation est en Python parce que l'histogramme n'a pas
  d'expression SQL portable (les temps sont des chaînes `HH:MM:SS`) et que
  `is_tcn` est une liste blanche Python. Les ex æquo de catégories et de clubs
  sont départagés par libellé : `Counter.most_common` les ordonnait par ordre de
  lecture en base, donc par ordre d'import.

- **`is_reliable` et `quality_issues` sur `EventOut`** — miroir de `CourseBrief`, pour
  que `/resultats` marque ce qu'elle liste sans un second appel. `quality_issues` est
  une colonne **JSON** : elle est sélectionnée mais **jamais** ajoutée au `GROUP BY`,
  PostgreSQL n'ayant pas d'opérateur d'égalité sur ce type — la requête passerait en
  SQLite et échouerait en production. Le `GROUP BY Course.id` suffit par dépendance
  fonctionnelle. Ce chemin n'est **pas** couvert par les tests, qui tournent sur
  SQLite : à vérifier au premier déploiement.

## Sources multiples d'une épreuve : sources, bascule, re-scrape, fusion (epic #275)

Quatre ressources sous `/admin/courses/{id}/...` (sources #284, bascule #285,
re-scrape à la demande #118, aperçu de fusion #286, fusion #287) : détail,
pièges mesurés et invariants dans
`docs/api/courses-sources-fusion.md`.

## Plafonds de débit par IP (#395, #398)

Quatre choses à ne pas défaire :

- **Un seul seau par geste, pas par route.** Les deux routes de scraping
  déclenchent le même travail (jusqu'à ~26 requêtes sortantes, puis des
  centaines de lignes écrites) ; les deux écritures publiques se suivent dans
  la même séquence (import échoué → signalement du fournisseur → saisie
  manuelle). Dans les deux cas, des compteurs distincts ne feraient qu'offrir
  un plafond à contourner par alternance. **Le corollaire est la réciproque, et
  il a coûté un seau** : `POST /site-access/session` a partagé `public_write`
  jusqu'à la revue de #513, alors qu'elle n'est dans le geste d'aucune des deux
  écritures — un membre qui saisissait sa saison ne pouvait plus ouvrir de
  session, et un club derrière une seule IP NAT épuisait les 30 tentatives
  collectivement. Elle a son seau `site_access`, plus large (60/h) pour la
  raison inverse de tous les autres : c'est le **premier** geste de chaque
  visiteur, partagé entre adhérents, et une saisie au clavier se trompe. Ce
  qu'il ferme reste le déni de service par `hashlib.scrypt` (~16 Mo, 50-100 ms
  de CPU par tentative, bonne ou mauvaise), pas la force brute. Celle-ci est
  hors sujet sur un secret généré (144 bits) ; sur un secret saisi, c'est la
  longueur minimale de 12 caractères qui la borne (#1020).
- **Le compteur est en mémoire du process**, contrairement à celui de
  `POST /feedback` qui compte des lignes en base : il n'y a ici aucune table où
  compter, et en créer une ferait écrire la requête que le plafond empêche.
  Exact tant que l'API tourne en un seul process — le cas sur Render.
- **La clé est `request.client.host`**, posée par `core/client_address.py`
  (#1533) : la Nième entrée de `X-Forwarded-For` en partant de la droite
  (`TRUSTED_PROXY_COUNT`), ou `X-Vercel-Forwarded-For` quand le front prouve
  son passage par `FRONTEND_PROXY_SECRET`. Jamais la première entrée, que
  l'appelant écrit depuis que Cloudflare précède Render. Détail :
  `backend/AGENTS.md`. Les compteurs ne la lisent qu'à travers
  `client_address.rate_limit_key` (#1552) : une IPv6 compte pour son /64, qu'un
  hébergement fait tourner à chaque requête ; une IPv4, mappée ou non, pour
  elle-même. `POST /feedback` stocke cette clé, pas l'adresse exacte.
- **Le compteur survit d'un test à l'autre** : la fixture autouse
  `_compteurs_de_debit_vierges` de `tests/conftest.py` le remet à zéro, sinon
  l'ordre d'exécution déciderait quel test prend un 429.

## Import trop grand pour le process web (#2001)

Au-delà de 1000 participants Klikego, `POST /scrape/event` répond **409** (confiée au
batch, disponible plus tard) ou **503** (le batch n'est pas parti : non configuré,
occupé, plafond atteint) avec `detail` ; le flux SSE émet `phase: error` avec
`error_kind` `deferred`, `updating` ou `deferral_failed`. Sur ce chemin, l'adresse Klikego est
reconstruite (`large_import.web_target`) : rien de la query saisie n'est stocké ni transmis,
et sans heat dans l'adresse c'est l'événement qui est importé. Une épreuve déjà en base
(sources passives comprises) répond `updating` au lancement, puis est rendue en `done`
pendant une heure.

## Saisie publique : `POST /participations`

**`POST /participations` ignore `source_url` et force `provider="manuel"`,
côté serveur (#565).** Avant ce correctif, un appelant sans session choisissait
l'URL et le fournisseur de la **source active** posée sur l'épreuve qu'il
crée (`course_repository.get_or_create`, D3 de #278 — « la première source
d'une épreuve neuve prend la main sans arbitrage »), avec deux effets :
l'épreuve fabriquée entrait dans la file de re-scrape (`rescrape-db
--provider klikego`) et changeait la clé de cache d'un import ultérieur de
la même URL ; et — mesuré, pas seulement théorique — un `provider` ∈
`{klikego, breizhchrono}` et une `source_url` partageant `platform_event_id`
+ `heat_slug` avec une épreuve déjà en base **détournait cette épreuve
existante** via la règle R de `services/course_reconciliation`, qui
s'applique **avant** l'identité stricte (nom/date/type) et ne les compare
jamais. `ParticipationCreate.source_url` fait partie du contrat `/api/v1`
publié : le Principe IV interdit de le modifier silencieusement, donc le
champ reste **accepté** en entrée pour ne pas casser un appelant existant,
mais `api/v1/participations._to_scraped` le remplace toujours par `""` et
force `provider="manuel"` — sur le même patron que `is_pending_validation`
juste en dessous. `provider`, lui, a été **retiré** du schéma d'entrée : le
seul appelant (`ManualResultForm.tsx`) l'envoyait déjà en dur à `"manuel"`,
sans autre usage légitime côté client. Forcer `provider="manuel"` ferme
aussi le détournement d'épreuve existante en même temps que l'injection de
source : `find_reconcilable_course` n'agit que pour `provider` ∈
`{klikego, breizhchrono}`, jamais `"manuel"`. `evidence_url` reste le champ
prévu pour le lien de vérification d'une saisie manuelle — il n'a jamais
créé de `CourseSource` (#279, testé par
`test_evidence_url_ne_cree_aucune_source_de_scraping`).

**`POST /participations` ne dit jamais qu'une personne s'est opposée (#1514).**
Une saisie qui nomme une identité opposée (nom, nom d'équipe, équipier d'un
relais) suit les mêmes contrôles, reçoit le même `201` et le même corps qu'une
saisie mise en quarantaine, puis la transaction est annulée
(`scrape_service.save_public_entry`) : un refus distinct servait d'oracle.
Une seconde requête ne le constate plus non plus (#1519, section suivante).
Les gestes des bénévoles gardent le
refus explicite (`ensure_not_opposed`).

## Valeurs inécrivables : `text_guard.py`

NUL, surrogate isolé et, dans un corps JSON, `NaN` ou l'infini (`1e400` compris)
sont refusés en 422 par `reject_invalid_text`, montée sur
toute l'API dans `main.py` : **pas de validateur par schéma**. Elle relit les
caches de Starlette (`_json`, `_form`, `_body`), jamais le flux. Le **contenu**
d'un fichier téléversé lui échappe : `sheet_source` retire le NUL à la lecture.
Elle précède les gardes d'accès.

## Identifiants : toujours `DbId` (#1557, #1567)

Tout identifiant entier en chemin, en requête ou dans un corps JSON se type
`DbId` (`app/schemas/ids.py`, 1 à 2 147 483 647, l'`integer` PostgreSQL) : au
delà, la requête levait une `DataError` en 500, invisible en SQLite qui ne
déborde qu'à 2^63. Hors plage, c'est une 422 de validation. Obligatoire en
requête, il s'écrit `Annotated[DbId, Query()]` (`DbId = Query(...)` perd la
borne). Une liste s'écrit `list[DbId]` ; un champ qui était `StrictInt` devient
`StrictDbId`, pour ne pas lire `true` comme l'enregistrement `1`. Le type vit
sous `schemas/` pour que les DTO l'importent sans remonter vers `api/`.
`tests/test_api/test_id_bounds_api.py` parcourt l'OpenAPI et refuse tout
paramètre `id` ou `*_id` entier sans la borne, hors `EXTERNAL_IDS` : le
`run_id` de `/admin/batches/{run_id}/report` est un identifiant de run GitHub
Actions, déjà au delà de l'int4, qui reste un `int` nu. Il refuse de même tout
champ `id`, `*_id`, `*_id_a`, `*_ids` des schémas atteints par un
`requestBody`, objets imbriqués compris ; aucun identifiant externe entier n'y
figure aujourd'hui. Les rangs (`rank_*`) d'un corps se typent `Rank`, même
plage, sous la même garde (#1574) ; aucun autre entier de corps non borné
n'atteint aujourd'hui une colonne `integer` (saison et jour de semaine déjà
bornés, temps en `H:MM:SS`, distances en `float`).

## Protéger une ressource (#115)

`api/deps.require_permission(P.X)` fabrique la garde d'**une** route. Elle nomme
un **pouvoir**, jamais un rôle (FR-017), et se pose **route par route** (FR-018) :

```python
@router.get("/admin/pending-providers")
def list_pending_providers(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission(P.PENDING_PROVIDERS_READ)),
): ...
```

**Jamais en `dependencies=` de router ni d'application.** `admin.py` monte, sous
le même `/admin/`, le signalement anonyme `POST /admin/pending-providers`, appelé
par le formulaire du site public en `.catch(() => {})` : une garde de préfixe
supprimerait la fonctionnalité sans que rien ne la nomme, invisible en
développement et totale en production. Deux tests de #114 l'interdisent encore.
Anonyme ici veut dire **sans RBAC** ; depuis #509, `POST /admin/pending-
providers` comme `POST /participations` restent derrière le mot de passe
partagé du site (`require_site_access`), au même titre que le reste de l'API
hors des cinq exceptions nommées de `v1/router.py`.

**401 avant 403, structurellement** : la fabrique compose `current_user`, donc
une requête sans session n'atteint jamais le contrôle de pouvoir. Le corps du 403
ne nomme ni le pouvoir exigé ni ceux portés (FR-019) — le diagnostic passe par le
journal, côté serveur, avec l'identifiant et la ressource visée.

**Les routers délèguent, ils n'écrivent pas** `roles`, `role_permissions` ni
`user_roles` : une route qui le ferait contournerait du même geste la
non-amplification et l'invariant du dernier administrateur. Un méta-test AST le
verrouille (FR-031) — c'est l'invariant qui se perd à la route suivante et ne se
rattrape pas après coup.

`GET /auth/me/export` (#1674) rend en pièce jointe JSON les données du seul compte de la session, sans code du site : jamais `subject`, `secret_hash` ni la donnée d'une autre personne (auteur ou athlète d'une déclaration de bénévolat, équipiers d'un relais, `raw_data`). Une donnée ajoutée au compte s'ajoute à `services/account_export.py`.

## Administration : révocation, gestes correctifs, doublons, feedback, stats

Six sujets indépendants, chacun sous `/admin/` ou son pendant public, chacun
gardé par son propre pouvoir (jamais le préfixe, cf. ci-dessus) : révocation
d'urgence des sessions (#169), les neuf ressources de `admin_data.py` (#117),
doublons suspects (#288), le journal d'administration en lecture (#501) —
détail dans `docs/api/admin-donnees.md` ; retours utilisateurs (#267) et
statistiques détaillées d'une participation (#272) —
détail dans `docs/api/feedback-stats.md`.

**Le journal s'écrit dans le service, jamais dans la route** (#935) : le service
appelle `services/audit.record` dans la transaction de son effet, et un geste
refusé lève avant d'y arriver. Une route ne touche donc jamais
`admin_action_log_repository`. Tout geste d'administration y passe, rôles,
groupes, liste d'autorisation et révocation de sessions compris ; les commandes
CLI d'amorçage, sans acteur, n'écrivent rien.

## Page bénévoles : une seconde garde, hors du socle SSO (#271)

`volunteers.py` porte dix ressources gardées par `require_volunteer_access`
(`api/deps.py`) — **pas** `require_permission`. Mot de passe partagé (5-6
bénévoles). Décision produit et alternatives rejetées : `specs/20260815-
114258-page-validation-benevoles/research.md` §D1.

**Le renommage, la réattribution, la validation, le rejet et la correction de
champs sont scopés au résultat en attente actionnable** (relevé en revue de
code, #437) : déléguer tel quel à `admin_actions` donnerait au mot de passe
partagé le pouvoir de réécrire
**n'importe quelle** épreuve ou participation en base, validée ou rejetée —
un pouvoir d'administration de fait, sans le contrôle individuel du SSO.
`rename_course` vérifie donc `participation_repository.has_pending_for_course`
avant de déléguer ; `reassign`, `validate`, `reject` et `update_fields`
relisent la participation ciblée pour confirmer `is_actionable_pending`
(`core/validation.py` — en attente **et** non rejetée, #437) — les cinq 404
sinon. `unreject` porte la garde inverse et n'en a pas besoin d'autre :
l'entrée doit au contraire être `is_rejected`, sans quoi il n'y a rien à
annuler.

`POST /benevoles/session` reste **non gardée** — c'est elle qui pose la garde
des dix autres — et `test_public_routes_still_open.py` classe les dix
routes gardées dans `ROUTES_BENEVOLES_FERMEES`, pas dans le préfixe `/admin/`
(ce mécanisme n'a rien à voir avec le SSO/RBAC). Y **ajouter** toute nouvelle
route de ce router : le test range par défaut dans « publique », donc un oubli
se lit comme une régression d'ouverture, pas comme une absence de couverture.

## Mot de passe d'accès au site : deux routeurs jumeaux (#509)

**Sept routers sont exemptés de la garde**, et la liste
`_EXEMPT_FROM_SITE_GUARD` de `v1/router.py` en est la description unique :
`health` (sonde Render ; **503** quand la base ne répond pas, #1070, car le
keep-warm et la supervision ne lisent que le statut), `site_access` (elle pose la garde), `auth` +
`admin_site_access` (le chemin qui installe le tout premier mot de passe sur un
déploiement neuf), `volunteers` (le bénévole n'a que **son** mot de passe, cf. la
section ci-dessus) et `feedback` (revue de #513 — `FeedbackButton` vit dans le
layout racine du front, donc il se rend aussi sur `/acces` et `/benevoles`, où
aucun cookie de site n'existe ; son unique route est déjà bornée par honeypot et
par un plafond compté en base, et `admin_feedback` reste gardé, lui) et
`csp_reports` (#1168 : l'API Reporting du navigateur envoie sans cookies, une
route gardée ne recevrait que des 401). Les
inventaires dérivés de cette liste — `tests/test_auth/test_site_access_gate.py`,
son `ROUTES_EXEMPTEES_PREFIXES` — se mettent à jour du même geste.

## Export CSV d'une fiche athlète (#1375)

`GET /athletes/{id}/participations.csv` rend les lignes de `GET /athletes/{id}`
sans filtre (`list_for_athlete`), mise en forme par `services/athlete_csv.py` :
UTF-8 avec BOM, `;`, virgule décimale (Excel en français), une colonne
« Segment … » par clé de split. Toute cellule texte qui ouvrirait une formule
(`=`, `+`, `@`, `-` non numérique…) est préfixée d'une apostrophe :
`POST /participations` est ouvert sans session, nom d'épreuve et d'équipe y
sont libres. Les résultats en attente ou refusés y sont pour un bénévole seul
(#1519), comme sur la fiche, avec leur colonne « Validation » et sans rang. Même garde que la fiche : le mot de
passe du site seul. Les oppositions (#334) s'appliquent à l'import, il n'y a
rien à refiltrer ici. Construit en mémoire : une carrière tient en quelques
centaines de lignes, et un 404 doit pouvoir partir avant le corps. Le front y
pointe un simple `<a download>` (même origine par le rewrite `/api/*`).

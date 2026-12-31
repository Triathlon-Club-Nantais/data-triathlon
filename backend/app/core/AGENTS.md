# Observabilité SQL

Un étage, éteint ou presque par défaut (#89).

`core/sql_observability.py` — listeners posés sur l'engine par `database.py`.
Deux niveaux : un **seuil de lenteur** (`SQL_SLOW_QUERY_MS`, défaut 100 ms) qui
sort en WARNING sur le logger `app.sql`, et un **bilan agrégé par unité de
travail** (`SQL_QUERY_STATS`, défaut `false`) — une requête HTTP côté web, une
**épreuve** côté CLI. C'est le second qui rend un N+1 visible (« 1812 requêtes
pour 1810 participants ») ; le premier seul ne le montrerait pas.

Trois règles à ne pas relâcher. Le SQL est journalisé **paramétré**, jamais avec
ses valeurs liées : elles portent des noms d'athlètes et des libellés de club, et
partiraient dans les logs Render (test de non-régression dédié). Le bilan sort en
**plusieurs enregistrements**, jamais en message multi-ligne : le formateur JSON
de `core/logging.py` construit son objet à la main — et le **label** de l'unité
de travail subit le même écrasement d'espaces que le SQL, puisqu'il est lui aussi
construit depuis des données scrapées (`rescrape_service.py` le compose avec
`Course.name`) : un retour à la ligne y casserait le JSON tout autant. Et seuil à
`0` **plus** bilan éteint = aucun listener posé, coût strictement nul.

Le socle OpenTelemetry qui vivait ici (`core/tracing.py`) a été **supprimé** :
`OTEL_ENABLED` était à `false` par défaut, aucun collecteur n'a jamais été
hébergé, et 377 lignes plus 4 dépendances attendaient un futur qui n'est pas
venu. Le jour où un collecteur tourne, `setup_tracing` / `shutdown_tracing` se
réécrivent en ~25 lignes. Deux pièges mesurés à ne pas redécouvrir alors :
`FastAPIInstrumentor` pose `http.url` **query string comprise, non masquée** —
`name=LEMÉE+Jean` d'une recherche `/api/v1/athletes` partirait en clair vers le
collecteur, il faut un `server_request_hook` qui réécrit `http.url` ; et un
`shutdown` symétrique est obligatoire, les instrumenteurs OTel étant des
singletons par classe (`BaseInstrumentor`), sans quoi un second `setup` dans le
même process est un no-op silencieux. Design d'origine :
`docs/superpowers/specs/2026-07-31-sql-observability-design.md`.

**EXPLAIN et audit d'index restent à faire** : c'est l'analyse à mener *avec* cet
outil, dont le livrable sera un sondage sous `docs/superpowers/specs/`.
Design : `docs/superpowers/specs/2026-07-31-sql-observability-design.md`.

# Le catalogue de pouvoirs (`permissions.py`, #115)

**La liste de référence des pouvoirs est ici, et nulle part ailleurs.**
Vingt-deux codes de forme `<domaine>:<geste>` — neuf de #115, trois de #197, un
de #170, cinq de #117, deux de #47, un de #169 et un de #275 —, dataclass gelée,
aucun état, aucun accès base ni réseau :
c'est ce qui autorise `core/` (Principe II), et un test le vérifie sur la
**source** du module.

Le geste nomme l'acte métier quand il en a un (`quality:override`,
`pending_providers:handle`) et retombe sur `read`/`write` sinon. La forme CRUD
n'est pas la norme : `courses:update` décrirait une écriture générique que
personne ne détient et que rien ne vérifie.

`P` est la façade d'appel — `require_permission(P.ROLES_READ)`. Passer par un
membre plutôt que par une chaîne n'est pas du confort :
`require_permission("pending_providres")` refuserait tout le monde, en silence.
`tests/test_permissions_catalogue.py` tient les deux bouts par AST — aucun
pouvoir du catalogue ne garde zéro ressource, aucune garde ne cite un code hors
catalogue. **Ajouter un pouvoir, c'est ajouter un membre à `P` et lui poser une
garde** ; il n'y a pas de migration, et le second test rougit tant que la garde
manque.

# La portée des compteurs (`counter_scope.py`, #95)

**Les prédicats gardent la règle, ce module porte les données.** `club.py` et
`discipline.py` décident toujours *comment* on compare — égalité stricte sur une
forme normalisée pour le club, exclusion pour les disciplines — mais *ce qu'on
compare à quoi* vit en base et s'édite depuis `/admin/portee-compteurs`.

Ce module est un **état de processus** dans `core/`, ce que la doctrine de
`permissions.py` juste au-dessus écarte. La différence est assumée et elle a une
cause précise : l'écouteur d'insertion de `Participation` (valeur provisoire
de `counts_for_tcn`, #1206) tourne au flush sans personne pour lui passer une
Session, et les scrapers appellent `is_tcn` ligne par ligne à l'intérieur d'un
import. (`ParticipationOut.is_tcn` lit désormais le verdict stocké, il ne
justifie plus rien ici.) Trois formes plus pures ont été écartées, et il n'est
pas utile de les reproposer :

- passer la configuration en **paramètre** aux prédicats : des dizaines de
  sites d'appel, et l'écouteur d'insertion n'a personne pour la lui fournir ;
- placer le cache dans `services/` et le faire **lire** par `core/` — inversion
  frontale du sens du flux, que le Principe II interdit ;
- laisser `core/` ouvrir **sa propre Session** — une nouvelle occurrence de
  Session hors `repositories/`, également interdite par le Principe II.

Le registre est donc **poussé depuis le dessus** : `services/counter_scope.
load_from_db` lit la base et appelle `load()`. Toutes les flèches restent vers
le bas. Trois points de remplissage, et trois seulement — le `lifespan` de
`app/main.py`, `cli.load_counter_scope` à l'entrée de `python -m app.cli`, et
chaque écriture d'administration.

**`load()` réassigne, il ne mute jamais en place.** L'import d'épreuve tourne
dans un thread d'arrière-plan (le scrape SSE d'`import_service`) et lit le
registre pendant qu'un administrateur peut écrire : réassigner un nom est
atomique du point de vue de ce thread, muter en place lui exposerait un ensemble
à moitié écrit — quelques lignes mal classées, sans erreur ni trace.
`tests/test_core/test_counter_scope.py` le vérifie en gardant une référence
prise avant un `load()`.

**Ce qui compte pour le club est stocké** (#1206) : `Participation.counts_for_tcn`,
écrit par `repositories/tcn_count_repository.recompute_counts_for_tcn`, et
`Course.tcn_count` qui en est le compte. Un libellé de la portée peut être
**ambigu** (« tcn », aussi le Triathlon Club Narbonne) : il ne compte que si
l'athlète est rattaché au club par un autre résultat validé ou une licence. Toute écriture
qui peut changer un verdict recalcule (import, portée, réattachement,
équipiers, fusion, suppression, validation, correction du club) ; une
écriture de la portée le fait à partir des libellés **relus en base**, le
registre n'étant rechargé qu'après le commit. `is_tcn` ne dit plus que
« libellé de la portée » et ne compte rien. Sous PostgreSQL, les recalculs passent un à un
(`lock_repository.lock_club_verdict`) : la règle lit les résultats d'autres
épreuves, deux imports concurrents laissaient un drapeau ou un compte faux.

**Les défauts sont les valeurs d'avant la bascule**, et ce n'est pas un repli de
confort : un registre vide rendrait zéro résultat du club, donc tous les
compteurs du club à zéro, sans erreur — un tableau de bord vide qui ressemble à
un tableau de bord. Un remplissage oublié dégrade vers le comportement d'hier.
Le prix est deux sources pour la même valeur, ici et l'amorçage de la migration
`35c74bb2c7b4` ; `tests/test_migrations.py` vérifie qu'elles ne divergent pas.
La suite de tests, qui monte son schéma par `create_all` et n'a donc pas les
lignes amorcées, s'exécute sur ces défauts.

**Ce qui est configurable est l'ensemble des libellés, jamais la
normalisation.** `_normalize_sql` est compilée dans l'index fonctionnel
`ix_participations_club_normalized` : la toucher sans migration de
reconstruction périme cet index en silence (cf. `club.py`). Ajouter un libellé
ne change pas l'expression indexée ; changer la façon de comparer, si.

La frontière est tenue par le code — aucune surface d'API n'atteint
`_normalize_sql`, et `normalize_value` réutilise `normalize_club` — mais sa
**garde de test** ne la couvre pas entièrement : la vérification de l'index
(`tests/test_repositories/test_course_repository.py`) tourne sur un schéma monté
par `create_all`, donc sur l'expression courante. Elle ne détecterait jamais un
index devenu périmé dans une base déjà migrée. C'est antérieur à #95 (cf. #351),
mais trois documents s'appuient désormais sur cette frontière : le jour où
`_normalize_sql` change, la migration de reconstruction est à écrire à la main.

Conception : `specs/20260826-154613-portee-compteurs-configurable/`.

# Les listes des revues (`cached_value.py`, #1352, #1384)

Second état de processus de `core/`, pour une raison plus simple que la portée
des compteurs : les revues « doublons » et « identités » rejouaient leur
détection entière (1 à 2 s de SQL) à chaque affichage de leur liste et de leur
pastille, sur un backend à un seul process. Chaque service garde sa liste de
candidats dans son `candidates_cache` (5 min) : `cached_candidates` la sert à
l'écran, `count` en prend la longueur pour la pastille (`GET /admin/badge-counts`, #1385), une seule détection par
génération pour les deux. `find_candidates` reste la détection brute, sans cache.
**Tout commit du process vide ces listes** (écouteur `after_commit` sur
`Session`) : la liste des écritures qui les changent (correction d'une fiche,
détachement, suppression, fusion, arbitrage…) ne se tiendrait pas à la main, et
la première revue de #1352 en avait oublié huit. Une génération empêche un
calcul lent commencé avant un commit d'écrire sa valeur après lui, et un verrou
fait attendre la pastille derrière la liste quand les deux arrivent ensemble
après une écriture, sans jamais retenir le commit. Un import en cours dans le
process committe sans cesse : chaque lecture d'une revue pendant ce temps
relance la détection. La liste
rendue est partagée entre les requêtes : on la lit, on ne la modifie pas. Seul
angle mort : une écriture d'un autre process (CLI de batch), fausse jusqu'à
l'expiration. `tests/conftest.py` les vide entre deux tests.

Les médianes de splits du club (`club_service.split_medians_cache`, #1886) y
passent aussi, comme la synthèse d'une épreuve (`stats_service.course_summary_cache`, #2271) : la valeur gardée est un dictionnaire par filtre ou par épreuve, plafonné.

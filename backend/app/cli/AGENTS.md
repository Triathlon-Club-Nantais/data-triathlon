# Sorties de la CLI (stdout parsable)

## Où lire quoi

Ce fichier se charge dès qu'un fichier de `backend/app/cli/` est lu : il ne porte que les
invariants, pièges et interdits. Le détail vit ailleurs, lu sur renvoi. Lire la
page de la ligne concernée **avant** de toucher à ce qu'elle nomme.

| Avant de toucher à | Lire |
| --- | --- |
| Lancer ou ajouter une commande (liste des invocations) | `docs/cli/invocations.md` |
| `services/batch.py`, parallélisme, ciblage par URL, bilans, `--dry-run`, `weekend-digest` | `docs/cli/batches.md` |
| `grant-role`, `allow-email`, `set-site-code`, `revoke-sessions` | `docs/cli/comptes-et-acces.md` |
| `reconcile-athletes`, `purge-*`, `backfill-genders`, `requalify-challenges`, `anonymize-youth` | `docs/cli/reprises.md` |

**Toute invocation exige une base joignable, `--help` compris** (#95) :
`__main__.py` remplit le registre de la portée des compteurs avant `app()`, et
**sans garde**, là où le démarrage de l'API attrape l'échec et journalise un
avertissement. L'asymétrie est voulue : un batch qui tourne sur une
configuration périmée classe des milliers de participations à côté, en silence
— échouer fort y est préférable. Le prix, assumé, est qu'un `--help` hors ligne
échoue lui aussi.

## La couche

`app/cli/` est une **couche mince**, zéro logique métier : `commands/` (une
commande par fichier), `progress.py` (reporters Rich/Plain, `select_reporter`),
`reports.py` (rendu des bilans + émission). La boucle vit dans
`services/batch.py` — elle consomme `import_service.iter_import_event()`, le
générateur de phases du SSE, et relaie la progression via le Protocol
`ProgressReporter` de `services/progress.py` (`NullReporter` = le défaut muet).

Règle structurante, pas un détail : **stdout reste parsable**. La progression sort
donc toujours sur **stderr** (Rich en terminal, lignes simples sinon — cron, CI,
redirection), et avec `--json`, le rapport texte y bascule aussi : stdout ne
contient alors **que** la ligne JSON, d'où `… --json | jq` sans découpage. Sans
`--json`, le rapport texte sort sur stdout comme attendu.

Un batch interrompu (Ctrl-C) émet son **bilan partiel** — texte et, le cas
échéant, JSON — **avant** de sortir en code **130** : le travail déjà persisté
n'est jamais perdu de vue (chaque épreuve est commitée séparément). `--no-progress`
coupe la progression (le rapport final, lui, est toujours émis) ; `--plain` force
les lignes simples même en terminal.

**Codes de sortie** (`cli/reports.emit_outcome`) — le bilan est **toujours émis
avant** la sortie :

| Code | Sens |
| --- | --- |
| `0` | Succès, y compris **partiel** (quelques épreuves en échec sur N, ou des manches d'une épreuve en échec) ou « rien à faire » (zéro épreuve ciblée). Un dry-run sort toujours en 0. |
| `1` | **Erreur SQL non rattrapée** (`cli.run` : journalisée sur stderr, `DETAIL` masqué, sans bilan), ou **échec total** : aucune des épreuves ciblées n'a abouti (`batch.is_total_failure` : `errors` moins les épreuves partielles `>= events > 0`, `events` comptant les épreuves). Sinon un cron dont les 53 épreuves échouent n'alerterait jamais. |
| `2` | **Erreur d'usage** (convention Click) : option invalide — notamment `--provider` / `--only-provider` inconnu, rejeté avant tout travail par `cli/validators`. Une `--url` **passive** n'en fait plus partie : elle est redirigée, pas refusée (voir plus bas). |
| `130` | Ctrl-C. **Prioritaire sur 1** : une interruption est une action de l'opérateur, pas une panne. |

Un tube fermé (`… | head -2`) ne fausse aucun de ces codes : le `BrokenPipeError`
est rattrapé, et le bilan bascule sur stderr plutôt que d'être perdu.
**Où ces batches tournent désormais** (#47) : plus sur un poste de développement,
mais sur un runner GitHub Actions (`.github/workflows/batch.yml`), déclenché
depuis `/admin/batches`. La planification hebdomadaire ne lance plus
`rescrape-db` (#1271) : seulement `purge-retention`, `sync-club-members`,
`purge-orphans` et `weekend-digest`. Rien n'a changé
dans la CLI — c'est bien elle qui s'exécute — mais le workflow **dépend** de deux
propriétés décrites ci-dessus, et les casser casserait l'écran d'administration
sans qu'aucun test de la CLI ne bouge :

- **la séparation stdout/stderr** : avec `--json`, stdout est redirigé vers
  l'artefact du bilan et stderr vers le rapport. Capturer les deux ensemble
  rendrait l'artefact invalide, et le bilan illisible par `GET …/report` ;
- **le code de sortie** : c'est lui qui rend l'exécution rouge ou verte, donc
  lui seul qui alerte. Le `1` d'échec total est la seule alerte du dispositif —
  il n'y a **aucun** autre canal.

Le workflow n'invente aucune option : il compose la même ligne de commande que
celle documentée ici, à partir d'un catalogue fermé d'entrées.

**Manches en échec** (#1895) : une épreuve dont des manches échouent compte dans
« en erreur » et `failures[]`, ses manches réussies restant dans les compteurs.
`failures[].partial` dit qu'une partie a abouti, même sans rien de neuf : elle n'entre
pas dans l'échec total.

**Vocabulaire** : la CLI compte des **épreuves** (une source **active** unique),
jamais des courses. Une épreuve porte N `Course` en base (heats Breizh Chrono,
variantes individuel/relais) : `rescrape-db` dédoublonne par URL de source active
avant le batch, donc « Épreuves ciblées : 12 » sur une table de 53 courses n'est
pas une perte.

**Ce que le rescrape ne touche jamais : les sources passives** (#282). Une épreuve
publiée par deux chronométreurs porte N sources dont une seule active, et le batch
ne scrape que celle-là — `--provider` nomme donc le provider de l'**active**, et
une épreuve sans source active (saisie manuelle, ou passives seules) n'est pas
ciblée du tout. Sans ce filtre, `rescrape-db` recréait les doublons que la table
des sources existe pour supprimer.

**Deux unités dans un bilan**, et chaque libellé doit le dire : « Épreuves
ciblées / traitées / en erreur » comptent des **épreuves** ; « Participants
ajoutés / mis à jour / déjà en base » comptent des **participants** (ce
troisième compteur distingue l'upsert d'un simple `skipped` : une
participation déjà en base dont un champ a changé est mise à jour, pas
seulement conservée). Ne pas revenir à des libellés muets sur l'unité
(« Importées / Ignorées ») : lus sous « Épreuves ciblées : 42 », ils se
comprennent en épreuves, et « Ignorées : 5820 » devient un non-sens.
« Épreuves traitées » n'apparaît que sur un bilan interrompu, où elle situe le
Ctrl-C (7 des 42).

**Réconciliation de l'identité d'athlète** (issue #66) : `rescrape-db` n'est plus
purement additif. Sur un dossard déjà en base, il **résout l'athlète** et, si la
source publie un autre nom qu'au dernier passage, **réassigne
`participation.athlete_id`** — puis supprime en fin de batch les fiches d'athlète
ainsi vidées (`athlete_repository.delete_orphans`, no-op sur une base sans
orphelin). Le bilan compte, unités nommées : « Participations réconciliées »,
« Athlètes fusionnés », « Athlètes orphelins supprimés ». **Aucun détail
nominatif**, ni dans le rapport ni dans `--json` : ce bilan part dans les
journaux publics du workflow de batch.

**Il met aussi à jour les valeurs** d'une participation existante : rangs, temps,
statut, splits, club, catégorie, équipe, relais, ligne brute. Une valeur non vide
et différente remplace celle en base, les splits en bloc. Deux lignes sans
dossard et de même nom sur une épreuve sont sautées. Une valeur vide
n'efface rien, sauf :

- la ligne brute, toujours remplacée ;
- un DNS, DNF ou DSQ explicite, dont les rangs et temps publiés font foi, même
  vides (et qui vide les splits d'un DNS) ;
- un temps illisible en base ;
- les règles des manches jeunes (`services/youth_anonymity.py`).

Sans statut publié, le statut est déduit du temps conservé (finisher ou DNF).

**Ce qu'une reprise protège** :

- un résultat réattribué par un admin (`athlete_locked`) garde sa fiche, et un
  relais composé garde ses équipiers. Leurs valeurs suivent la source ;
- une saisie manuelle **validée** n'est plus jamais écrite par une relecture
  (#2112), ni par ses valeurs, ni par sa fiche, ni par son attente. Validée
  veut dire ni en attente ni refusée, et datée (`validated_at`) ou munie d'un
  lien de preuve, qu'aucun scraper ne publie
  (`import_fields.is_validated_entry`). Un relais qu'un admin a composé sur une
  saisie en attente la suit (#2097). Un résultat scrapé réattribué n'est pas une
  saisie. Contrepartie : une correction publiée plus tard par le chronométreur
  n'est pas reprise sur ces lignes ;
- la ligne publiée qu'une telle saisie prend n'est pas enregistrée : celle de
  même dossard, quelle que soit la personne ; sinon celle de même nom (ordre
  indifférent, mais l'ordre enregistré l'emporte s'il est publié ; jamais un
  autre club, un libellé qui ne nomme aucun club (`is_placeholder_club`, « Fém »…)
  valant un club absent, et « Non licencié » ou un club absent n'en étant pas un
  hors des manches jeunes, au risque de ne pas enregistrer un homonyme non licencié ;
  une ligne sans club cède toutefois à la ligne de même nom publiée sous le club
  de la saisie, quel que soit leur ordre (en manche jeunes aussi, hors « Non
  licencié ») ;
  pour un relais, le nom d'équipe ou la composition entière). Sous
  un autre dossard, seulement si le nom n'est publié que sous un dossard sur
  l'épreuve : deux homonymes ont chacun leur résultat. Un relais
  composé laisse la ligne à une saisie individuelle en attente de même nom
  (#2097). Quand la ligne écartée nomme quelqu'un d'autre ou porte un autre
  dossard que la saisie, l'épreuve reçoit l'anomalie `bib_held_by_entry`
  (compte seul, sans nom). Pour l'enregistrer : supprimer la saisie, puis
  relire l'épreuve ;
- à la relecture, un libellé qui ne nomme aucun club (« Fém ») n'écrase pas le
  club enregistré d'un résultat, comme un club vide (#2184) ;
- relu sans dossard sous **plusieurs clubs**, un même nom ne donne plus à une
  fiche un club autre que TCN : la ligne d'un homonyme n'est pas renvoyée sur la sienne ;
- une saisie **en attente** est remplacée par la ligne publiée de même dossard
  (sans dossard, de même nom) dès qu'elle porte un temps ou un rang, ou un statut
  quand la saisie n'a pas de temps (un DNF, DNS ou DSQ publié n'efface donc pas un
  temps tapé, hors manches jeunes anonymisées) : rien de ce qui a été tapé ne survit (rangs,
  temps, splits, catégorie, équipe, lien de preuve) et l'attente est levée. Sa
  fiche change si le nom publié est autre. Sans dossard, la ligne d'un homonyme
  est écartée comme pour une saisie validée (autre club, ou ligne sans club face
  à une ligne sous le club de la saisie) et a son propre résultat. Une ligne qui a
  perdu son club (vide, « Non licencié ») reste celle du résultat officiel
  enregistré dont aucune ligne ne publie plus le club ; à l'inverse, une ligne
  sous un club ne prend pas un résultat sans club qu'une autre ligne publie encore ;
- dans une **manche jeunes** (#1906), seules les saisies sous un libellé TCN (ou
  ambigu) sont concernées. En attente, seul un résultat officiel de membres du
  club (libellés sans ambiguïté) la remplace, sauf fiche réattribuée. La saisie
  validée d'un autre club suit l'anonymat quand la ligne jeune publiée nomme la
  même personne (même dossard, ou sans dossard d'un côté) ; une autre personne
  sous son dossard ne l'écrit pas. Si cette ligne est sous un libellé TCN (ou
  ambigu), la saisie validée d'un autre club, sans club ou « Non licencié » prend
  ce libellé et rien d'autre : temps, rangs, statut et preuve restent (#2181). Un
  nom publié sous plusieurs dossards ou clubs (hors ligne au dossard de la saisie), une ligne à dossard déjà comptée
  à côté d'une saisie sans dossard, une ligne qui a déjà son résultat ou la saisie de son dossard, ou un
  ordre du nom publié à part ne donnent pas ce libellé. Sans libellé TCN, la ligne sous un autre
  dossard reste une ligne distincte. Une ligne **adulte** de même nom écrit sa catégorie sur la saisie
  qui n'en a pas (rien d'autre), qui reste ainsi nommée ; une catégorie saisie n'est jamais remplacée. Limite : deux lignes
  homonymes sans dossard n'en font qu'une, qui reprend la saisie comme avant.
- une ligne jeune déjà enregistrée **sans dossard** est anonymisée quand la source
  active publie cette personne sous un autre club, ou sans club (« Non licencié »
  compris), avec ou sans dossard (#2142). Un **licencié** de la liste (nom, ou
  fiche liée) garde sa ligne enregistrée nommée quel que soit le club publié, sans
  que la nouvelle ligne le soit pour autant ; un relais resté entier n'est gardé à
  ce titre que si tous ses équipiers sont licenciés. Restent aussi nommés : une fiche
  réattribuée ou composée en relais par un admin, ou tenue par une saisie du club,
  où qu'elle soit sur l'épreuve, et tout nom qu'une autre ligne de la même lecture
  garde ou laisse indécis (saisie, ligne adulte, ville, sigle « TCN »). La ligne
  elle-même passée de « TRIATHLON CLUB NANTAIS » au sigle « TCN » est en revanche
  anonymisée si la fiche n'est ni rattachée au club ni celle d'un licencié. Une
  ville à la place du club, un libellé qui n'en nomme aucun (« Fém », « Homme » ; il
  n'est pas non plus écrit sur le résultat jeune et ne prouve pas qu'un vrai club est
  publié, #2184), ou une lecture de la source active qui ne publie aucun
  vrai club sur l'épreuve (colonne perdue) ne disent rien, pas plus que « - » ou
  « . » (une colonne vide, elle, compte) ; une source passive ne fait pas tenir un
  jeune pour parti, ni une ligne dont le dossard était déjà en base avant la lecture.

La **bascule de source** garde les saisies manuelles, en attente ou validées :
les règles ci-dessus s'appliquent aux résultats de la nouvelle source. Elle est
refusée si elle devait réécrire une saisie autrement que par le résultat officiel
de la même personne.
La **fusion d'épreuves** reporte les saisies de l'épreuve absorbée sur la
conservée, avec les mêmes règles. Elle est refusée quand le report est ambigu
(plusieurs résultats possibles, saisie des deux côtés, autre personne ou équipe
sous le dossard d'une saisie, temps en attente face à un résultat sans temps ni
rang, équipe en partie commune, même fiche sous un autre
club, fiches homonymes, résultat d'en face rattaché ou composé à la main,
réclamation en attente sur le résultat qui disparaîtrait, fiche qui resterait
sans résultat avec une validation de saison, manche jeunes hors résultat officiel
du club). Les autres résultats de
l'épreuve abandonnée sont supprimés (#1897).

Garde structurante : une correction qui **viderait le prénom** n'est jamais
appliquée (cas « JP ROUX » / prénoms stockés en majuscules).

`--dry-run` a changé de nature : il **scrape désormais** (le prix d'un aperçu
véritable) et **ne persiste rien** (rollback au lieu de commit). Il rend les
mêmes compteurs sans écrire. `--limit` / `--url` le bornent. Un dry-run sort
toujours en code 0.

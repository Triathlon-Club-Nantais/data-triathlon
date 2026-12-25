# Batches : `import-sheet`, `rescrape-db`, `weekend-digest`

Renvoyé depuis `backend/app/cli/AGENTS.md`.

**Parallélisation par chronométreur** (#690) — `run_batch` traite les
épreuves d'un même chronométreur strictement en séquence (même délai de
politesse qu'avant), mais des chronométreurs différents scrapent en même
temps, bornés par `--max-concurrent-hosts` (défaut **4**, sur les deux
commandes). Un chronométreur qui publie sur plusieurs domaines (Wiclax,
RaceResult — cf. `_HOSTS` dans `app/scrapers/registry.py`) reste **un seul**
groupe de politesse : la clé de regroupement (`batch._group_by_host`) vient de
la résolution de provider du registre, jamais du domaine réseau littéral de
l'URL. `--max-concurrent-hosts 1` retrouve le comportement strictement
séquentiel d'avant #690. Conséquence sur `--json` : dès que le lot couvre plus
d'un chronométreur, l'ordre des listes `failures` / `passive_sources` /
`reassignments` n'est **plus garanti** égal à l'ordre du lot d'entrée — leur
**contenu**, lui, reste identique à une exécution séquentielle. La
progression (Rich et `--plain`) nomme désormais le chronométreur de chaque
ligne/tâche, plusieurs épreuves pouvant être « en cours » à la fois.

**Deux modes de sélection pour `rescrape-db`**, exclusifs l'un de l'autre :
par filtre sur la base (`--provider`, `--older-than`), ou par URL explicite
(`--url`, répétable, et `--urls-from <fichier|->`). Le second **court-circuite
la base** : une URL inconnue en table `course` est scrapée normalement, sans
avertissement — c'est le cas nominal du rejeu d'un échec d'import, dont
l'épreuve n'a rien persisté. Les combiner est une erreur d'usage (code 2) : ce
sont deux modes, pas des filtres à composer. `--limit` reste compatible avec les
deux : il borne la liste finale, il ne sélectionne rien.

Corollaire côté ciblage explicite, seule exception au « URL inconnue = scrapée
sans avertissement » : une URL **connue mais passive** est **remplacée par
l'active de son épreuve**, et la substitution est annoncée sur **stderr** (stdout
reste le canal `--json`). Le batch continue et sort par ses codes habituels — ce
n'est plus une erreur d'usage : une URL périmée dans un fichier de soixante-dix
ne doit pas coûter les soixante-neuf autres, et un refus global n'apprenait à
l'opérateur rien de plus que ce message. La trace sur stderr est ce qui permet de
corriger le **fichier**, que la CLI ne réécrit pas.

Deux propriétés à ne pas casser en y touchant : la substitution peut faire
**doublon** avec une active déjà présente dans le lot — c'est
`_items_from_urls` qui l'absorbe en dédoublonnant, la CLI ne s'en occupe pas ;
et une passive dont l'épreuve n'a **aucune** active (saisie manuelle, #283) part
**telle quelle**, sans redirection possible : elle est la seule publication
connue, aucun doublon n'est possible, et la refuser ne scraperait rien du tout.

**Détail des épreuves en erreur** : le compteur « Épreuves en erreur : N » dit
*combien*, pas *lesquelles*. **Les deux commandes** listent donc les échecs
(URL + cause) sous « Épreuves en erreur (détail) : » — la boucle `batch`
collecte un `BatchFailure(url, label, message)` par épreuve fautive (phase
`error` ou exception rattrapée). Ce détail est aussi dans la charge `--json`
(`failures`), et borné aux seuls échecs : il reste léger, contrairement à la
liste de toutes les épreuves. C'est lui qui referme la boucle de rejeu
(`… --json | jq -r '.failures[].url' | … rescrape-db --urls-from -`), sans
fichier d'état. À distinguer des **liens non supportés** (`ignored_by_host`,
suivis dans #33) : ces derniers ne sont **jamais** soumis au batch, ils ne
comptent ni en succès ni en échec.

Une épreuve dont des manches échouent (#1895) figure dans ce détail, ses manches
réussies restant comptées ; `partial: true` dit qu'elle n'entre pas dans l'échec
total (code `0`), elle se rejoue par la même boucle.

**Sources enregistrées, non principales** (#283) — le troisième cas, qui n'est ni
l'un ni l'autre. Une URL soumise pour une épreuve **déjà connue** est rattachée à
elle comme source secondaire : rien n'échoue, rien n'est ajouté au classement, et
les compteurs ne bougent donc pas d'un iota. Les deux commandes listent ces URLs
sous « Sources enregistrées, non principales (détail) : », avec le message qui
**nomme l'épreuve** — sans lui, l'opérateur d'un import Sheet de 300 lignes ne
peut pas distinguer une URL absorbée d'un import ordinaire à zéro nouveauté. Le
champ `passive_sources` est dans la charge `--json`, et dans `SHARED_FIELDS` :
`run_batch` les collecte pour les deux commandes, deux rendus divergeraient sans
raison. À ne pas confondre avec la redirection de #282, qui porte sur une URL
**déjà** passive passée à `--url` : celle-là est corrigée avant le batch, en
substituant l'active ; celle-ci constate après coup, sur une URL que rien ne
permettait de rediriger d'avance.

Le nettoyage des orphelins (`delete_orphans`) tourne en fin de `rescrape-db`
et dans `purge-orphans`, que la planification hebdomadaire lance seule (#1271) :
le chemin web (`import_event`/SSE, une épreuve à la fois) réassigne et commite
mais **ne** balaie **pas** l'ancienne fiche vidée. Elle reste orpheline jusqu'au
balayage suivant, et ce n'est jamais un balayage **par épreuve** : un orphelin
après l'épreuve A peut être ré-attaché par l'épreuve B du même batch.

## `weekend-digest` (#1363)

Message Slack du lundi pour le bureau : `--date AAAA-MM-JJ` (défaut : aujourd'hui,
UTC) couvre la **semaine du lundi au dimanche** qui précède celle de cette date :
une relance le mardi vise la même semaine que le lundi. Une épreuve courue plus tôt
(60 jours au plus) mais importée pendant cette semaine est citée avec sa date (#2129) ;
importée le lundi même, elle attend le récap suivant. Une épreuve n'est donc citée
qu'une fois, sauf doublon, fusion ou suppression suivie d'un réimport. Un résultat TCN
ajouté, ou une saisie validée, après coup sur une épreuve déjà en base ne la fait pas
réapparaître. Une ligne par épreuve ayant au
moins un TCN validé : nom (lié à `AUTH_REDIRECT_BASE_URL/courses/<id>`, sans lien
si vide), nombre de TCN classés, podiums (rang 1 à 3 au général, par sexe M/F ou
dans leur catégorie). Les noms cités excluent les fiches anonymisées par une
opposition (#1172) et les jeunes (épreuve, catégorie ou date de naissance connue) ;
les décomptes les incluent. Un relais (résultat ou épreuve marqués) ne nomme que ses
membres du club ; sans équipe composée, la même règle vaut pour la fiche porteuse.
Membre : licence rattachée, ou résultat individuel validé compté pour le club
(`member_record_ids(individual_only=True)`, le résultat du relais ne prouvant rien
sur chaque équipier, ni aucun résultat à équipe composée). Une fiche dont le nom est un
libellé d'équipe (séparateurs de `opposition_service.TEAMMATE_SEPARATOR`) n'est jamais
citée, ligne marquée relais ou non. Sans aucun nom à citer, le podium reste affiché,
sans nom. Un relais dont un nom est retiré et sans catégorie, ou de catégorie « MIX », ne
cite personne, l'âge des autres n'étant plus jugeable. Une épreuve « parents-enfants » non plus. Logique :
`services/weekend_digest.py`.

Sans `SLACK_DIGEST_WEBHOOK_URL` et sans `--dry-run`, un avertissement est journalisé
et la commande sort en 0 sans ouvrir la base. Ni épreuve ni file à traiter : rien n'est posté, une
ligne d'information, code 0. `--dry-run` affiche le message sur stdout sans le
poster. Échec Slack (erreur HTTP, statut ≥ 400) : code 1, pour que le run planifié
rougisse ; l'URL du webhook n'apparaît ni dans les messages ni dans les journaux (le logger `httpx` est relevé à WARNING avant l'envoi).

Le message se termine par une ligne « À traiter » (#1952) : le nombre d'éléments de chaque
file non vide du back-office, plus la validation des épreuves (`/benevoles`), avec un lien
vers l'écran si `AUTH_REDIRECT_BASE_URL` est posé. Des nombres seulement, aucun nom. Les
comptes sont ceux des pastilles (`services/admin_badge_counts.py`). La ligne part seule
quand aucune épreuve n'est à citer ; ni épreuve ni file, rien n'est posté.

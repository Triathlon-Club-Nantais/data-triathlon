# Reprises et nettoyages ponctuels

Renvoyé depuis `backend/app/cli/AGENTS.md`.

## `reconcile-athletes` (#906, epic #1146)

Reprise **ponctuelle** des fiches d'athlètes en double. Sans `--yes`, la commande
calcule le plan complet et n'écrit rien ; avec `--yes --by-email <adresse>
--plan-from simulation.json`, elle exécute **exactement** le plan relu (sans
`--plan-from`, elle en recalcule un juste avant), une transaction par opération,
chaque fusion (`athlete_merge.merge_athletes`) et chaque renommage
(`athlete.update`) journalisés au nom de ce compte. Elle ne vérifie pas son rôle,
comme `grant-role` : l'accès à la base est le privilège. `--plan-from` n'accepte
que le JSON d'une simulation (code `2` sinon). Trois familles, dans cet ordre : noms
« NOM, Prénom » mal découpés (renommés, ou fusionnés dans la fiche qui porte
déjà l'identité), homonymes distingués d'une même clé (fusionnés dans la fiche
principale, ce qui répare aussi la scission #900), paires inversées et
concaténées (fusionnées si même club ou même genre, renseignés, et jamais une
même épreuve, la règle Q3 de `athlete_identity_review.recovery_would_merge`).
Chaque fusion se juge sur la fiche telle que les fusions précédentes du plan
l'auront faite (`athlete_repository.identity_facts`, lus en lot) : toute fusion
que `athlete_merge.blocking_reason` refuserait part en revue (`/admin/identites`),
jamais en force, comme toute paire qu'un admin a déclarée distincte (`ignored`).
Chaque fusion relit les paires écartées juste avant de s'exécuter : une paire
écartée depuis la simulation est consignée en erreur, sans fusion (#1973).
Partent aussi en revue les noms virgulés sans découpage sûr (`unparsed`) et les
homonymes sans fiche principale (`no_principal`) ; les fiches factices et les
équipes (relais seulement, ou `&`) sont laissées. La progression sort sur stderr
(`--no-progress` la coupe).
Une opération devenue impossible entre la simulation et l'application est
consignée dans `errors`, les autres continuent : code `0`, sauf si **toutes**
échouent (`1`). Ctrl-C, pendant le calcul comme pendant l'application, rend le
bilan partiel (`interrupted`), code `130` ; ce qui est fait reste commité et une
nouvelle simulation ne le contient plus. Logique :
`services/athlete_reconciliation.py`. Procédure : `docs/ci-cd.md`.

## `purge-timepulse-duplicates` (#1004)

Nettoyage **ponctuel** : une épreuve timepulse d'avant #674 (nom nu) que son
premier rescrape a doublée par ses épreuves qualifiées. Sans `--yes`, la
commande liste et n'écrit rien. Avec `--yes`, elle passe par
`admin_actions.delete_course`, le geste de l'écran, journalisé au nom du compte
`--by-email` (le journal exige un auteur). Garde : **chaque** dossard nommé de
l'épreuve doit être repris par une épreuve de même URL active, même date, dont le
nom la prolonge par ` - <parcours>` ; un seul dossard orphelin la garde. La
logique vit dans `services/timepulse_cleanup.py`. Procédure : `docs/ci-cd.md`.

## `purge-relay-twins` (#1195, #1197)

Même patron que `purge-timepulse-duplicates` : une épreuve solo laissée à côté
de sa jumelle relais (même URL active, même nom, même date) par un rescrape
d'après #963. Garde : **chaque** dossard nommé de l'épreuve solo doit être repris
par la jumelle ; une équipe absente du relais la garde, donc rescraper avant de
purger. Depuis #1204 l'import requalifie en place quand il le peut, la commande
ne reprend que l'existant. Logique : `services/relay_twin_cleanup.py`.

## `backfill-genders` (#1201)

Rattrapage **ponctuel** du sexe vide des fiches, prérequis de #990. Sans
`--yes`, simulation ; avec, écriture en un lot, sans journal d'administration
(donnée dérivée, pas un geste). Indice par résultat : la ligne source
(`sex`, `sexe`, `gender`, `genre`) sinon la catégorie
(`utils.gender_from_category`). Une fiche n'est remplie que si **tous** ses
indices s'accordent. Logique : `services/gender_backfill.py`.

## `requalify-challenges` (#1008)

Reprise **ponctuelle** des classements Challenge importés avant #1008 comme des
épreuves (Klikego 286 et 287 en production). Sans `--yes`, la commande liste et
n'écrit rien. Avec `--yes`, elle enregistre le Challenge (`challenge_service.save`)
**puis** supprime l'épreuve par `admin_actions.delete_course`, journalisé au nom
du compte `--by-email`. Elle applique le test de l'import : nom passant
`heat_is_challenge`, et au moins 90 % des athlètes présents sur au moins deux
autres épreuves du même jour. La logique vit dans
`services/challenge_requalification.py`. À lancer une fois après le déploiement.

## `anonymize-youth` (#1906)

Reprise des manches jeunes déjà importées : les jeunes des autres clubs perdent
nom, club, catégorie, équipe et ligne brute, rang et temps restent, et les fiches
devenues orphelines sont supprimées (`delete_orphans_among`), avec leurs
variantes et clubs confirmés ; une fiche qu'un compte, une demande, un
licencié, un bénévolat, une validation de saison ou une ligne Challenge désigne
reste, et le rapport la compte. **Sans `--yes`, simulation** : tout est calculé
puis annulé, seuls des nombres s'affichent. **Avec `--yes`, irréversible** :
seule une sauvegarde rendrait un nom. Sans réseau, rejouable sans effet. Le
rapport signale (`ALERTE`, `short_lists` en JSON) les saisons lues dont la liste
des licenciés compte moins de 50 noms : la compléter avant, un jeune du club
sans libellé clair et absent de la liste est anonymisé. Une saison sans aucune
liste, ou une épreuve sans date, est jugée sur toutes les saisons. Une saisie
manuelle « TCN » en attente ou validée n'est pas touchée. Un nom d'épreuve
« parents-enfants » ou « pour les enfants » ne suffit pas à la dire jeune (#2168,
`core/youth.py`). Logique : `services/youth_anonymity.py`.

Avant une exécution en production, dans cet ordre :

1. **Listes des licenciés sans alerte.** `--yes` écrit même quand le rapport
   affiche `ALERTE` : c'est à l'opérateur de s'arrêter.
2. **Contrôle à la main des licenciés rattachés** dont la fiche porte des lignes
   jeunes sous un autre club. Une seule ligne sous un club que la fiche ne
   connaît pas par ailleurs est anonymisée, mais deux lignes sous le même autre
   club se justifient l'une l'autre et restent nommées, même si ce sont celles
   d'un homonyme : la reprise ne le voit pas, d'où le contrôle.
3. **Sauvegarde** de la base, seul retour possible. Cette copie est détruite sous
   21 jours, durée annoncée par la politique de confidentialité (#2108) : au delà,
   elle garderait des données effacées.
4. **Simulation relue** (sans `--yes`), sur la base telle qu'elle sera reprise.

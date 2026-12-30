# Relais composé et ligne au dossard déjà enregistré : design (#2212)

**Recommandation : option 3.** Une ligne sans club ne rejoint le relais composé que
si elle est la seule candidate, et le relais composé suit sa ligne quand elle reçoit
un dossard. La règle de l'issue, appliquée seule, corrige le premier cas mais fait
écraser un résultat composé dans le cas voisin.

« Relais composé » : résultat sans dossard, attribué à ses équipiers par un admin.
Il n'est retrouvé que par son nom d'équipe (`_teams_without_bib`).

## Cas A retiré après revue

Le texte qui suit recommande l'option 3. Sa moitié « ligne sans dossard » (cas A) n'est
pas livrée : `_left_to_its_club` garde la règle d'origine. La ligne du composé qui a
perdu son club et une équipe homonyme sans club présentent le même état en base, et la
même lecture. Aucune règle ne les distingue, et la jonction pouvait écraser le composé
avec le résultat d'une autre équipe. Ce qui reste en cas A : un résultat en double, le
composé garde ses valeurs. Un doublon visible vaut mieux qu'une donnée perdue.

La reprise du dossard (cas B, D, E) est livrée, avec une condition de plus : quand le
relais composé a un club, la ligne doit porter le même (`canonical_club_key`).

## Ce qui a été mesuré

Sonde jetable sur `persist_results`, SQLite de test, sur `ab175e5e`. Chaque option a été
prototypée hors dépôt, dans les deux ordres de publication, avec une relecture de
plus à la fin. Départ : relais composé « LES REQUINS », TCN, 1:00.

| Relecture | Aujourd'hui | 1. Règle de l'issue | 2. Règle gardée | 3. Gardée + reprise du dossard |
| --- | --- | --- | --- | --- |
| **A.** Dossard 2 (TCN) en base ; la ligne du composé perd son club, 1:01 | composé figé à 1:00, doublon | à jour | à jour | à jour |
| **B.** La ligne du composé prend le dossard 5, 1:01 ; homonyme sans club ni dossard, 1:30 | composé figé, deux ajouts | deux ajouts, puis **composé écrasé (1:30)** à la 2e lecture | comme aujourd'hui | à jour, dossard 5 ; seul l'homonyme est ajouté |
| **D.** Comme B, le dossard 2 ayant disparu de la source | comme B | **écrasé** à la 2e lecture | comme aujourd'hui | à jour |
| **E.** Le dossard 5 d'abord seul, l'homonyme à une lecture suivante | composé figé, deux ajouts | **écrasé** | **écrasé** | à jour, homonyme ajouté |
| **F.** Dossard 2 en base ; seule reste une ligne sans dossard d'un autre club | ligne ajoutée à part | **écrasé, club compris** | ligne ajoutée à part | ligne ajoutée à part |
| **H.** Dossard 2 en base ; deux lignes sans club ni dossard | composé figé, deux ajouts | la première publiée l'emporte | comme aujourd'hui | comme aujourd'hui |

Pourquoi la règle de l'issue écrase en B : à la première lecture, le dossard 5 n'est
pas en base et protège le relais composé. Cette lecture l'enregistre. À la suivante,
il ne protège plus rien, et la ligne de l'homonyme prend le relais composé.
Le défaut actuel est un doublon ; celui-là serait une perte de données.

Deux règles plus simples ont aussi été mesurées et écartées :

- ne compter que les lignes sans dossard : écrase dès la première lecture en B ;
- retrancher le nombre de lignes en base : le résultat dépend de l'ordre de
  publication et se trompe quand un dossard disparaît (cas D), comme l'issue l'annonce.

## Options

1. **Règle de l'issue seule.** La plus petite, à écarter : elle écrase en B, D, E et F.
2. **Règle gardée.** Corrige A, laisse B en l'état. Fait apparaître l'écrasement du
   cas E, aujourd'hui absent.
3. **Règle gardée et reprise du dossard (recommandée).** Corrige A et B, et supprime
   l'écrasement du cas E. Plus de code, et une décision à prendre (voir plus bas).

## Règles de l'option 3

**Ligne sans dossard** (`_left_to_its_club`). Quand une autre ligne du nom est
publiée sous le club du relais composé, la ligne ne le rejoint que si toutes ces
conditions sont vraies :

- elle est sans club (`is_clubless`). Un autre club reste une autre équipe (cas F) ;
- chaque ligne publiée sous le club du composé porte un dossard déjà en base ;
- elle est la seule ligne sans dossard publiée sous ce nom (cas H) ;
- aucun autre résultat sans dossard de ce nom n'est en base (cas B).

Sinon, comportement actuel : la ligne est laissée à part.

**Ligne avec dossard** (`add`, après `_held_by_entry`, avant la lecture de `_by_bib`).
Le relais composé prend le dossard de la ligne si :

- le dossard n'est pas en base et un seul relais composé porte ce nom d'équipe ;
- le club de la ligne est celui du relais composé, au sens de `_left_to_its_club` ;
- c'est la seule ligne sous ce club dont le dossard manque en base, et aucune ligne
  sans dossard n'est publiée sous ce club.

Le relais composé passe alors des index sans dossard à `_by_bib`, et la suite du
chemin existant met à jour ses valeurs sans toucher aux équipiers.

## Fichiers touchés

- `backend/app/services/import_persistence.py` :
  - `persist_steps` : construire les dossards publiés par nom, en parallèle de
    `namesake_clubs`. Ne pas changer la forme de `namesake_clubs`, lu à sept endroits ;
  - `_Persister.__init__` : recevoir cet index ;
  - `_index_course` : figer les dossards en base **avant** la lecture, saisies
    protégées (`_held`) comprises. `_by_bib` ne convient pas : il les exclut et grandit
    pendant l'import, au fil des tranches ;
  - `_left_to_its_club` et `add` : les deux règles.
- `backend/tests/test_services/test_import_manual_entries.py` : les tests.

Ni migration, ni changement d'API, ni front.

## Tests

À écrire rouges d'abord, chacun dans les deux ordres de publication et avec au moins
deux relectures (la perte de la règle 1 n'apparaît qu'à la seconde) :

- A : composé à jour, deux résultats en base, club conservé ;
- B, avec homonyme sans club puis d'un autre club : composé au dossard 5, à jour,
  équipiers inchangés, homonyme à part ;
- D, E, F et H : résultats du tableau ;
- dossard porté par une saisie validée : il compte comme déjà en base ;
- deux dossards neufs sous le nom et le club : aucun n'est pris.

Tests existants à garder verts : `test_a_composed_relay_is_left_to_the_line_of_its_club`,
`test_a_homonymous_team_does_not_overwrite_a_composed_club_relay`, et
`test_rereading_an_adult_race_does_not_query_each_row`, qui plafonne le nombre de
requêtes : réutiliser l'épreuve déjà résolue par `add`, ne rien relire par ligne.

## Risques

- **Reprise d'un dossard par erreur.** Si l'équipe composée disparaît de la source
  pendant qu'une nouvelle équipe du même nom et du même club arrive avec un dossard,
  le composé prend ses valeurs. Une ligne sans dossard a déjà cet effet aujourd'hui.
- **A et B à la fois.** Une ligne sans club et une ligne au dossard neuf sous le club :
  rien ne dit laquelle est celle du composé. L'option 3 suit le club.
- **Doublons déjà créés.** Le correctif ne les retire pas : avec un second résultat
  sans dossard en base, la règle laisse le composé en l'état. Leur nombre en
  production n'a pas été mesuré.

## Décisions pour Mathieu

1. **Reprise du dossard (option 3) ou règle gardée seule (option 2) ?** Recommandé :
   option 3. L'option 2 laisse le cas voisin ouvert et introduit l'écrasement du cas E.
2. **Exiger un temps inchangé pour reprendre un dossard ?** Recommandé : non. Cela
   écarterait la reprise par erreur, mais laisserait un doublon dès que la source
   corrige le temps en même temps, et rouvrirait alors le cas E.
3. **Doublons existants : les chercher en production ?** Recommandé : un comptage en
   lecture seule avant d'ouvrir une issue de nettoyage.

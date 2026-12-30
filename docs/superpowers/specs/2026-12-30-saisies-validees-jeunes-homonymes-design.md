# Saisies validées en manche jeunes, à côté d'homonymes : design (#2222)

**Recommandation : option 3.** Lire les lignes au sigle « TCN » sans dossard après les
autres, et ne rendre une saisie validée au flux normal que si la ligne jeune qui la nomme
porte son dossard et ne garde pas son nom. Environ 30 lignes dans deux fichiers, sans
migration. Restent ouverts le mauvais dossard (cas 3b), qui demande une décision produit,
et la ligne « Fém » d'un licencié (cas 4a ter).

« Libellé clair » : « Triathlon Club Nantais ». « Libellé ambigu » : « TCN », qui désigne
aussi d'autres clubs et ne suffit pas à garder le nom d'un jeune (#1206, #1906).

## Ce qui a été mesuré

Sonde jetable sur `persist_results`, SQLite de test, sur `d0396069`, de 2 à 5 lectures
par cas. Saisie validée à 0:59:00, lignes publiées à d'autres temps. « TCN » est déclaré
ambigu, comme en production : `test_import_manual_entries.py` ne le fait pas, et
l'anonymisation du cas 1 n'y apparaît donc jamais.

| Cas | Aujourd'hui | Option 3 |
| --- | --- | --- |
| **1.** Saisie sans club ; lignes « TCN » et libellé clair sans dossard, ordre inversé à chaque lecture | 2, 2, 3, 3 résultats ; **un de plus à chaque aller-retour**, sans limite observée (4 à la 5e lecture) ; un anonyme de plus à chaque fois | 2 résultats dès la première lecture, quel que soit l'ordre |
| **2.** Saisie d'un autre club ; ligne au libellé clair et ligne de cet autre club, sans dossard | la saisie prend le temps et le club de la ligne claire, **avec l'ancienne preuve** | la saisie garde son temps et devient anonyme (#1906) ; la ligne du club a son propre résultat |
| **3a.** Saisie d'un autre club, dossard 1, sans catégorie ; ligne « TCN » adulte, dossard 2 | la saisie reçoit la catégorie adulte, donc **un jeune d'un autre club reste nommé** | saisie anonyme, ligne « TCN » intacte |
| **3b.** Saisie au dossard 5, publiée au 6 ; un autre jeune publié au 5 | les deux lignes sont écartées, anomalie « dossard tenu » : 2 | inchangé |
| **4a.** Licencié ; ligne « nantes (44100) », même dossard ou sans dossard | temps écrasé, preuve conservée | temps gardé, seul le libellé suit la ligne |
| **4a bis.** Même saisie « Non licencié » ou d'un autre club, ligne sans club | nom et preuve perdus à la 1re lecture ; sans dossard, **un doublon à la 2e** | temps, nom et preuve gardés, un seul résultat |
| **4a ter.** Saisie sans club, ligne « Fém » au même dossard | temps écrasé, preuve conservée | **inchangé**, voir Risques |
| **4b.** Saisie d'un autre club au dossard 5 ; sa ligne sans dossard, puis une autre personne au 5 | l'autre personne prend le résultat **avec la preuve de la saisie** | saisie anonyme sans preuve, puis l'autre personne prend le dossard à la lecture suivante |

Le cas 1 est plus grave que l'issue ne le dit : le nombre de lignes ne se stabilise pas.

## Causes

1. **L'ordre de publication choisit la ligne de la saisie.** La saisie prend la première
   ligne du club ; l'autre met à jour le résultat voisin, dont le libellé alterne. Dès
   qu'il vaut « TCN » et que plus aucun résultat ne rattache la fiche au club,
   `anonymise_course` l'anonymise, et la lecture suivante l'ajoute de nouveau.
2. **`_release` retire toute protection.** Dans `_held_by_entry`, une ligne jeune qui
   nomme la saisie sans libellé du club la rend au flux normal, où n'importe quelle ligne
   peut l'écrire. Le but était l'anonymat, que `anonymise_course` assure déjà en fin
   d'import, sans cette étape. Cas 2, 4a et 4b.
3. **La catégorie publiée est recopiée sans comparer les clubs.** Cas 3a.

## Options

1. **Trier les lignes seulement.** Corrige le cas 1 (mesuré : 1 résultat à la première
   lecture, puis 2, stable). Laisse les cas 2, 3a et 4.
2. **Faire céder « TCN » au libellé clair dans l'appariement** (`_another_persons_line`),
   avec les règles B et C ci-dessous. Même effet que le tri sur le cas 1, avec une règle
   de plus dans une fonction déjà lue par quatre appelants, et la première lecture
   n'enregistre encore qu'une des deux lignes.
3. **Tri, et protection maintenue (recommandée).** Couvre les cas 1, 2, 3a, 4a, 4a bis et 4b.

Écarté sans prototype : mémoriser sur la saisie la ligne qui lui correspond. Il faudrait
une migration, et deux lignes de même nom sans dossard n'ont rien d'autre pour se
distinguer que leur club.

## Règles de l'option 3

**A. Ordre de lecture** (`persist_steps`). Tri stable des lignes : celles sans dossard au
libellé ambigu passent en dernier. Quand la saisie prend un libellé du club, `flush()`
aussitôt : la ligne « TCN » lue ensuite voit la fiche rattachée dès la première lecture.

**B. Protection** (`_held_by_entry`, branche jeune, ligne sans libellé du club). Dans
l'ordre :

- saisie déjà anonymisée, même dossard : rendue, comme aujourd'hui ;
- la ligne garderait seule son nom (licencié), et c'est le même dossard ou la seule ligne
  de ce nom : la saisie prend le libellé publié, vide compris, et rien d'autre ;
- même dossard sinon : rendue, comme aujourd'hui, et anonymisée avec les valeurs publiées ;
- aucun dossard commun : la saisie reste protégée. Son anonymat vient en fin d'import.

Compter les lignes du nom avec `_namesake_clubs`, pas `_namesakes`, qui compte les
dossards distincts et donne 1 pour deux lignes sans dossard. Le libellé vide doit être
écrit : garder « Non licencié » ferait anonymiser le licencié (cas 4a bis).

**C. Catégorie** (`_held_by_entry`, première boucle). Pas de recopie quand la ligne et la
saisie portent deux dossards différents et deux clubs différents (`is_other_club`).

## Fichiers touchés

- `backend/app/services/import_persistence.py` : `persist_steps`, `_held_by_entry`.
- `backend/app/services/youth_anonymity.py` : une méthode publique de `ClubYouth` qui dit
  si une ligne publiée garde tous ses noms (sur `_verdicts`), et `_written` rendue
  publique (un service n'importe pas de symbole privé d'un autre).
- `backend/tests/test_services/test_import_manual_entries.py` : les tests.

Ni migration, ni changement d'API, ni front.

## Tests

À écrire rouges d'abord, avec « TCN » déclaré ambigu (fixture `_tcn_is_ambiguous` de
`test_youth_anonymity.py`) et au moins trois lectures par cas :

- cas 1 : saisie sans club, « Non licencié », d'un autre club ; ordre alterné, quatre
  lectures ; nombre de résultats constant, aucun anonyme, temps et preuve gardés ;
- cas 2 : les deux ordres ; la ligne du club a son résultat, sans la preuve de la saisie ;
- cas 3a : saisie anonyme, ligne « TCN » nommée ;
- cas 4a : ville et vide ; avec et sans dossard ; saisie sans club, « Non licencié » et
  d'un autre club ;
- cas 4a bis : un seul résultat à chaque lecture ;
- cas 4b : aucun résultat ne porte le nom de l'un et la preuve de l'autre.

Le prototype de l'option 3 a laissé verts les 645 tests de `test_import_manual_entries`,
`test_youth_anonymity`, `test_import_club_homonyms`, `test_import_identity` et
`test_import_service`. La suite complète n'a pas été lancée dessus.

## Risques

- **Anonymat.** La règle B laisse nommé un licencié dont la ligne est nommée, jamais un
  autre : elle réutilise le verdict de la ligne publiée. Relire ce point en priorité.
- **Tri.** Seules les lignes sans dossard au libellé ambigu bougent, après les autres. La
  progression affichée compte des lignes, son total ne change pas.
- **Requêtes.** Le verdict de la règle B interroge la base, seulement pour une ligne qui
  nomme une saisie protégée. `test_rereading_an_adult_race_does_not_query_each_row` reste
  vert.
- **Un licencié publié « Non licencié » ou « Fém »** n'est pas couvert : le verdict de la
  ligne ne garde pas son nom. Mesuré : saisie « Non licencié » ou d'un autre club, nom et
  preuve perdus ; saisie sans club au même dossard, nom et preuve perdus sous « Non
  licencié », temps écrasé sous « Fém » (cas 4a ter). C'est le comportement actuel. Le
  corriger touche la règle d'anonymat de #1906 : à traiter à part.
- **Résultats déjà abîmés.** Le correctif ne retire ni les anonymes en trop ni les preuves
  passées à une autre personne. Leur nombre en production n'a pas été mesuré.

## Décisions pour Mathieu

1. **Cas 2 et 4b : l'anonymat passe avant la saisie ?** L'issue demande que la saisie garde
   ses valeurs, #1906 qu'un jeune d'un autre club soit anonyme. Recommandé : #1906 prime,
   le temps reste, le nom et la preuve disparaissent, comme aujourd'hui.
2. **Cas 3b : corriger le dossard d'une saisie validée ?** Recommandé : non. #2112 dit
   qu'aucune relecture ne réécrit une saisie validée, l'écart est déjà signalé dans la
   qualité de l'épreuve, et corriger le dossard à la main libère l'autre résultat à la
   lecture suivante. `test_a_wrong_typed_bib_taken_by_someone_else_adds_no_second_result`
   fige ce choix, adultes compris.
3. **Cas 3a sans dossard : étendre la règle C ?** Recommandé : pas ici.
   `test_an_adult_line_keeps_an_entry_typed_without_category_named` demande l'inverse
   quand ni la saisie ni la ligne n'a de dossard. Le changer laisserait anonymiser des
   adultes dont la saisie n'a pas de catégorie.
4. **Résultats déjà abîmés : les chercher en production ?** Recommandé : un comptage en
   lecture seule avant d'ouvrir une issue de nettoyage.

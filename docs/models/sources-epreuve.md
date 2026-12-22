# Sources d'une épreuve : détail

Renvoyé depuis `backend/app/models/AGENTS.md`.

- **Une source naît passive** (`is_active=False`) : une URL soumise pour une
  épreuve déjà connue ne prend pas la main, la première scrapée la garde. C'est
  vrai de `add`, la primitive ; `attach` (#283, le point d'entrée de l'import) la
  pose **active quand l'épreuve n'en a aucune** — même règle lue dans l'autre
  état, une épreuve sans source n'a personne à qui laisser la main. Rattacher en
  passive une épreuve sans active produirait une source orpheline : jamais
  scrapée (#282), jamais affichée (#279), à activer à la main faute d'alternative.
- **Pas d'`ondelete`**, comme partout : la cascade est portée par
  `Course.sources` (`delete-orphan`). Supprimer une épreuve emporte ses sources ;
  en absorber une (#287) suppose de repointer `source.course` **avant** le delete,
  comme `services/reclassify` le fait pour les participations.

### La table est la seule vérité (#279)

`Course.source_url` et `Course.provider` **ne sont plus des colonnes** : ce sont
deux `hybrid_property` qui lisent la source active **dans la collection déjà en
mémoire** (`_from_active_source`), sans requête ni `@expression` SQL.

**#306, tranché** : l'`@expression` (sous-requête scalaire corrélée) a été
**supprimée**, pas gardée. Ses quatre anciens consommateurs —
`get_latest_by_source_url`, `list_by_source_url`, `list_by_source_urls` et
`iter_all(provider=…)` — joignaient déjà `course_sources` depuis #281/#282,
plus rapide qu'une corrélée évaluée une fois par ligne de `courses`. #288
(détection de doublons) et #289 (rapprochement automatique), les deux
candidats que la question laissait ouverte, sont arrivés depuis sans en créer
de nouveau : `list_identities_with_counts` (#288) et
`course_reconciliation.find_reconcilable_course` (#289) lisent tous les deux
`CourseSource.provider`/`.url` directement, jamais `Course.provider` en
requête. Zéro appelant restant confirmé sur tout le dépôt (grep, pas
supposition) : la garder aurait contredit « pas d'indirection spéculative ».
**Un futur `filter(Course.provider == …)` lève désormais** — c'est l'effet
voulu, pas une régression : la bonne écriture est la jointure sur
`course_sources`, comme les quatre fonctions ci-dessus. La moitié **Python**,
elle, n'a jamais été en cause : `CourseBrief` et le rescrape la lisent sur
chaque épreuve, à l'instance — c'est la seule forme qui reste.

- **Aucun `@setter`, et c'est délibéré** : plus aucun appelant n'écrit ces deux
  champs. Ce n'est pas une convention à surveiller par grep — l'affectation lève.
  Le point d'écriture unique est `course_repository.get_or_create`, dont la
  **signature ne bouge pas** (les 14 scrapers et `services/mapping` appellent
  comme avant) : ses kwargs `source_url`/`provider` deviennent la source active
  de l'épreuve neuve, passée `is_active=True` **explicitement** puisque la
  colonne vaut `False` par défaut.
- **`selectinload(Course.sources)` sur tout chemin qui rend des entités et lit
  ces champs** — les trois recherches par URL, `iter_all` (`rescrape-db` les lit
  sur *chaque* épreuve) et `list_all` (le catalogue sérialise `CourseBrief`). Pas
  sur `_filtered`, que `count_all` partage et qui ne charge rien.
- **Jointure pour filtrer, `selectinload` pour charger** (#281, #282), et les deux
  sont nécessaires sur les mêmes requêtes : la jointure est filtrée sur la seule
  source active, elle ne peut donc pas peupler `course.sources` — un
  `contains_eager` y mettrait une collection tronquée à une ligne, et
  `list_for_course` (#284) rendrait une source unique sur une épreuve qui en a
  trois. Aucun `DISTINCT` n'est nécessaire : l'index partiel
  `UNIQUE(course_id) WHERE is_active` ne laisse au plus **une** ligne joignable
  par épreuve.

- **Un `provider` sans URL n'est plus représentable** : le provider est un champ
  de la **source**, et `CourseSource.url` est `NOT NULL`. `POST /participations`
  sans `source_url` donne donc une épreuve à provider vide. La décision ne date
  pas d'ici — la reprise de #278 n'avait donné aucune source aux épreuves à
  `source_url` vide. Portée mesurée sur la base de dev le 12/08/2026 : **0
  épreuve sur 95**. Épinglé par
  `test_course_derived_source.test_a_provider_without_a_url_is_not_representable`,
  à revérifier sur preview avant #293.
- **La remontée de `b3c4d5e6f7a8` rend les colonnes *et leur contenu***, relu
  depuis la source active. Les passives, elles, n'ont pas d'endroit dans l'ancien
  schéma : c'est la limite assumée, et la raison pour laquelle `course_sources`
  n'est **pas** supprimée par cette remontée.

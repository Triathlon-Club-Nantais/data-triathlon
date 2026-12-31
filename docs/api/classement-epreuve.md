# Classement d'une épreuve

Renvoyé depuis `backend/app/api/AGENTS.md`.

### Ce que la page épreuve a ajouté (#486)

Six champs et deux paramètres, tous **additifs**, tous à défaut neutre.

- **`category` sur `GET /courses/{id}`** filtre le classement en
  **égalité exacte**, et se cumule avec `club`, `q` et `scope`. L'exactitude
  n'est pas un détail d'implémentation : les valeurs viennent de `/summary`, qui les
  tire d'un `Counter` sur cette colonne — ce sont littéralement les chaînes stockées.
  Un `ilike` ferait « BLAIN TRIATHLON » ramasser « BLAIN TRIATHLON JEUNES », et le
  compteur de la carte cesserait de coïncider avec le total du classement, défaut que
  #485 vient de corriger.
  **Depuis #635, `club` n'est plus une égalité stricte sur la colonne** : la
  comparaison passe par la forme normalisée (`core.club.normalize_club`),
  élargie aux alias déclarés dans `club_aliases` — ou, pour le TCN, à
  `counter_scope.tcn_club_labels()`, resté un registre séparé (design
  `docs/superpowers/specs/2026-08-30-fusion-variantes-club-design.md`).
  Additif : un libellé sans alias déclaré retombe sur sa seule forme
  normalisée, donc rien de ce qui matchait avant #635 ne cesse de matcher
  (Principe IV). `category` reste en égalité exacte.
  **Depuis #1127, `club` suit aussi la clé large de « Top clubs »**
  (`core.club.broad_club_key`, #1110 : sans accents, casse ni ponctuation) :
  les graphies **de l'épreuve** qui la partagent sont ajoutées aux formes
  visées, sauf TCN et alias déclarés, que la synthèse range ailleurs. Le lien
  d'une ligne de la carte rend donc exactement son effectif. Additif, sans
  migration : la clé large se résout en verbatims, l'index
  `ix_participations_club_normalized` reste celui de `_normalize_sql`.
  **`club` n'est pas `scope=club`** : le second porte la
  sémantique TCN arbitrée par `core/club.py` (dépositaire unique, #76), le premier un
  club quelconque. Leur croisement peut être vide par construction, et c'est l'écran
  qui l'explique — pas l'API qui l'interdit. Une valeur inconnue rend une sélection
  vide, jamais un 404 : l'épreuve existe.
- **`clubs_total` sur `/summary`** compte les clubs **distincts**, dénominateur du
  « et N autres clubs ». Attention au faux ami : `categories_total`, son voisin, compte
  des **participants**. Les deux disent ce que la carte omet, dans deux unités
  différentes.
- **`split_gap_ratio` (par participation), `split_gap_median` et `split_gap_rows`
  (par synthèse)** publient l'écart entre le temps total et la somme des inters. Ce
  sont des **mesures, jamais des verdicts** : les seuils d'affichage vivent côté écran,
  ce qui permettra de les régler après re-sondage sans toucher au contrat. La règle
  elle-même vit dans `app/services/split_gap.py` et **nulle part ailleurs** — le front en a
  besoin par ligne, la synthèse pour la médiane, et deux implémentations divergeraient
  comme les trois listes du critère club de #76. Son **gabarit de segments dérive de
  `services/mapping.SPLIT_KEYS_BY_SPORT`**, la table qui pose les clés de `splits` : en
  tenir une copie, c'est garantir la divergence, et le premier jet de ce module l'a
  démontré — sa copie valait `bike/run` pour un bike-run là où le gabarit réel pose
  `segment1/bike/run`, d'où un tiers du parcours ignoré et un écart fabriqué. Le point de
  vérité des seuils est
  `docs/superpowers/specs/2026-08-25-ecart-inters-total-sondage.md`, rejouable par
  `scripts/sondage_ecart_inters.py`.

**Les recherches par nom d'athlète et par nom d'épreuve (#1050,
`course_repository.name_filter`) sont insensibles aux accents.** `ilike`
ignore la casse, jamais les accents, sur les **deux** moteurs — mesuré,
`lower('LEMÉE') LIKE '%lemee%'` vaut faux, y compris avec le listener Unicode de
`core/database.py`, qui rend `lemée` et non `lemee` (ce sont deux choses
distinctes, ne pas les confondre). D'où `core/text.deaccent`, enregistrée comme
fonction SQLite `unaccent` à la connexion, et l'extension `unaccent` côté
PostgreSQL (migration `d5e6f7a8b9c0`, sur le patron de celle de `pg_trgm`) :
même nom des deux côtés, donc une seule expression dans le repository. Pour
l'athlète, un mot d'au moins 3 caractères passe par `f_unaccent`, l'enveloppe
IMMUTABLE d'`unaccent` que sert l'index `ix_athletes_name_trgm` (#2268) ; les
mots plus courts et le nom d'épreuve gardent `unaccent`, sans index. **Deux implémentations, une seule testée** : la suite
tourne sur SQLite, le chemin PostgreSQL ne l'est par aucun test — et sa
**vérification en production reste à faire** (`quickstart.md` §10 de la feature,
reportée sciemment). Si `unaccent` n'est pas résoluble depuis le `search_path`
du rôle applicatif — les extensions vivant conventionnellement dans le schéma
`extensions` sur Supabase —, seule la **recherche par nom** tombera ; la
pagination, la synthèse et les six blocs n'en dépendent pas.
`/athletes?name=` partage désormais le même `name_filter`
(`repositories/athlete_repository.py`) que la recherche gardée, la liste des
participations et le classement d'épreuve : mot à mot, `nom` **ou** `prénom`
par mot, sans casse ni accents (#357). Les quatre sites d'appel ne peuvent
plus diverger — un seul helper, testé une fois.

Côté interface, l'état vit dans l'URL (`page`, `q`, `scope` — ce dernier via
`lib/scope.SCOPE_PARAM`), la pagination est en `<Link>` (ouvrables en nouvel
onglet, utilisables avant hydratation), et la recherche s'applique sur `Entrée`
**sans debounce**, patron de `ResultsFilters`. Tout changement de `q` ou de
`scope` remet à la page 1, sans quoi une recherche à trois résultats atterrit sur
une page vide.

Spec, plan et tâches : `specs/20260803-195212-course-pagination/`.

### Filtre par sexe et place par sexe (#1645)

`gender` sur `GET /courses/{id}` est **facultatif** ; absent, la réponse est
identique à avant (Principe IV). Il filtre sur `Athlete.gender` (lignes
validées comme lignes en attente) et toute autre valeur que `M` ou `F` rend
un 422 (`Literal`). Une ligne sans sexe connu n'apparaît sous aucun des deux.

La **population classée** est celle des finishers validés, non relais, à
`rank_overall` non nul, du sexe demandé (`_GENDER_RANKED`). Elle passe en tête,
chaque ligne portant `gender_place` : le `rank_gender` officiel si **toutes**
ses lignes en ont un, sans doublon et, sur un classement complet
(`quality.has_complete_ranking` : évalué, sans `rank_gap`), sans place au delà
de l'effectif du sexe (#1730, un sexe enregistré qui contredit le fournisseur) ;
sinon la position recalculée dans `_display_order` (`gender_place_official` dit
lequel). La règle vit dans `core.gender.gender_places`, partagée avec la fiche
challenge, dont la complétude se lit sur ses rangs scratch. Les autres lignes du sexe (relais, non
finishers, non classés) suivent dans l'ordre actuel, `gender_place` nul.
`participation_repository.gender_places` calcule les places sur l'épreuve
entière : ni `q`, ni `club`, ni la page ne les décalent. Les deux champs sont
nuls hors de ce filtre et sur les lignes en attente.
`gender` (#1646) est aussi facultatif sur `GET /stats`, `/club/summary`,
`/club/podiums` et `/participations`, avec le même 422 hors `M`/`F`. Il restreint
les agrégats au sexe demandé : `_stats_filters` et `club_podiums` par
`_gender_clause` (sous-requête sur `Athlete`, sans jointure), le roster et la
composition sur `Athlete.gender` qu'ils joignent déjà, `licensees` sur
`ClubMember.gender` (un licencié sans athlète lié reste compté). `/club/best-times`
(déjà un résultat par sexe) ne bouge pas. `gender` filtre aussi `GET /club/roster/rank/{id}` (rang parmi ce sexe). Sur `/stats`, le compte Athlètes suit le sexe du titulaire du résultat (`_gender_clause` sur `Participation.athlete_id`) : un relais mixte attribué à un sexe compte sous ce sexe, contrairement au roster qui crédite chaque équipier.
`gender` (#1647) est aussi facultatif sur `GET /challenges/{id}` : mêmes règles de place
(`status == finisher` et `rank_overall` non nul, officielle si toutes ont `rank_gender`),
calculées dans `challenge_service.detail`, et `unknown_gender_count` (nul hors filtre).
Design : `docs/superpowers/specs/2026-10-19-results-by-sex-design.md`.

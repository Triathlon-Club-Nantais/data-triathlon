# Courses et participations

Renvoyé depuis `backend/app/models/AGENTS.md`.

- **CourseSource** — `UNIQUE(course_id, url)`, **jamais** `UNIQUE(url)` (cf. plus bas).
- **Participation** — `UNIQUE(course_id, bib_number)` → plus de doublons à l'import.
  `counts_for_tcn` porte le verdict du club (#1206) ; un écouteur n'en pose que
  la condition du libellé, le reste vient de `tcn_count_repository`.
  `source_identity_key` retient la clé (`<nom>|<prénom>`, #907) de la ligne
  source qui a produit le résultat, indépendamment de sa fiche : l'import
  apparie par elle les lignes sans dossard, et ne change un résultat de fiche
  que si elle change, c'est-à-dire si le chronométreur a corrigé le nom (#896).
  Une fiche renommée, datée ou fusionnée par un admin garde donc ses résultats.
  `athlete_locked`, posé par `reassign_participation`, fige la fiche choisie :
  l'import ne met plus à jour que les valeurs. Un résultat saisi à la main n'a
  pas de clé source, celle de sa fiche en tient lieu.

  Deux limites assumées (revue de #894) : la **bascule de source** d'une
  épreuve (`delete_for_course` puis réimport) perd les compositions posées,
  les équipiers devenant orphelins ; et `credits()` est un `UNION ALL` avec un
  `NOT EXISTS` corrélé sur toute la table, recalculé par roster, composition,
  recherche et totaux — à mesurer (`EXPLAIN`) sur la base PostgreSQL si ces
  écrans ralentissent.

- **AbsorbedCourse** (#983) — l'identité publiée (URL, nom, date, type, relais)
  d'une épreuve supprimée par une fusion, et sa cible. Une ligne scrapée qui la
  porte est **ignorée** (`mapping.is_absorbed`, `_Persister.add`) : sans quoi le
  rescrape d'une URL partagée par des épreuves sœurs recréait l'absorbée, et la
  rediriger vers la cible y écrasait temps et rangs. Suit sa cible :
  `Course.absorbed` en `delete-orphan`, et une seconde fusion qui absorbe la
  cible la repointe (`absorbed_course_repository.repoint`, par la relation et
  avant le `delete`, comme `move_to`). `course_repository.delete_all` la vide
  avant `courses`.

  La même table retient, sous une URL préfixée `renamed:`, l'identité **publiée**
  d'une épreuve corrigée par un admin (#1898). `course_corrections.apply` la
  remplace par l'identité corrigée avant tout appariement : le rescrape met à
  jour la même épreuve. Elle survit à la purge du journal `course.update`, d'où
  elle est reprise pour les corrections antérieures. Une fusion de l'épreuve
  corrigée la transforme en identité absorbée.

- **`Course.format_label`** (#270) — précision libre du format quand il n'entre
  dans aucune taille normalisée (« Autre » du formulaire de saisie manuelle). Le
  format normalisé, lui, reste encodé **dans** `event_type` (`triathlon-m`) —
  cette colonne ne le duplique jamais, elle ne porte que ce que la taxonomie
  fermée ne peut pas exprimer.

- **splits** en **JSON** (remplace les colonnes figées swim/t1/bike/t2/run) →
  couvre tous les sports (duathlon course1/course2, swimrun…). Temps = strings.
  Les scrapers rangent les segments dans 5 slots positionnels triathlon
  (`swim/t1/bike/t2/run` de `ScrapedResult`) ; `services/mapping.build_splits`
  ré-étiquette ces slots selon `event_type` via le gabarit
  `SPLIT_KEYS_BY_SPORT` (ex. duathlon → `course1`/`course2`) et omet les slots
  **vides**. Elle écarte aussi, sur les deux chemins, tout segment qui n'est pas
  une durée strictement positive (`00:00:00`, durée négative, « FRA ») ou qui
  dépasse le total, et vide les splits d'une ligne dont tous les segments (au
  moins deux) valent le total (#971). Limite : « vide n'écrase pas », donc un
  rescrape ne nettoie pas une ligne dont **tous** les segments sont écartés. Un slot sans discipline lisible pour le sport n'est pas absent du
  gabarit pour autant : il porte une clé positionnelle (`segment1` en bike & run,
  `segment2` en swimrun). L'omettre du gabarit jetait sans bruit le temps qui s'y
  trouvait, le filtre du gabarit ne distinguant pas « pas de clé » de « pas de
  valeur ». *Limite levée pour les scrapers qui renseignent `segments`*
  (RaceResult) : la liste ordonnée de segments étiquetés prime sur les 5 slots
  et n'a pas de plafond côté code. **Ce déplafonnement n'est pas mesuré** : sur
  le panel RaceResult, le maximum observé est de 5 segments, et les swimruns
  sondés n'ont **aucune liste publiée portant une colonne de split** — ils
  sortent donc à 0 segment, non par troncature. Ne pas en déduire qu'un swimrun
  multi-legs « garde toutes ses étapes » : rien ne l'établit à ce jour. Panel et
  chiffres : `docs/superpowers/specs/2026-07-19-raceresult-api-sondage.md`. Les
  scrapers qui remplissent encore les 5 slots restent plafonnés à 5 segments.

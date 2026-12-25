# Modèle normalisé

## Où lire quoi

Ce fichier se charge dès qu'un fichier de `backend/app/models/` est lu : il ne porte que les
invariants, pièges et interdits. Le détail vit ailleurs, lu sur renvoi. Lire la
page de la ligne concernée **avant** de toucher à ce qu'elle nomme.

| Avant de toucher à | Lire |
| --- | --- |
| `IgnoredAthletePair`, `AthleteKnownClub`, `IgnoredIdentityCase`, `Challenge` | `docs/models/athletes-et-challenges.md` |
| `Participation` (clés d'import, splits, équipiers), `CourseSource`, `AbsorbedCourse`, `format_label` | `docs/models/courses-et-participations.md` |
| `course_sources`, `Course.source_url`/`provider` | `docs/models/sources-epreuve.md` |
| RBAC : `Organisation`, `Role`, `RolePermission`, `UserRole` | `docs/models/rbac.md` |
| Licenciés, adresses d'adhérents, rattachements, réclamations, objectifs, réglages de fiche, tests des jeunes | `docs/models/membres-et-comptes.md` |

- **Athlete** — `UNIQUE(last_name_key, first_name_key, homonym_rank)` (#907) :
  les deux clés sont écrites par l'écouteur `_store_identity_keys` à chaque
  insertion ou mise à jour ORM, jamais par l'appelant ; un `UPDATE` de masse
  sur `nom`/`prenom` les laisserait périmées. Rang 0 = fiche principale, la
  seule que l'import résout. Un rang ≥ 1 naît à l'import quand un dossard neuf
  tomberait sur une fiche qui porte déjà un autre dossard de la même épreuve
  individuelle (`athlete_repository.create_homonym`, rang suivant, #967) ; une clé vide (`?`, `-`) vaut NULL et ne désigne
  personne. `birth_date` n'entre pas dans l'identité (#900). La création par
  l'import est idempotente sous concurrence : `athlete_repository.create_batch`
  insère en `ON CONFLICT DO NOTHING` puis relit les identités qu'une autre
  transaction a créées (#981), et la résolution prend `FOR KEY SHARE` sur les
  fiches trouvées, qu'une fusion ne peut donc pas supprimer sous un import.
  `club` porte le club
  **actuel** : il suit la dernière épreuve **courue**, pas la dernière importée
  (#965). Un import ne le réécrit que si son épreuve est au moins aussi récente
  que la plus récente participation datée avec club déjà connue (validée, hors
  relais composé, #1153, et libellé sans club, #2164)
  (`athlete_repository.club_is_current`, même règle dans `resolve` et dans la
  résolution par lot d'`import_service`). Sauf correction humaine : `club_locked` (#439),
  posé par `admin_actions.update_athlete` quand le club écrit diffère de celui en
  base, dit à `athlete_repository.resolve` de ne plus le réécrire. Sans lui, une
  course d'il y a trois ans annonçant le club de l'époque ramènerait la
  correction à chaque réimport. Le club **de l'époque** d'un résultat, lui, vit
  sur `Participation.club` et ne bouge jamais.
  **Trois tables pointent vers `athletes.id` hors des résultats sans
  `ondelete`** : `volunteer_actions`, `season_validations` et
  `users.athlete_id` (la liaison des équipiers mise à part, ci-dessous ; les
  variantes et paires écartées, en cascade, plus bas). Une
  fiche sans résultat mais référencée par l'une d'elles n'est **pas
  orpheline** (`referenced_outside_results`, #901) : sans quoi PostgreSQL lève
  une `ForeignKeyViolation` que la base de dev, FK inertes, ne montre pas. La
  suite la voit : `db_session` pose `PRAGMA foreign_keys=ON` (#1950).
- **Fiche conservée sans résultat** (`kept_without_results`, #1970) : en plus des
  références ci-dessus, une variante, une demande de rattachement, un club
  confirmé ou un licencié rattaché la retiennent. Suppression d'épreuve, purges,
  fusion d'épreuves, balayage et nombres annoncés passent par ce seul prédicat.
  **Une paire jugée distincte ou un cas d'identité écarté ne suffit pas** : il
  part avec la fiche, au pire le doublon est proposé de nouveau à un humain. Une
  nouvelle table qui pointe vers `athletes.id` doit dire ici si elle retient la
  fiche. L'opposition supprime la fiche quoi qu'elle porte.
  **Conservée n'est pas publiée** : sans aucun résultat et retenue par ces seuls
  nouveaux motifs (variante, demande, club confirmé, licencié), la fiche est
  absente des lectures publiques (`pending_only`). Bénévolat, saison, compte et
  challenge la laissent visible (#562). Tant qu'elle n'a pas de résultat, l'import
  ne crée pas d'homonyme à côté d'elle ; un homonyme existant qui porte le club
  de la ligne reste visé.
- **AthleteAlias** (#908) — une graphie absorbée par une fusion admin,
  `UNIQUE(last_name_key, first_name_key)`, `athlete_id` en `ON DELETE CASCADE`.
  L'import la résout comme l'identité de sa fiche, après l'identité directe et
  avant le repli. Une fusion repointe les variantes de la fiche absorbée et y
  ajoute la sienne. **Une fusion déplace dix références** : `participations`,
  `participation_teammates`, `volunteer_actions`, `season_validations`
  (dédoublonnées par saison), `users.athlete_id`, `challenge_results`,
  `athlete_aliases`, `ignored_athlete_pairs`, `athlete_known_clubs` et
  `athlete_claims` (sans compter `club_members`, repointé aussi) ; une nouvelle table qui pointe vers `athletes.id`
  doit rejoindre `athlete_merge.merge_athletes`.

- **Les cinq seules tables en `ON DELETE CASCADE` vers `athletes.id`** sont
  `athlete_aliases`, `athlete_known_clubs`, `ignored_athlete_pairs`,
  `ignored_identity_cases` et `athlete_claims` (l'opposition supprime aussi
  celle-ci explicitement) : la suppression d'une fiche
  les emporte en PostgreSQL (une purge d'orphelins ne supprime qu'une fiche sans
  variante, demande ni club confirmé, cf. plus haut), mais
  **pas en SQLite de dev**, où `database.py` n'émet aucun
  `PRAGMA foreign_keys=ON` (la suite, elle, le pose, #1950).

- **Course** — `UNIQUE(name, event_date, event_type, is_relay)`
  (`uq_course_identity`) : le relais est un **heat distinct** du solo, sans quoi
  les deux fusionnaient dans la même ligne. Sous PostgreSQL, `NULLS NOT
  DISTINCT` (#1981) : deux dates vides désignent la même épreuve. SQLite n'a pas
  l'option. Quatre colonnes, pas trois — la
  vérité est dans `backend/app/models/course.py`. `source_url` et `provider`
  n'en font **plus** partie (#279) : deux `hybrid_property` lisant la source
  active, cf. plus bas. `source_url` reste la clé du cache TTL. Une identité
  corrigée par un admin reste retrouvée par celle que publie la source
  (`course_published_identities`, #1898,
  `docs/models/courses-et-participations.md`).

- **ParticipationTeammate** (#894) — les équipiers d'un relais attribué, table
  `participation_teammates`, PK `(participation_id, athlete_id)`, ordonnée par
  `position`. Le résultat reste **une** ligne `participations` : classement,
  compteurs de l'épreuve et podiums du club le comptent une fois, sans
  dédoublonnage. Invariants : liaison vide = résultat classique ; non vide =
  2 à 8 équipiers, dont `athlete_id` (le porteur, premier de la liste). Trois
  pièges :
  - **Toute lecture « par athlète » passe par la liaison** :
    `participation_repository.carried_by` (fiche, `exists_for_athlete_on_course`,
    comptes) et `athlete_repository.credits` (roster, rang, composition) ;
    `only_on_course` en réécrit la définition par épreuve, en `NOT EXISTS` sur
    les index `athlete_id`, plutôt que de joindre toute l'union (#1581). Un
    équipier n'est référencé que par la liaison : `delete_orphans_among` l'épargne explicitement. `carried_by` reste un seul
    `id IN (… UNION ALL …)` : un `OR` entre porteur et liaison fait parcourir
    toute la table `participations` à PostgreSQL (#1391). La palette ⌘K
    (`athlete_repository.search_by_relevance`) en reprend la forme, corrélée à
    chaque athlète trouvé, plutôt que de joindre `credits()`, que PostgreSQL
    matérialise en entier (#1392). Troisième lecteur sur cette forme :
    `club_member_repository.licensee_activity`, corrélée à chaque licencié
    (#1473).
    Les totaux (`stats_totals`) joignent la liaison en `LEFT JOIN` et comptent
    `coalesce(équipier, porteur)` (#1999).
  - **L'import ne touche jamais un relais attribué** : `_Persister` le met à
    jour en valeurs sans résoudre l'identité de l'équipe (avec dossard), et
    l'apparie par `team_name` normalisé (`import_fields.team_key`, sans dossard) — sinon le
    rescrape recréait la fiche d'équipe et défaisait l'attribution.
    `set_teammates` pose `team_name` depuis la fiche d'origine pour cela.
  - **Un podium de relais n'est pas un podium individuel** (spec FR-011) :
    exclu des podiums du roster et des tuiles de la fiche athlète, compté une
    fois pour le club.
  - **Tout `DELETE` de masse sur `participations` efface d'abord la liaison**
    (`participation_repository.delete_teammates`, et le filtre de
    `delete_for_course`) : son `ON DELETE CASCADE`
    est inerte en SQLite de dev (aucun `PRAGMA foreign_keys=ON`), et un id réutilisé
    hériterait d'équipiers fantômes. Même raison, le `RESTRICT` vers
    `athletes.id` n'est vérifiable qu'en PostgreSQL : aucun test ne le couvre.

- **AthleteOpposition** (#334) : l'empreinte (`core/identity.identity_hash`)
  du nom et du prénom normalisés d'une personne qui s'est opposée à la
  publication de ses résultats, ses dates et son auteur. **Aucun nom ni lien
  vers `athletes`** : la fiche disparaît à l'application. Les graphies connues de la
  personne (ses fiches et leurs `athlete_aliases`, #1905) gardent aussi leur
  empreinte dans `athlete_opposition_variants` (cascade sur l'opposition), lue
  avec la première par `opposition_repository`. Une variante ne garde que des clés
  accolées : tout filtre d'opposition compare `core/identity.identity_hashes`,
  jamais `identity_hash` seul. `_Persister` charge
  les empreintes une fois par import et rend anonyme (« Anonyme
  {épreuve}-d{dossard} », le « d » gardant deux dossards distincts sous
  `identity_key`) toute ligne qui correspond. La clé ignore la date de
  naissance, que les imports n'ont jamais, donc les homonymes sont couverts.
  **Un relais qui nomme la personne arrive anonyme en entier**, jamais découpé :
  son libellé (`team_name`, ligne brute, fiche d'équipe d'un découpage refusé)
  la nommerait, et un découpage refusé recréerait ce libellé en fiche.

- **IgnoredCourseDuplicate** (#754) — `UNIQUE(course_id_low, course_id_high)`,
  la paire normalisée (le plus petit id en premier). **Seule table à référencer
  `courses.id` sans cascade ORM ni `ondelete`** : contrairement à `CourseSource`
  (`Course.sources`, `delete-orphan`), rien sur `Course` ne la connaît.
  `course_repository.delete`/`.delete_all` appellent explicitement
  `ignored_course_duplicate_repository.delete_for_course`/`.delete_all` avant de
  supprimer une épreuve — un futur point de suppression de `Course` (nouveau
  chemin de fusion, purge…) doit faire de même, sous peine de
  `ForeignKeyViolation` en PostgreSQL, invisible en SQLite de dev (`database.py`
  n'émet aucun `PRAGMA foreign_keys=ON`).

- **`Participation.team_name`**, **`.evidence_url`**, **`.is_pending_validation`**
  (#270) — respectivement le nom d'équipe d'un résultat collectif, le lien de
  vérification saisi par le déclarant (jamais une `CourseSource` — un lien
  posé en source active scraperait la page collée par un membre avec
  `provider="manuel"`), et l'état de validation d'un résultat déclaré.
  `is_pending_validation` est une **dimension distincte** de `status` : un
  abandon déclaré reste un abandon une fois validé. Exclusion des agrégats
  publics : `app/core/validation.py` (`validated_clause`, sur le
  patron de `club.py`/`discipline.py`), appliquée à 9 fonctions réparties sur
  cinq repositories (`participation_repository.py` : liste, classement,
  synthèse, saisons distinctes ; `event_listing_repository.py` : épreuves ;
  `club_stats_repository.py` : stats ; `course_repository.py` :
  catalogue en portée club ; `athlete_repository.py` : activité par saison,
  recherche de la palette ⌘K — détail dans `docs/api/resultats-en-attente.md`) et
  levée par `list_for_athlete(include_pending=True)` pour un bénévole seul,
  qui doit voir une participation pendante (FR-019, #1519) ; la page épreuve
  la lit à part (#1273).
  Cette lecture passe par l'index partiel `ix_participations_awaiting_validation`
  (#1390) : ses deux prédicats (`postgresql_where`, `sqlite_where`) recopient le
  rendu SQL d'`awaiting_validation_clause` sur chaque moteur. Changer la clause
  sans eux fait retomber chaque page épreuve sur un parcours complet de la table.
  **Piège mesuré** : `server_default="false"` (chaîne) sur SQLite se relit
  `True` via l'ORM — une chaîne non vide est vraie en Python. `is_relay`
  ci-dessous en porte le même défaut, non corrigé (hors périmètre de #270) ;
  `is_pending_validation` utilise `server_default=false()` (l'expression
  SQLAlchemy, pas la chaîne), qui rend `DEFAULT 0` et relit correctement.

## Sources d'une épreuve (#278) — une table, deux contraintes

`course_sources` (`id`, `course_id`, `url`, `provider`, `is_active`,
`created_at`, `created_by_user_id`, `last_scraped_at`) donne à une épreuve **N
sources dont une seule active**. Les participations restent portées par la
`Course`, jamais par la source : le classement affiché ne mélange pas deux
chronométreurs.

- **`UNIQUE(course_id, url)`, et surtout pas `UNIQUE(url)`.** Une URL porte
  légitimement N épreuves — heats Klikego, multi-catégories Wiclax, multi-listes
  RaceResult, multi-épreuves Chronoplace, cf.
  `course_repository.list_by_source_url`. Ce n'est pas une hypothèse : sur la base
  de dev, **5 URLs portent plusieurs épreuves, la plus chargée en porte 13** — un
  unique global aurait fait échouer la migration de reprise elle-même.
- **`Index` partiel unique `UNIQUE(course_id) WHERE is_active`** : l'unicité de la
  source active est tenue par la **base**, pas par une lecture préalable que deux
  exploitants simultanés franchiraient tous deux. Il porte `sqlite_where=` **et**
  `postgresql_where=` — même piège qu'`uq_role_global_slug` : n'en donner qu'un
  produit un index *complet* sur l'autre moteur, et la deuxième source d'une
  épreuve devient irreprésentable.

- **Filtrer sur `is_active` est une règle, pas une optimisation** : une source
  passive n'alimente aucun affichage, ne porte pas de cache TTL (#281) et n'est
  jamais scrapée (#282). Une requête qui l'oublie rend le classement d'un autre
  chronométreur sous l'URL qu'on vient de coller.

## `Course.is_reliable`

**`Course.is_reliable` est une `hybrid_property`**, plus une colonne :
`coalesce(reliability_override, is_reliable_computed)`, avec son `@expression`
— sans lui elle serait illisible dans un `WHERE`. `is_reliable_computed` est
écrite par l'import à chaque passage, `reliability_override` par le porteur de
`quality:override`. Les deux chemins d'écriture **ne se croisent pas**, et c'est
la forme qui l'assure, pas une garde. Lever l'avis humain (`NULL`) fait
réapparaître le **dernier** verdict calculé, pas celui qui valait au moment de la
décision. Le contrat public ne bouge pas : `from_attributes=True` lit une
propriété comme une colonne.

## Liste d'autorisation (#170) — une table, trois invariants

`allowed_emails` (`id`, `email` **UNIQUE**, `created_at`, `created_by_user_id`,
`role_id`) dit qui a le droit d'ouvrir une session. Elle remplace `AUTH_ALLOWED_EMAILS`,
dont la lecture par un `Settings` en `lru_cache` faisait de l'ajout d'un
contributeur un redéploiement.

- **L'adresse est rangée normalisée** — minuscules, espaces retirés — par
  `allowed_email_repository`, seul point de passage de la table. C'est ce qui
  rend le `UNIQUE` suffisant et évite un index fonctionnel `lower(email)` côté
  PostgreSQL.
- **Elle autorise, elle n'identifie pas.** Aucune colonne ne désigne le
  titulaire et aucune ne le désignera : une identité externe inconnue crée
  **toujours** un nouvel utilisateur (#114, FR-003), et apparier sur l'adresse
  rouvrirait la prise de contrôle par pré-inscription. `created_by_user_id` nomme
  celui qui **accorde**, jamais celui qui reçoit — d'où le champ d'API
  `created_by_name`, un nom d'affichage et non un identifiant. **`role_id` ne
  fait pas exception, et il a fallu une correction pour que ce soit vrai** :
  laissé posé après usage, il armait *chaque* identité suivante portant
  l'adresse — l'appariement par adresse, sur le chemin qui accorde du pouvoir.
  Il est **consommé** à l'application (`provisioning`), donc il ne dit jamais
  « cette adresse est administratrice », seulement « le prochain compte à naître
  ici commencera avec ceci ».
- **Elle n'est pas rattachée à une organisation.** Elle répond « cette adresse
  peut-elle ouvrir une session ? », pas « dans quel club ? » — c'est le rôle qui
  porte l'organisation. Une liste par club supposerait de savoir à quel club
  rattacher quelqu'un *avant* qu'il existe.

**Pas d'`ondelete`**, comme les trois tables de #114 : supprimer l'utilisateur
qui a inscrit une adresse ne doit jamais retirer l'adresse — ce serait une
révocation d'accès par effet de bord.

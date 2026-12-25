# Membres et données possédées par un compte

Renvoyé depuis `backend/app/models/AGENTS.md`.

## Licenciés du club par saison (#1202)

`club_members` (`id`, `season`, `licence_id`, `nom`, `prenom`, `gender`,
`last_name_key`, `first_name_key`, `athlete_id`, `link_status`, `source`,
`created_at`) liste les licenciés du club, lus sur la page FFTri ou importés d'un
fichier. Seul point de passage : `club_member_repository`.

- **`season` suit `core/season`** (année de début) : la licence FFTri « 2027 »,
  publiée dès septembre 2026, couvre la saison 2026. La page FFTri ne donne
  plus l'année (#1347) : la synchro écrit dans `current_season()`. Début
  septembre, si la FFTri publie encore l'ancienne liste, la nouvelle saison la
  reçoit jusqu'aux renouvellements, et chaque synchro la remplace.
- **Deux unicités.** `(season, licence_id)` ; et, pour les lignes sans numéro
  (fichier) non rattachées ou ambiguës, `(season, last_name_key, first_name_key)`
  par un index partiel. Une ligne rattachée sans numéro est identifiée par sa
  fiche, hors de l'index (le service d'import dédoublonne). Deux homonymes avec
  numéros distincts coexistent.
- **`link_status`** : `auto` et `manual` (rattaché, `LINKED`), `unlinked`,
  `ambiguous` (plusieurs fiches pour la clé, un humain tranche). `source` :
  `fftri` ou `file`.
- **`athlete_id` est en `SET NULL`**, donc une fusion de fiches doit appeler
  `club_member_repository.repoint` avant de supprimer la fiche absorbée.
- **Conservation.** Les saisons plus anciennes que `current_season() - 1`
  passent par `purge_before` : lignes non rattachées supprimées ; lignes
  rattachées réduites à `(season, athlete_id, link_status, source)` (une seule par
  fiche et saison ; celles dont la fiche a disparu sont supprimées), numéro de
  licence effacé, nom et prénom remplacés par ceux de la fiche. Les résultats
  passés continuent ainsi de compter sans second exemplaire de la donnée.

## Adresses d'adhérents par saison (#1334)

`member_emails` (`id`, `email`, `season`, `source`, `created_at`) liste les
adresses qui reconnaissent un adhérent, importées de l'export AssoConnect
(`import`) ou ajoutées à la main (`manual`). Seul point de passage :
`member_email_repository`, qui range l'adresse normalisée (`core.email.normalize_email`).

- **`UNIQUE(email, season)`** : une adresse au plus une fois par saison ; sert
  aussi d'index à la recherche du statut adhérent.
- **Aucune clé étrangère** : la liste ne connaît ni `users` ni `club_members`, et
  ne porte aucune autre donnée de l'export (minimisation).
- **Distincte d'`allowed_emails`** : autre source, autre cycle de vie, autre
  conservation (saison en cours et précédente, `purge_before`). Détail :
  `docs/auth/membres.md`.

## Demandes de rattachement à une fiche (#1325)

`athlete_claims` (`id`, `user_id` **UNIQUE**, `athlete_id`, `status`,
`created_at`, `decided_at`) : la demande d'un compte de rattacher sa fiche,
`pending` ou `rejected`. Seul point de passage : `athlete_claim_repository`.

- **Une au plus par compte** : une nouvelle demande remplace la précédente.
- **Validée, elle disparaît** : le rattachement vit sur `users.athlete_id`,
  l'historique est le journal d'administration (`athlete_claim.approve`,
  `athlete_claim.reject`).
- **Possédée par le compte** (cascade ORM `User.athlete_claim`, table de
  `user_repository._OWNED_TABLES`) : elle part avec lui et ne bloque jamais sa
  suppression. **Suit sa fiche** : `ON DELETE CASCADE`, report à la fusion.

## Objectifs de saison (#1373)

`season_goals` (`id`, `user_id`, `season`, `kind`, `event_type`, `target`,
`course_id`, `race_name`, `race_date`, `calendar_race_id`, `major`,
`created_at`) : un objectif
privé du compte rattaché. `kind` vaut `time` (secondes, format requis), `count`
(nombre d'épreuves, format facultatif) ou `race` (épreuve cible, `target`
facultatif donc nullable). Une épreuve cible est connue (`course_id`, FK
`ON DELETE SET NULL`) ou saisie libre (`race_name`, `race_date`, recopiés, donc
l'objectif survit à la suppression de l'épreuve). Prise dans le calendrier
(#2036), elle garde aussi `calendar_race_id`, identifiant opaque effacé dès que
`course_id` est fourni. Le `SET NULL` est inerte en
SQLite : `course_repository.delete`/`.delete_all` mettent `course_id` à NULL
explicitement. `major` : un seul par compte et par saison. Seul point de
passage : `season_goal_repository`, toujours par compte. **Possédé** (cascade
ORM `User.season_goals`, `_OWNED_TABLES`). La progression se calcule à la
lecture (`participation_repository.athlete_season_times`, `athlete_season_count`
et, pour `race`, `athlete_race_results`), jamais stockée. Une épreuve cible sans
temps visé se clôt sur toute arrivée validée, relais compris (#1893) ; avec un
temps visé, un relais, une épreuve non fiable ou classée au nombre de tours n'est pas jugé et `not_judged` dit
pourquoi.

## Réglages de fiche publique (#1692)

`public_page_settings` (`user_id` PK et FK, `hide_best_times`,
`hide_progression`, `hide_comparison`, `links` JSON, `pinned_participation_id`,
`updated_at`) : une ligne par compte rattaché, créée au premier enregistrement ;
sans ligne, rien n'est masqué. **Possédé** (cascade ORM
`User.public_page_settings`, `_OWNED_TABLES`). `pinned_participation_id` est une
FK `ON DELETE SET NULL`, inerte en SQLite : la lecture revérifie que le résultat
épinglé appartient encore à la fiche. `season_goals.public` (faux par défaut)
marque l'objectif montré sur la fiche.

## Réclamations de résultat (#1637)

`result_claims` (`id`, `user_id`, `participation_id`, `status`, `created_at`,
`decided_at`), `UNIQUE(user_id, participation_id)` : un compte rattaché réclame
un résultat rangé sur une autre fiche. Seul point de passage :
`result_claim_repository`. **Possédée** par le compte (`User.result_claims`,
`_OWNED_TABLES`), **suit son résultat** (`ON DELETE CASCADE` ; la file joint
`participations` pour ignorer une ligne orpheline en SQLite). Validée, elle
disparaît : le déplacement passe par `admin_actions.reassign_participation`
(résultat figé, fiche vidée purgée, journal `participation.reassign` et
`result_claim.approve`). Un relais (`Participation.counts_as_relay`) se réclame
aussi (#1739) : sans composition, `set_teammates` pose l'équipe porteur puis
membre, rien n'est purgé ; seul un porteur **sans prénom**, étiquette d'équipe,
est remplacé par le membre (nom d'équipe posé s'il manque). Avec une
composition, la validation y ajoute le membre en dernier par `set_teammates`
(409 s'il a déjà un résultat sur l'épreuve, au plus 8 équipiers) ; s'il y figure
déjà, la réclamation se clôt seule. Le journal porte `mode`
(`joined_with_carrier`, `replaced_team_label`, `joined_team`, `team_completed`), le couple `carrier.nom`/`carrier.prenom` et l'ancien
`team_name`, que l'opposition efface. Un résultat en attente ou refusé répond
comme un id inconnu (404) ; un porteur `Anonyme …` ne se réclame pas.

## Tests chronométrés d'un jeune (#1365)

`profile_measurements` (`id`, `profile_id`, `measured_on`, `event`, `duration_tenths`, `training_session_id`, `created_by_user_id`, `created_at`) : un test daté d'un profil, épreuve libre, durée en dixièmes de seconde. Seul point de passage : `profile_repository`. **Possédé** par le profil (cascade ORM `PersonalProfile.measurements`, la purge de rétention l'emporte). `training_session_id` est un repère facultatif sans `ondelete` : `training_session_repository.delete_training_session` le remet à NULL.

# Identité d'athlète et challenges

Renvoyé depuis `backend/app/models/AGENTS.md`.

- **IgnoredAthletePair** (#908) — une paire de fiches qu'un admin a déclarées
  deux personnes depuis la revue d'identité, `UNIQUE(athlete_id_low,
  athlete_id_high)` (paire normalisée), les deux ids en `ON DELETE CASCADE`. La
  revue ne la propose plus, la reprise (`reconcile-athletes`) ne la fusionne
  jamais. **Le jugement suit la personne** : une fusion le reporte sur la fiche
  conservée (`ignored_athlete_pair_repository.repoint`), et la reprise l'étend
  à tout ce qu'une fiche aura absorbé dans son plan. Sans ce report, la cascade
  effaçait la paire avec la fiche absorbée et rouvrait le cas.
- **AthleteKnownClub** (#1209) : un club qu'un admin a confirmé pour une fiche
  (`club_key` canonique), `UNIQUE(athlete_id, club_key)`, `athlete_id` en
  `ON DELETE CASCADE`. Lu par la revue `multi_club` et par l'import. Une paire
  posée par l'import n'a pas d'auteur : `ignored_athlete_pairs.ignored_by_user_id`
  est nullable.
- **IgnoredIdentityCase** (#1252) : un cas de revue à une seule fiche
  (`same_course_bibs`) qu'un admin a écarté, `UNIQUE(athlete_id, reason)`,
  `athlete_id` en `ON DELETE CASCADE`. `fingerprint` retient les épreuves en
  conflit jugées : une épreuve de plus rouvre le cas. Une fusion **ne le
  reporte pas**, elle l'efface (`athlete_merge`) : la fiche conservée réunit
  d'autres épreuves que celles jugées.

- **Challenge** (#1008) — un classement qui cumule les résultats d'un athlète
  sur plusieurs épreuves du même jour (Klikego « START CHALLENGE (XS - M - L) »).
  Trois tables : `challenges` (`UNIQUE(name, event_date)`), `challenge_courses`
  (les N épreuves liées, cascade des deux côtés) et `challenge_results`
  (`UNIQUE(challenge_id, bib_number)`, `athlete_id` en `RESTRICT`). **Une ligne
  Challenge n'est pas une `Participation`** : elle n'entre dans aucun compteur,
  `federal_only`, validation de saison, stat ni classement, par construction.
  Elle ne crée jamais de fiche : l'import l'apparie aux athlètes déjà présents
  sur les épreuves du même jour, et écarte une ligne sans appariement unique
  (une personne opposée, déjà anonymisée, ne revient donc pas par là). Elle
  désigne pourtant la fiche : `referenced_outside_results` la compte, la
  fusion la déplace, l'opposition l'anonymise, les purges totales la vident.
  Design : `docs/superpowers/specs/2026-10-02-challenge-rankings-design.md`.

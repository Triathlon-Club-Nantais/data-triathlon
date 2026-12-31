# Résultats en attente de validation

Renvoyé depuis `backend/app/api/AGENTS.md`.

| Fonction | Fichier | Alimente |
| --- | --- | --- |
| `_apply_filters` | `participation_repository.py` | `list_participations`, et via `_grouped_events_query` (`event_listing_repository.py`) : `events_with_counts`/`events_page` |
| `stats_totals`/`stats_by_type`/`stats_by_month_rows`/`stats_recent_rows`/`stats_rank_rows` | `club_stats_repository.py` | tableau de bord et page club via `stats_service.get_stats` — dont `rank_counters` (#376), calculé côté service ; remplacent `for_stats`, supprimée (#580). La liste de podiums de `/club`, elle, vient de `club_podiums` (#581) |
| `list_page_for_course` | `participation_repository.py` | classement paginé d'une épreuve |
| `summary_rows_for_course` | `participation_repository.py` | synthèse d'épreuve |
| `list_ranking_for_course` | `participation_repository.py` | `stats` de `GET /participations/{id}` (#938) ; une participation en attente n'en reçoit pas, `stats` vaut `null` (#1281) |
| `finishers_count_by_group` | `participation_repository.py` | `course_finishers` de la fiche athlète |
| `distinct_seasons` | `participation_repository.py` | `stats_service.list_seasons` → sélecteur de saisons ; lit `participation_count`/`tcn_count` de `courses`, qui l'appliquent (#2265) |
| `_filtered` (branche `club_only`) | `course_repository.py` | `GET /courses?scope=club` et `GET /courses/count?scope=club` |
| `list_with_season_participation_count` | `athlete_repository.py` | `GET /athletes/season-activity` — page coureurs (#274, #382) |
| `search_by_relevance` | `athlete_repository.py` | `GET /athletes/search` — `participation_count` de la palette ⌘K (#484) |
| `club_roster`/`club_rank` (même requête, partagée par `_club_roster_query`) | `athlete_repository.py` | `GET /club/summary` → roster (#581) ; `GET /club/roster/rank/{id}` → rang exact hors aperçu (#641) |
| `club_composition` | `athlete_repository.py` | `GET /club/summary` → composition genre/catégorie (#642) |
| `licensee_activity` | `club_member_repository.py` | `GET /club/summary` → `licensees` : licenciés de la saison en cours (`core/season`, bascule au 1er septembre) et ceux qui ont couru, relais compris (#1441, additif, `null` sans licencié) |
| `club_podiums` | `club_stats_repository.py` | `GET /club/summary` → podiums et podiums par discipline (#581, #642) ; sous `?podiums=preview`, 6 par mode plus `podiums_totals` (ajout de #1354, défaut inchangé) ; `GET /club/podiums` → liste complète, chargée au dépliage |
| `club_best_time_rows` | `club_stats_repository.py` | `GET /club/best-times?season=` (#1588, additif) : meilleur temps du club par format calibré (`-xs` à `-xl`) et par genre, mêmes exclusions que `best-times.ts` (relais, épreuve non fiable, non classé, classée au nombre de tours), le plus rapide choisi par `club_service.get_club_best_times` (`total_time` est une chaîne) ; `season` absent, toutes saisons ; `segment=swim\|bike\|run` (#1960) classe sur un segment, triathlons seuls, hors lignes dont les segments ne retombent pas sur le total et hors épreuves raccourcies |
| `club_podiums`, `stats_*`, `licensee_activity`, `age_signals` | `season_report.py` | `GET /club/season-report` (#1954) : bilan de saison ; `age_signals` ne lit que les identifiants de podiums déjà validés ; `licensee_activity` y suit `federal_only` |
| `club_outing_rank_rows` | `club_stats_repository.py` | rang des membres du club sur une sortie (#1699) |
| `club_split_rows` | `club_stats_repository.py` | médiane des splits du club par format (#1699) |
| `teammate_rows` | `club_stats_repository.py` | `GET /auth/me/teammates` : coéquipiers de course les plus fréquents (#1701) |
| `search_team_results` | `participation_repository.py` | `GET /auth/me/team-results` : relais à rejoindre, trouvés par nom d'équipe (#1773) |
| `course_split_gap_rows` | `club_stats_repository.py` | population de la médiane d'écart de splits d'une épreuve (#1699) : validée **sans clause de club, à dessein** (club ou non) |

**`search_by_relevance` compte par une sous-requête corrélée**, pas par une
jointure : un athlète à zéro résultat validé reste trouvable (#562), et
PostgreSQL ne lit que les participations des athlètes trouvés par le nom, par
les index `athlete_id` (#1392). Joindre `credits()` lui faisait matérialiser
toute la table à chaque frappe. `validated_clause` vit dans cette sous-requête.

`list_for_athlete` la pose par défaut ; `include_pending=True`, passé pour un
bénévole seul (#1519), rend la surface voulue par FR-019.

**Délibérément absente** de cinq autres fonctions de `participation_repository.py` :
`list_for_course` (chemin d'import, pas d'affichage : les statistiques détaillées
lisent `list_ranking_for_course`, #938),
`count_for_athlete` (purge des fiches orphelines, #117),
`count_for_course`/`delete_for_course` (gestes d'administration),
et `count_bibs_absent_from` (aperçu de fusion, #286). Verrouillé par un test **comportemental** (une
participation pendante + une validée, assertion par fonction publique) dans
`tests/test_repositories/test_pending_exclusion.py` — pas par lecture AST :
`_apply_filters` est un helper partagé par trois fonctions publiques, qu'un
lecteur d'appels statique attribuerait mal, et la règle traverse trois
fichiers différents.

**Affichées aux bénévoles, jamais comptées (#1273, #1519).** L'exclusion vaut
pour les **comptes** ; l'affichage, réservé aux bénévoles depuis #1519, a deux
surfaces de plus que la fiche d'athlète, toutes deux sous
`core/validation.awaiting_validation_clause` (en attente **et** non refusé) :

- `GET /courses/{id}` rend `pending_participations` (vide pour le public), lu par
  `participation_repository.list_pending_for_course` : mêmes filtres que le
  classement (`_course_rows`), triés par nom, hors de `participations` et de
  `total`, rendus en entier à chaque page. L'écran les place en fin de
  dernière page, sans rang ni écart.
- `events_page` (`GET /courses/events`) liste aussi, sous `include_pending`
  (un bénévole), une épreuve qui n'a que des résultats en attente, avec
  `pending_count` (`0` pour le public). Ses comptes passent en
  `SUM(CASE validated_clause)` sur le chemin groupé ; le chemin rapide (#623)
  lit `pending_count` en sous-requête corrélée à l'épreuve, sans jointure.
  `total_events` compte les épreuves listées. `events_with_counts` (carte,
  stats) n'est pas touchée.
- `GET /participations/{id}` d'une ligne en attente ou refusée rend
  `stats: null` (#1281), comme pour un relais ou une course non éligible :
  aucun rang par étape, aucune comparaison, aucune simulation. Le champ
  existait déjà nullable, le contrat ne change pas de forme. Les champs bruts
  (`rank_overall`…) restent servis tels que déclarés ; l'écran ne les affiche
  pas.
- `stats.medians` (#1362) est un bloc additif : la comparaison à la médiane
  de tous les classés (`median`) et de la catégorie de l'athlète
  (`category_median`), hors relais, chaque clé omise sous
  `split_gap.MIN_EVALUATED_ROWS` valeurs. Pas de ligne dans `comparison` :
  `ComparisonRow.rank` est requis, une médiane n'a pas de rang.

Une ligne refusée n'apparaît nulle part, une ligne jeune non plus
(`core.youth.is_youth`, #881, appliquée en Python à la file d'attente par
`_youth_pending_ids` puis exclue en SQL). La liste d'une épreuve est plafonnée
à `PENDING_ROWS_CAP` (50) : `POST /participations` n'est gardé que par le mot
de passe du site. Preuve : un test par compte, avant et
après l'ajout d'une ligne en attente, dans
`tests/test_api/test_course_pending_rows.py`. Spec :
`specs/20261009-162149-pending-results-on-course/`.

**Le dossard.** Renvoyer la même saisie rendait `409` si elle avait été
gardée, `201` sinon. `scrape_service.save_public_entry` ne rend plus `409`
que pour un dossard pris par un résultat **publié** ; pris par une saisie en
attente ou refusée, la seconde saisie reçoit la réponse d'une saisie acceptée
et rien n'est gardé, comme pour une identité opposée. Deux saisies simultanées
franchissent la lecture du dossard : l'insertion passe sous point de reprise
(`participation_repository.create_unless_bib_taken`), et la seconde reçoit le
même `201` au lieu d'un `500` que n'aurait pas une personne opposée. Coût assumé : une
seconde saisie qui heurte par erreur le dossard d'une saisie en attente est
perdue sans message.

**Une fiche ou une épreuve que seules des saisies en attente font exister
est masquée au public (#1615).** Sans quoi la fiche et l'épreuve neuves d'une
saisie gardée trahissaient celle, annulée, d'une personne opposée. Masquée :
elle n'a que des résultats en attente ou refusés (porteuse ou équipière de
relais pour une fiche), aucun validé, et, pour une fiche, aucune autre
référence (`referenced_outside_results` : compte lié, bénévolat validé,
validation de saison, challenge ; un bénévolat en attente, que n'importe qui
déclare, ne compte pas). Une ligne sans aucun résultat reste visible (#562), sauf
une fiche que seuls une variante, une demande de rattachement, un club confirmé
ou un licencié rattaché retiennent (#1970). Le
public reçoit alors le 404 d'un identifiant inconnu sur `GET /athletes/{id}`,
son CSV, `GET /courses/{id}`, `/summary`, `/sources`, la demande de
rattachement (`POST /auth/me/athlete-claim`, dont la réponse nomme la fiche)
et la déclaration de bénévolat (`POST /volunteer-actions`) ; une saisie en
attente répond aussi `404` à la réclamation de résultat
(`POST /auth/me/result-claims`, #1637), comme un identifiant inconnu,
et ne la trouve ni dans `GET /athletes`, `GET /athletes/search`,
`GET /courses` ni `GET /courses/count`. Un bénévole (`is_volunteer`) la voit
partout comme avant. Le prédicat est `core/validation.pending_only_clause`,
lié à chaque entité par `athlete_repository.pending_only` et
`course_repository.pending_only`, et appliqué par l'argument `hide_pending_only`
de `search`, `search_by_relevance`, `list_all`, `count_all`, `athlete_or_404`
et `course_or_404`, sans défaut : chaque appelant tranche (le public `True`,
l'administration `False`). Le 404 masqué tient en une requête, comme celui
d'un identifiant inconnu. Chaque chemin vers les résultats est son propre
`EXISTS` : imbriqué, celui des équipiers ne se corrélait plus à la fiche.
Preuve : `tests/test_api/test_private_pending_entries.py`.

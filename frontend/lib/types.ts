import type { Gender } from "@/lib/scope";
// Miroir des schémas Pydantic backend. Source de vérité : app/schemas/*.py.

export interface AthleteBrief {
  id: number;
  nom: string;
  prenom: string;
  gender: string;
  club: string | null;
}

// Miroir de AthleteSeasonActivity backend (#274, #709) — athlète + ses
// compteurs d'épreuves sur la saison filtrée. Pas de `club` : la route qui
// l'expose est déjà scopée club côté appelant. `participation_count` reste
// égal à `club_affiliated_count` (compat, additif seulement). `quota_met`
// (#1542) : barème de `season_quota`, `null` hors saison unique.
export interface AthleteSeasonActivity {
  id: number;
  nom: string;
  prenom: string;
  gender: string;
  participation_count: number;
  total_count: number;
  validated_count: number;
  club_affiliated_count: number;
  season_validated: boolean | null;
  quota_met: boolean | null;
}

// Miroir de AthleteSearchResult backend (#484) — recherche classée par
// pertinence pour la palette ⌘K. `club` en plus de AthleteSeasonActivity :
// affiché sous le nom dans la palette, comme `AthleteBrief.club` l'était déjà.
export interface AthleteSearchResult {
  id: number;
  nom: string;
  prenom: string;
  gender: string;
  club: string | null;
  participation_count: number;
}

export interface CourseBrief {
  id: number;
  name: string;
  event_date: string | null; // ISO date "YYYY-MM-DD"
  event_type: string;
  provider: string;
  source_url: string;
  is_relay: boolean;
  // Provenance du type : « fallback » = deviné par défaut, à vérifier.
  event_type_origin?: "classified" | "manual" | "fallback";
  // Précision libre du format (« Autre » du formulaire manuel, #270).
  format_label?: string | null;
  distance_km?: number | null;
  // Indice de fiabilité calculé à l'import ; null = course jamais évaluée.
  is_reliable?: boolean | null;
  quality_issues?: Record<string, number> | null;
  // Splits complets pour tous les finishers (#1699), règle unique du serveur.
  has_reliable_splits?: boolean;
  // Classée au nombre de tours (#993) : le temps n'y départage personne.
  ranked_by_laps?: boolean;
  // Météo du jour de course (#1370, Open-Meteo) ; null = pas encore servie.
  weather_temperature_c?: number | null;
  weather_wind_kmh?: number | null;
  weather_precipitation_mm?: number | null;
}

/** Les trois verdicts d'une épreuve, rendus par `PATCH …/reliability` (#115). */
export interface CourseReliability {
  id: number;
  is_reliable: boolean | null;
  is_reliable_computed: boolean | null;
  reliability_override: boolean | null;
  quality_issues: Record<string, number> | null;
}

// Clés possibles de splits : "swim" | "t1" | "bike" | "t2" | "run"
export type Splits = Record<string, string>;

/** Une étape du graphique d'évolution du classement. */
export interface RankingEvolutionStep {
  segment: string;
  scratch_position: number;
  segment_position: number;
  /** Temps cumulé de l'athlète à la sortie de l'étape, en secondes (US5, #466). */
  cumulative_seconds?: number | null;
}

/** Comparaison de l'athlète au coureur occupant une position de référence. */
export interface ComparisonRow {
  position_label: string;
  rank: number;
  /** Par clé de segment, plus « total » : temps de l'athlète en % de la référence. */
  percentages: Record<string, number>;
  /** Mêmes clés que `percentages` : écart brut en secondes (US4, #466). */
  mine_seconds?: Record<string, number>;
  theirs_seconds?: Record<string, number>;
}

/**
 * Comparaison à la médiane des classés (#1362). Bloc à part de `ComparisonRow` :
 * une médiane n'occupe aucune position, et `rank` y est un entier requis.
 */
export interface MedianRow {
  kind: "median" | "category_median";
  label: string;
  /** Classés de la population ; un segment peu publié porte sa médiane sur moins de valeurs. */
  sample_size: number;
  percentages: Record<string, number>;
  mine_seconds?: Record<string, number>;
  theirs_seconds?: Record<string, number>;
}

/** Places scratch gagnées si un segment avait été amélioré d'un pourcentage donné. */
export interface ImprovementRow {
  segment: string;
  gains: Record<string, number>;
}

export interface ParticipationStats {
  /**
   * Segments publiés par l'épreuve, dans l'ordre d'affichage. Porté par
   * l'enveloppe et non déduit des blocs : ceux-ci omettent les valeurs
   * manquantes, et une colonne s'y déduirait alors de son absence.
   */
  segments: string[];
  ranking_evolution: RankingEvolutionStep[];
  comparison: ComparisonRow[];
  /** Ajout #1362 : optionnel, une réponse antérieure n'en porte pas. */
  medians?: MedianRow[];
  improvement: ImprovementRow[];
}

export interface Participation {
  id: number;
  /**
   * **Toujours servi** — se lit sans `?.` (#593, jumeau de #578 sur `course`).
   * `participations.athlete_id` est `NOT NULL` depuis le schéma initial,
   * `ParticipationOut.athlete` est requis côté Pydantic (une relation absente y
   * ferait un 500, jamais une réponse amputée), et la relation est chargée en
   * `joinedload`/`contains_eager` par les routes qui la servent.
   *
   * En revanche `prenom` et `gender` valent `""` par défaut côté backend,
   * jamais `null` : les `filter(Boolean)` qui les entourent, eux, servent.
   */
  athlete: AthleteBrief;
  /**
   * **Toujours servie** — se lit sans `?.` (#578). Trois maillons le
   * garantissent : `participations.course_id` est `NOT NULL` depuis le schéma
   * initial, `ParticipationOut.course` est requis côté Pydantic (une relation
   * absente y ferait un 500, jamais une réponse amputée), et la relation est
   * chargée en `joinedload`/`contains_eager` par toutes les routes.
   *
   * Le code la lisait pourtant en optionnel partout : le typage décrivait alors
   * autre chose que le programme, et les `?.` masquaient les vraies absences au
   * lieu de les signaler.
   */
  course: CourseBrief;
  club: string | null;
  /** Appartenance au club, tranchée par le backend (jamais recalculée ici). */
  is_tcn: boolean;
  category: string | null;
  bib_number: string | null;
  rank_overall: number | null;
  rank_category: number | null;
  rank_gender: number | null;
  /** Place au sein du sexe demandé (`gender`), `null` sans filtre ou hors population classée. */
  gender_place?: number | null;
  /** `false` : place recalculée, la source ne publie pas tous les rangs par sexe. */
  gender_place_official?: boolean | null;
  total_time: string | null;
  status: string;
  is_relay: boolean;
  team_name?: string | null;
  /**
   * Équipiers d'un relais attribué (#894), porteur (`athlete`) compris ; vide
   * sinon. Optionnel côté type comme `team_name` : les fabriques de test qui
   * construisent une `Participation` n'ont pas à le porter.
   */
  teammates?: AthleteBrief[];
  evidence_url?: string | null;
  // Résultat déclaré non encore vérifié par un bénévole (#270, #271).
  is_pending_validation?: boolean;
  // Écarté par un bénévole comme non conforme (#437).
  is_rejected?: boolean;
  splits: Splits | null;
  // Écart relatif **signé** entre `total_time` et la somme des inters :
  // `(total − Σ inters) / total`. Calculé par le serveur, jamais ici — la
  // médiane de l'épreuve porte sur toutes les lignes, et deux implémentations
  // de la même règle divergeraient (#76, #486). `null` quand la ligne n'est pas
  // évaluable : relais, splits absents, schéma incomplet, temps illisible.
  split_gap_ratio?: number | null;
  created_at: string | null;
  // Nombre de finishers classés de la course (même groupe solo/relais).
  // Servi par la seule route /athletes/{id} — d'où l'optionnalité.
  course_finishers?: number | null;
  // Statistiques détaillées, peuplées par la seule route /participations/{id}.
  // `null` quand la course n'est pas éligible ou que la participation est un
  // relais : c'est ce null qui pilote l'état « statistiques indisponibles ».
  stats?: ParticipationStats | null;
}

export interface EventOut {
  id: number; // course_id — sert à charger les participants au dépliage
  event_name: string;
  event_date: string | null;
  event_type: string;
  is_relay: boolean;
  distance_km?: number | null;
  total: number;
  tcn_count: number;
  // Résultats en attente de validation (#1273), jamais comptés dans `total`.
  pending_count?: number;
  // Miroir des deux champs de `CourseBrief` : sans eux, la liste ne peut pas
  // marquer ce qu'elle liste sans un second appel (#486). `null` = épreuve
  // jamais évaluée, état normal des imports antérieurs au calcul.
  is_reliable?: boolean | null;
  quality_issues?: Record<string, number> | null;
}

export interface EventPage {
  items: EventOut[];
  total_events: number;
  total_participations: number;
}

export interface ValidationQueueBacklogPoint {
  date: string;
  pending_count: number;
}

export interface ValidationQueueHistory {
  backlog_by_day: ValidationQueueBacklogPoint[];
  average_resolution_seconds: number | null;
}

/** Résultat déjà publié d'une saisie en attente (#2153). */
export interface PublishedMatch {
  participation_id: number;
  course_id: number;
  event_name: string;
  event_date: string | null;
  is_relay: boolean;
  includes_athlete: boolean;
}

export interface GeoEvent {
  course_id: number;
  event_name: string;
  event_date: string | null;
  event_type: string;
  count: number;
  tcn_count: number;
  lat: number;
  lon: number;
}

interface RecentItem {
  id: number;
  athlete_name: string;
  athlete_firstname: string;
  club: string;
  event_name: string;
  event_type: string;
  event_date: string | null;
  total_time: string;
  scraped_at: string | null;
}

export interface RankCountersBucket {
  victories: number;
  podiums: number;
  top10: number;
}

export interface DashboardRankCounters {
  scratch: RankCountersBucket;
  category: RankCountersBucket;
  all: RankCountersBucket;
  gender: { women: RankCountersBucket; men: RankCountersBucket };
}

export interface Stats {
  total: number;
  athletes: number;
  events: number;
  by_type: Record<string, number>;
  by_month: Record<string, number>;
  recent: RecentItem[];
  rank_counters: DashboardRankCounters;
}

// Miroir de ClubRosterEntry/ClubPodiumEntry/ClubPodiums/ClubSummary backend (#581).
export interface ClubRosterEntry {
  athlete_id: number;
  prenom: string;
  nom: string;
  count: number;
  podiums: number;
  podiums_overall: number;
  podiums_gender: number;
  podiums_category: number;
}

export interface ClubPodiumEntry {
  participation_id: number;
  athlete_id: number;
  athlete_name: string;
  event_name: string;
  event_type: string;
  is_relay: boolean;
  event_date: string | null;
  rank: number;
  scope: "overall" | "gender" | "category";
  total_time: string | null;
  /** Équipiers d'un relais attribué (#894), porteur compris ; vide sinon. */
  teammate_names?: string[];
}

export interface ClubPodiums {
  scratch: ClubPodiumEntry[];
  category: ClubPodiumEntry[];
  gender: ClubPodiumEntry[];
  all: ClubPodiumEntry[];
}

// Miroir de DisciplinePodiumCounts/ClubComposition/ClubRosterRank backend (#642, #641).
export interface DisciplinePodiumCounts {
  overall: number;
  gender: number;
  category: number;
  all: number;
}

export interface ClubComposition {
  gender: Record<string, number>;
  category: Record<string, number>;
}

/** Taille complète de chaque mode de `ClubPodiums` (#1354). */
export type ClubPodiumTotals = Record<keyof ClubPodiums, number>;

/** Licenciés de la saison en cours, et ceux qui ont couru au moins une fois (#1441). */
export interface ClubLicensees {
  season: number;
  total: number;
  raced: number;
}

export interface ClubSummary {
  roster: ClubRosterEntry[];
  /** Sous `podiums: "preview"`, les 6 premiers de chaque mode seulement. */
  podiums: ClubPodiums;
  podiums_totals: ClubPodiumTotals;
  podiums_by_discipline: Record<string, DisciplinePodiumCounts>;
  composition: ClubComposition;
  /** `null` quand la saison en cours n'a aucun licencié. */
  licensees: ClubLicensees | null;
}

/** Meilleur temps du club sur un format calibré, pour un genre (#1588). */
export interface ClubBestTime {
  participation_id: number;
  course_id: number;
  athlete_id: number;
  athlete_name: string;
  event_name: string;
  event_type: string;
  event_date: string | null;
  gender: string;
  total_time: string;
  /** Temps du segment demandé (`?segment=`), absent sur le classement au total. */
  segment_time?: string | null;
}

/** Épreuve à venir et adhérents qui acceptent de dire au club qu'ils la préparent (#1955). */
export interface ClubUpcomingRace {
  race_name: string;
  race_date: string;
  athletes: { id: number; nom: string; prenom: string }[];
}

/** Dernière sortie du club (#1619) : `null` côté API quand la saison n'a aucune course TCN. */
export interface ClubLastOuting {
  end_date: string;
  events: number;
  athletes: number;
  podiums: number;
  /** Épreuves de la sortie portant un TCN, par `tcn` décroissant (#1660). */
  courses: { id: number; name: string; event_type: string; tcn: number; podiums: number }[];
}

/** Médiane club des splits d'un format (#1699) : `sample` lignes fiables, `null` sans valeur. */
export interface ClubSplitMedians {
  event_type: string;
  sample: number;
  swim: string | null;
  bike: string | null;
  run: string | null;
}

export interface ClubRosterRank {
  rank: number;
  total: number;
}

// Saison sportive disponible (miroir de SeasonOut backend).
export interface Season {
  start_year: number;
  label: string;
  event_count: number;
  participation_count: number;
  is_current: boolean;
}

// Forme plate renvoyée par POST /scrape et attendue par POST /participations.
export interface ScrapedPreview {
  provider: string;
  source_url: string;
  athlete_name: string;
  athlete_firstname: string;
  club: string;
  category: string;
  gender: string;
  bib_number: string;
  event_name: string;
  event_date: string | null;
  event_type: string;
  // Précision libre du format (« Autre ») ou distance totale des disciplines
  // sans format normalisé (#270).
  format_label: string;
  distance_km: number | null;
  rank_overall: number | null;
  rank_category: number | null;
  rank_gender: number | null;
  total_time: string;
  swim_time: string;
  t1_time: string;
  bike_time: string;
  t2_time: string;
  run_time: string;
  is_relay: boolean;
  status: string;
  team_name: string;
  evidence_url: string;
  raw_data: Record<string, unknown>;
}

// Réponse de `POST /participations` : la saisie reçue, sans aucun identifiant (#1724).
export type ParticipationSubmitted = Omit<ScrapedPreview, "provider" | "source_url" | "raw_data"> & {
  segments: [string, string][] | null;
  is_pending_validation: true;
};

// Une course touchée par un import (heat, épreuve d'un multi-événement…).
// Émis par le SSE `done` et par `POST /scrape/event` — sert à câbler
// « Voir les résultats » sur /ajouter (#135).
export interface ImportedCourse {
  id: number;
  name: string;
  event_type: string;
  is_relay?: boolean;
}

// Un heat en échec pendant un fan-out Klikego (#156).
export interface HeatFailure {
  heat_slug: string;
  reason: string;
}

/** URL que le serveur n'a pas enregistrée comme demandé, avec sa raison rédigée (#2018). */
export interface PassiveSource {
  url: string;
  course_name: string;
  message: string;
}

// Événements du flux SSE d'import.
// Fan-out Klikego (#156) : la phase `scraping` peut porter une progression par
// heat (`heat_index`/`heats_total`/`heat_slug`/`heat_label`). Ces clés sont
// optionnelles — un provider mono-course émet le seul yield initial avec
// `message`, sans elles.
// Phase C Klikego (#583) : `detail_done`/`detail_total` portent en plus la
// progression **dans** le heat en cours (participants dont la page détail a
// été récupérée) — sans elles, un gros heat restait figé plusieurs minutes
// entre deux events par heat.
export type ImportProgressEvent =
  | {
      phase: "scraping";
      message?: string;
      heat_index?: number;
      heats_total?: number;
      heat_slug?: string;
      heat_label?: string;
      detail_done?: number;
      detail_total?: number;
    }
  | { phase: "saving"; total: number; imported: number; updated: number; skipped: number; progress: number }
  | {
      phase: "done";
      imported: number;
      updated: number;
      skipped: number;
      total: number;
      cached?: boolean;
      courses: ImportedCourse[];
      // Fan-out (#156) — 5 clés rétro-compatibles.
      heats_enumerated?: number;
      heats_imported?: number;
      heats_cached?: number;
      heats_failed?: number;
      failures?: HeatFailure[];
      passive_sources?: PassiveSource[];
    }
  // `error_kind` (#1869) : absent d'un flux d'avant, d'où l'optionnel.
  | { phase: "error"; message: string; error_kind?: string };

export interface PendingProvider {
  id: number;
  url: string;
  provider_hint: string;
  reported_at: string | null;
}

/**
 * Une adresse autorisée à ouvrir une session (#170).
 *
 * `created_by_name` est un nom d'affichage, pas un identifiant : il est `null`
 * quand l'inscription vient de la CLI d'amorçage ou de la reprise de production.
 */
export interface AllowedEmail {
  id: number;
  email: string;
  created_at: string;
  created_by_name: string | null;
  /**
   * Le rôle que portera le compte **à sa création** (#239) — `null` quand
   * l'adresse n'en donne aucun, ce qui reste le cas ordinaire. Sans lui,
   * autoriser et attribuer étaient deux gestes séparés par la première
   * connexion de la personne, qu'un administrateur ne contrôle pas.
   */
  role: SessionRole | null;
  /**
   * Cette adresse porte-t-elle au moins un compte ? `false` = autorisée, jamais
   * venue — et le rôle ci-dessus attend donc toujours d'être appliqué.
   */
  has_account: boolean;
}

/**
 * État courant du mot de passe partagé bénévoles
 * (`specs/20260815-173645-admin-mdp-benevoles/`) — **jamais** le mot de passe
 * ni son empreinte.
 */
export interface BenevoleAccessConfig {
  configured: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

/**
 * Réponse de la génération sécurisée — la **seule** forme qui porte jamais un
 * mot de passe en clair, et une seule fois (FR-003).
 */
export interface BenevoleAccessGenerated {
  password: string;
  updated_at: string;
  updated_by: string;
}

/** État courant du mot de passe partagé du site (#509) — jamais le mot de
 * passe ni son empreinte. */
export interface SiteAccessConfig {
  configured: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

/** Réponse de la génération sécurisée — la seule forme qui porte jamais un
 * mot de passe en clair, une seule fois. */
export interface SiteAccessGenerated {
  password: string;
  updated_at: string;
  updated_by: string;
}

/** Les deux natures d'entrée de la portée des compteurs (#95), telles
 * qu'elles s'écrivent dans l'URL. */
export type ScopeKind = "disciplines" | "club-labels";

/** Une entrée de la portée des compteurs — une chaîne, et sa provenance. */
export interface CounterScopeEntry {
  id: number;
  /** La forme comparable : c'est elle qui est comparée, donc c'est elle qu'on
   * affiche. La casse saisie n'est pas conservée. */
  value: string;
  /** Pour une discipline : le slug appartient-il à la nomenclature ? Porte
   * l'avertissement. Toujours `true` pour un libellé de club. */
  is_known: boolean;
  /** Libellé du club qui désigne aussi d'autres clubs (#1206) : il ne compte
   * que si l'athlète est rattaché au club par un autre résultat. Toujours
   * `false` pour une discipline. */
  ambiguous: boolean;
  created_at: string;
  /** `null` pour les entrées d'amorçage — rendues « Configuration initiale ». */
  created_by: string | null;
}

/** Les deux listes qui bornent les compteurs (#95). */
export interface CounterScope {
  disciplines: CounterScopeEntry[];
  club_labels: CounterScopeEntry[];
}

/** Une variante de libellé rattachée à un nom canonique affiché (#635). */
export interface ClubAlias {
  id: number;
  canonical_name: string;
  /** La forme normalisée du libellé brut — casse et espaces aplatis. */
  alias: string;
  created_at: string;
  created_by: string | null;
}

export interface ClubAliasList {
  entries: ClubAlias[];
}

/**
 * Un rôle et sa composition (#115).
 *
 * `stale_permissions` liste les codes présents en base mais absents de
 * l'inventaire de l'application : inertes, purgeables, jamais bloquants.
 * `is_system` marque un rôle livré avec l'application : sa composition se
 * modifie comme celle des autres (FR-006), seule sa **suppression** est refusée.
 */
export interface Role {
  id: number;
  organisation_id: number | null;
  slug: string;
  name: string;
  description: string;
  is_system: boolean;
  is_superuser: boolean;
  permissions: string[];
  stale_permissions: string[];
  holders: number;
}

/**
 * Un groupe d'appartenance (#197).
 *
 * **Ni `permissions`, ni `is_superuser`** — et ce n'est pas une omission : un
 * groupe dit à quoi on appartient, un rôle ce qu'on peut faire. La garde
 * d'autorisation ne lit jamais un groupe.
 */
export interface Group {
  id: number;
  organisation_id: number;
  slug: string;
  name: string;
  description: string;
  member_count: number;
  created_at: string;
}

/**
 * Un membre d'un groupe.
 *
 * `is_active: false` est un compte désactivé (#170) : il **reste** membre, rien
 * de ce que porte un groupe ne dépendant de son activité.
 */
export interface GroupMember {
  user_id: number;
  email: string;
  display_name: string;
  is_active: boolean;
  joined_at: string;
}

/** Un groupe **et sa composition** — ce que rendent les cinq gestes ciblés. */
export interface GroupDetail extends Group {
  members: GroupMember[];
}

/**
 * Un entraînement jeunes tel qu'il apparaît dans le calendrier (#868).
 *
 * Seule `date` est garantie renseignée — les trois champs optionnels viennent
 * `null` plutôt qu'absents quand ils ne sont pas saisis. `note` (#869) est une
 * note de séance en texte libre, `""` par défaut — jamais `null`.
 */
export interface TrainingSession {
  id: number;
  date: string;
  start_time: string | null;
  location: string | null;
  session_type: string | null;
  note: string;
  participant_count: number;
  /** Groupes visés : leurs membres actifs sont inscrits d'office (#1291). */
  group_ids: number[];
  /** Récurrence d'origine ; `detached` = modifiée seule, plus suivie par sa récurrence. */
  recurrence_id: number | null;
  detached: boolean;
  /** Encadrants (#1957) ; vide, la séance est à encadrer. */
  coaches: Coach[];
}

/** Un compte encadrant, son nom seul. */
export interface Coach {
  id: number;
  name: string;
}

/**
 * Un jeune inscrit à un entraînement.
 *
 * `profile_id` seul — le profil du jeune référencé (#867) est hors du contrat de
 * cette ressource. `present` (#869) est le statut de l'appel de début :
 * `null` = pas encore pointé, `true`/`false` = le dernier statut enregistré.
 */
export interface TrainingParticipant {
  profile_id: number;
  present: boolean | null;
  /** Faux pour une inscription d'office par groupe (#1291). */
  added_manually: boolean;
  /** Catégorie FFTri du jeune, `null` sans date de naissance (#1291). */
  category: string | null;
  created_at: string;
  /** Contact d'urgence du jeune (#1405), `""` s'il est vide, `null` sans le pouvoir `jeunes:read`. */
  emergency_contact: string | null;
}

/** Un entraînement et sa liste de participants inscrits. */
export interface TrainingSessionDetail extends TrainingSession {
  participants: TrainingParticipant[];
}

/**
 * Un profil individuel tel qu'il apparaît dans la liste (#867, epic #863).
 *
 * Schéma générique côté backend (`personal_profiles`, pas de préfixe
 * « jeune ») — c'est la garde `jeunes:read`/`jeunes:write` qui réserve cet
 * écran aux jeunes pour cette itération, jamais le nom des champs.
 */
export interface Profile {
  id: number;
  organisation_id: number;
  first_name: string;
  last_name: string;
  birth_date: string | null;
  /** Catégorie FFTri de la saison en cours, `null` sans date de naissance (#1291). */
  category: string | null;
  /** Fin d'adhésion (#1158) : le profil est purgé à la fin de la saison suivante. */
  membership_ended_on: string | null;
  created_at: string;
}

/** Un groupe d'entraînement (#1291), tel que listé. */
export interface TrainingGroup {
  id: number;
  name: string;
  member_count: number;
  /** Présences et séances pointées de la saison FFTri en cours (#1364). */
  attended: number;
  pointed: number;
}

/** Un groupe et ses membres. */
export interface TrainingGroupDetail {
  id: number;
  name: string;
  members: Profile[];
  /** Saisons FFTri exportables (année de fin), la saison en cours en tête (#1958). */
  export_seasons: number[];
}

/** Une récurrence hebdomadaire de séances (#1291). `weekday` : 0 = lundi. */
export interface TrainingRecurrence {
  id: number;
  weekday: number;
  start_time: string | null;
  location: string | null;
  session_type: string | null;
  starts_on: string;
  ends_on: string;
  group_ids: number[];
  /** Séances à venir que la suppression de la récurrence emporterait. */
  upcoming_session_count: number;
}

export type TrainingRecurrenceInput = Omit<TrainingRecurrence, "id" | "upcoming_session_count">;

/** Une entrée du journal de bord — un historique, jamais une valeur unique. */
export interface ProfileLogEntry {
  id: number;
  entry_date: string;
  text: string;
  created_by_name: string | null;
  created_at: string;
}

/** Un test chronométré d'un jeune (#1365) ; `duration_tenths` en dixièmes de seconde. */
export interface ProfileMeasurement {
  id: number;
  measured_on: string;
  event: string;
  duration_tenths: number;
  training_session_id: number | null;
  created_at: string;
}

/** Un profil **et** son journal — ce que rend le détail. */
export interface ProfileDetail extends Profile {
  /** Ces trois champs valent `null` sans le pouvoir `jeunes:read` (#1472). */
  emergency_contact: string | null;
  notes: string | null;
  groups: { id: number; name: string }[];
  log_entries: ProfileLogEntry[] | null;
  /** `null` sans le pouvoir `jeunes:read` (#1364). */
  attendance: ProfileAttendance | null;
  /** `null` sans le pouvoir `jeunes:read`, comme `log_entries`. */
  measurements: ProfileMeasurement[] | null;
  /** Ses séances qui portent une note, à relire avant d'exporter ou de supprimer (#2138). */
  sessions_with_note: { id: number; date: string; start_time: string | null }[] | null;
}

/** Assiduité de la saison FFTri en cours, sur les seules séances pointées (#1364). */
export interface ProfileAttendance {
  attended: number;
  pointed: number;
  absence_streak: number;
}

/**
 * Un utilisateur vu depuis l'administration (#115).
 *
 * `is_active: false` est l'effet d'un retrait de la liste d'autorisation
 * (#170) : le compte survit, ses rôles aussi, mais il n'ouvre plus de session.
 * `roles` porte le même DTO que `SessionRole` — `RoleBrief` côté API.
 */
export interface AdminUser {
  id: number;
  email: string;
  display_name: string;
  is_active: boolean;
  /** Le compte système des bénévoles, qui ne porte aucun rôle (#1112). */
  is_system_account: boolean;
  roles: SessionRole[];
  created_at: string;
}

/** Épreuve liée à un classement Challenge (#1008). */
export interface ChallengeCourse {
  id: number;
  name: string;
}

/** Ligne Challenge de la fiche athlète : `GET /athletes/{id}` → `challenges`. */
export interface AthleteChallenge {
  id: number;
  name: string;
  event_date: string;
  rank_overall: number | null;
  /** Nombre de lignes classées du Challenge, pour lire « 1er / 52 ». */
  ranked_count: number;
  total_time: string | null;
  courses: ChallengeCourse[];
}

/** Challenge auquel compte une épreuve : `GET /courses/{id}/summary` → `challenges`. */
export interface CourseChallenge {
  id: number;
  name: string;
  ranked_count: number;
}

export interface ChallengeResult {
  athlete_id: number;
  nom: string;
  prenom: string;
  rank_overall: number | null;
  total_time: string | null;
  status: string;
  gender: string;
  rank_gender: number | null;
  /** Place au classement du sexe filtré (`?gender=`), nulle sans filtre. */
  gender_place?: number | null;
  gender_place_official?: boolean | null;
}

/** `GET /challenges/{id}` : classement trié par rang, les non classés en fin. */
export interface ChallengeDetail {
  id: number;
  name: string;
  event_date: string;
  courses: ChallengeCourse[];
  results: ChallengeResult[];
  /** Résultats sans sexe connu, hors classement ; nul sans filtre de sexe. */
  unknown_gender_count?: number | null;
}

export interface AthleteDetail {
  athlete: AthleteBrief;
  participations: Participation[];
  /** Classements Challenge (#1008), carrière entière quels que soient les filtres. */
  challenges: AthleteChallenge[];
  /** Un compte de membre est rattaché à la fiche (#1693). */
  claimed: boolean;
  /** Ce que le membre rattaché choisit d'afficher (#1692) ; neutre sans compte ou avec plusieurs. */
  public_page: PublicPage;
}

export type PublicPageBlock = "best_times" | "progression" | "comparison";

/** Un lien de profil sportif ; `label` est choisi par le serveur d'après l'hôte. */
export interface PublicLink {
  url: string;
  label: string;
}

/** Réglages du compte rattaché, miroir de `PublicPageSettingsWrite` (#1692). */
export interface PublicPageSettingsWrite {
  hide_best_times: boolean;
  hide_progression: boolean;
  hide_comparison: boolean;
  links: string[];
  pinned_participation_id: number | null;
}

export interface PublicPageSettings extends PublicPageSettingsWrite {
  /** Plusieurs comptes sont rattachés à la fiche : liens, objectif et épingle n'y sont pas montrés. */
  shared: boolean;
}

export interface PublicPage {
  hidden: PublicPageBlock[];
  links: PublicLink[];
  goal: SeasonGoal | null;
  pinned_participation_id: number | null;
}

/** Une ligne de `GET /courses/{id}/sources` — miroir de `CourseSourceOut` (#284). */
export interface CourseSource {
  id: number;
  url: string;
  provider: string;
  is_active: boolean;
  last_scraped_at: string | null;
}

// Événements du flux SSE de `POST /admin/courses/{id}/rescrape` (#118).
// Même famille que `ImportProgressEvent`, mais `done` porte `orphans_removed`
// (propre à ce geste — cf. contracts/admin-rescrape-sse.md) et, du fan-out, les
// seules manches en échec (#1895).
export type RescrapeProgressEvent =
  | { phase: "scraping"; message?: string; heat_index?: number; heats_total?: number; heat_slug?: string; heat_label?: string }
  | { phase: "saving"; total: number; imported: number; updated: number; skipped: number; progress: number }
  | {
      phase: "done";
      imported: number;
      updated: number;
      skipped: number;
      reconciled: number;
      total: number;
      orphans_removed: number;
      failures?: HeatFailure[];
    }
  | { phase: "error"; message: string };

// Événements du flux SSE de `PATCH /admin/courses/{id}/sources/{sourceId}`
// (#285, #624) — même mécanisme que `RescrapeProgressEvent`, mais `done` porte
// les compteurs d'un **remplacement total** (pas un upsert) et la liste des
// sources à jour, dans la forme de `GET /courses/{id}/sources` (#284) : elle
// remplace l'ancien corps JSON de la réponse, pour que l'écran se réaffiche
// sans second appel.
export type SwitchSourceProgressEvent =
  | { phase: "scraping"; message?: string; heat_index?: number; heats_total?: number; heat_slug?: string; heat_label?: string }
  | { phase: "saving"; total: number }
  | {
      phase: "done";
      participations_deleted: number;
      participations_imported: number;
      athletes_purged: number;
      sources: CourseSource[];
      failures?: HeatFailure[];
    }
  | { phase: "error"; message: string };

export interface CourseDetail {
  course: CourseBrief;
  /** La tranche demandée, déjà dans l'ordre d'affichage — ne pas la retrier. */
  participations: Participation[];
  /** Total de la **sélection** (recherche + portée club), pas de l'épreuve. */
  total: number;
  page: number;
  /** `null` quand tout le classement a été demandé (`page_size=all`). */
  page_size: number | null;
  /**
   * Résultats en attente de validation (#1273), aux filtres du classement, hors
   * de `participations` et de `total` : ils ne comptent nulle part. Rendus en
   * entier à chaque page ; l'écran les place après le dernier résultat validé.
   */
  pending_participations?: Participation[];
}

/** Paramètres de lecture d'un classement d'épreuve (#163). */
export interface CourseQuery {
  page?: number;
  /** Entier, ou « all » pour le classement entier en une page. */
  page_size?: number | "all";
  /** Recherche sur le nom ou le prénom de l'athlète. */
  q?: string;
  scope?: "club";
  /** Libellé **exact** d'un club, tel que rendu par `/summary` (#486). */
  club?: string;
  /** Code **exact** de catégorie, tel que rendu par `/summary` (#486). */
  category?: string;
  /** Sexe du classement (`?sexe=` côté URL) : ajoute `gender_place` aux lignes. */
  gender?: Gender;
}

interface CategoryCount {
  name: string;
  count: number;
}

export interface ClubCount {
  name: string;
  count: number;
  is_tcn: boolean;
}

export interface Histogram {
  bars: number[];
  start_sec: number;
  bucket_sec: number;
}

/**
 * Synthèse d'une épreuve **entière**, calculée par le backend (#163).
 *
 * Indépendante de la recherche et de la portée club en cours : c'est ce qui
 * garantit que chercher un nom ne fait pas tomber l'histogramme à une barre.
 */
export interface CourseSummary {
  /** Classements Challenge auxquels compte l'épreuve (#1008). */
  challenges: CourseChallenge[];
  total: number;
  finishers: number;
  non_finishers: number;
  /** Ventilation de `non_finishers` par statut (#331) : `dnf + dns + dsq === non_finishers`. */
  dnf: number;
  dns: number;
  dsq: number;
  unknown: number;
  tcn_count: number;
  male: number;
  female: number;
  categories: CategoryCount[];
  /** Somme sur **toutes** les catégories : dénominateur des pourcentages,
   *  et non la somme des 8 rendues — qui gonflerait chaque barre. */
  categories_total: number;
  clubs: ClubCount[];
  /** Nombre de **clubs distincts** renseignés sur l'épreuve — dénominateur du
   *  « et N autres clubs ». Attention au faux ami : `categories_total` compte
   *  des **participants**, celui-ci compte des **clubs** (#486). */
  clubs_total: number;
  histogram: Histogram | null;
  /** Colonnes de temps intermédiaires du tableau — stables d'une page à l'autre. */
  split_keys: string[];
  /** Médiane des `split_gap_ratio` de l'épreuve — la **référence** à laquelle
   *  se juge l'écart d'une ligne. Un écart partagé par toutes les lignes est un
   *  segment que le chronométreur ne publie pas, pas une ligne fausse.
   *  `null` quand aucune ligne n'est évaluable (#486). */
  split_gap_median: number | null;
  /** Nombre de lignes évaluables — la médiane d'une population de neuf n'est pas
   *  une référence, et l'écran a besoin de le savoir pour se taire (#486). */
  split_gap_rows: number;
}

export interface ParticipationFilters {
  name?: string;
  event_type?: string;
  event_name?: string;
  scope?: "club";
  federal_only?: boolean;
  date_from?: string;
  date_to?: string;
  seasons?: number[];
  course_id?: number;
  sort?: string; // "date_desc" | "date_asc" | "name" | "imported_desc" | "tcn_desc" (épreuves)
  page?: number;
  page_size?: number;
  gender?: Gender;
}

// ── Authentification (#114) ──────────────────────────────────────────────────

/** Un moyen de connexion proposé par le backend. Aucun n'est codé en dur ici. */
export interface AuthMethod {
  slug: string;
  label: string;
  audience: "member" | "admin";
}

/** Identité de la session courante, rendue par `GET /auth/me`. */
export interface SessionRole {
  id: number;
  slug: string;
  name: string;
  organisation_id: number | null;
}

export interface SessionUser {
  id: number;
  email: string;
  display_name: string;
  created_at: string;
  /**
   * Codes des pouvoirs effectifs (#115) — « ai-je le droit d'afficher ce
   * bouton ». Vide pour un connecté sans rôle, qui est un état légitime.
   */
  permissions: string[];
  /**
   * Rôles portés — « comment me présenter à moi-même ». Ne se déduit pas de
   * `permissions` : sans lui, écrire « connecté en tant qu'administrateur »
   * exigerait un appel de plus, que `GET /admin/roles` refuserait à qui n'a pas
   * `roles:read`.
   */
  roles: SessionRole[];
  /**
   * Statut adhérent (#1322), dérivé à chaque requête de la liste des adresses
   * d'adhérents : dispense du code d'accès au site. Ne donne aucun pouvoir.
   */
  is_member: boolean;
  /**
   * Groupes dont on est membre (#197) — « membre du Codir ». Rendu à tout
   * connecté, **sans exiger `groups:read`** : la question ne porte que sur soi.
   * Ne dit rien des droits, qui se lisent dans `permissions` seul.
   */
  groups: SessionGroup[];
  /**
   * Au moins un pouvoir d'administration (#1109). `pages:preview`, pouvoir de
   * consultation, n'en est pas un : le marqueur vit dans le catalogue backend,
   * jamais dans une liste tenue ici.
   */
  can_administer: boolean;
  /** Au moins un pouvoir d'encadrement (#1297), dérivé du catalogue backend comme `can_administer`. */
  can_supervise: boolean;
  /** Fiche rattachée au compte, validée par le club (#1325). */
  athlete: ClaimedAthlete | null;
  /** Demande de rattachement en cours (#1325) : en attente, ou refusée jusqu'à la suivante. */
  athlete_claim: AthleteClaim | null;
  /** Demande d'adhésion d'un connecté non adhérent (#1785) : en attente, ou refusée jusqu'à la suivante. */
  member_request: MemberRequest | null;
}

/** Moyen de connexion lié au compte de la session (#1663). */
export interface AccountIdentity {
  provider: string;
  label: string;
  email: string;
  created_at: string;
}

export interface ClaimedAthlete {
  id: number;
  prenom: string;
  nom: string;
}

export interface AthleteClaim {
  id: number;
  athlete: ClaimedAthlete;
  status: "pending" | "rejected";
  created_at: string;
}

export interface MemberRequest {
  id: number;
  status: "pending" | "rejected";
  first_name: string;
  last_name: string;
  birth_date: string | null;
  phone: string | null;
  created_at: string;
  decided_at: string | null;
}

export interface MemberRequestReview {
  id: number;
  created_at: string;
  first_name: string;
  last_name: string;
  birth_date: string | null;
  phone: string | null;
  user: { id: number; display_name: string; email: string };
}

export interface MemberRequestInput {
  first_name: string;
  last_name: string;
  birth_date: string | null;
  phone: string | null;
}

export interface Teammate {
  athlete_id: number;
  prenom: string;
  nom: string;
  courses_communes: number;
}

/** Objectif de saison privé de l'athlète rattaché, et sa progression (#1373). */
export interface SeasonGoal {
  id: number;
  season: number;
  kind: "time" | "count" | "race";
  event_type: string | null;
  /** Secondes pour un temps, nombre d'épreuves pour un nombre ; null pour une épreuve cible sans temps visé. */
  target: number | null;
  best_time: string | null;
  count: number | null;
  reached: boolean;
  course_id: number | null;
  /** Opaque id of the calendar race; absent from the public athlete page. */
  calendar_race_id?: string | null;
  race_name: string | null;
  race_date: string | null;
  major: boolean;
  /** L'objectif s'affiche sur la fiche publique (#1692). */
  public: boolean;
  /** L'épreuve cible s'affiche sur la page Club (#1955) ; absent de la fiche publique. */
  shared_with_club?: boolean;
  outcome: "upcoming" | "awaiting_results" | "reached" | "missed";
  /** Pourquoi le résultat ne se compare pas au temps visé (#1893). */
  not_judged?: "relay" | "unreliable" | "laps" | null;
}

// `public` obligatoire : le PUT remplace tout, l'omettre remettrait l'objectif en privé (#1692).
export type SeasonGoalWrite = Pick<SeasonGoal, "kind" | "event_type" | "target" | "major" | "public"> &
  Partial<Pick<SeasonGoal, "course_id" | "calendar_race_id" | "race_name" | "race_date" | "shared_with_club">>;

/** Ma réclamation d'un résultat rangé sur une autre fiche (#1637). */
export interface ResultClaim {
  id: number;
  participation_id: number;
  course_id: number;
  course_name: string;
  event_date: string | null;
  status: "pending" | "rejected";
  created_at: string;
}

/** Un relais trouvé par son nom d'équipe, à demander à rejoindre (#1773). */
export interface TeamResult {
  participation_id: number;
  team_name: string;
  course_id: number;
  course_name: string;
  event_date: string | null;
  rank_overall: number | null;
  total_time: string | null;
  teammates: string[];
}

/** Une réclamation de résultat dans la file du back-office, avec ses indices (#1637). */
export interface ResultClaimReview {
  id: number;
  created_at: string;
  user: { id: number; display_name: string; email: string };
  participation: {
    id: number;
    course_id: number;
    course_name: string;
    event_date: string | null;
    event_type: string;
    bib_number: string | null;
    total_time: string | null;
    club: string | null;
    category: string | null;
    /** Relais (#1739) : sa composition actuelle, porteur compris, vide sans équipiers. */
    is_relay: boolean;
    team_name: string | null;
    teammates: ClaimedAthlete[];
  };
  current_athlete: ClaimedAthlete & { club: string | null };
  /** Résultats de la fiche actuelle, celui-ci compris : 1 veut dire qu'elle sera purgée. */
  current_athlete_results: number;
  claimant_athlete: (ClaimedAthlete & { club: string | null }) | null;
  licensee: { prenom: string; nom: string; season: number } | null;
}

/** Un compte rattaché vu du club, et si sa licence court cette saison (#1633). */
export interface AthleteLink {
  user: { id: number; display_name: string; email: string };
  athlete: ClaimedAthlete & { club: string | null };
  licensed_this_season: boolean;
}

/** Une demande de la file du back-office, avec ses indices (#1325). */
export interface AthleteClaimReview {
  id: number;
  created_at: string;
  user: { id: number; display_name: string; email: string };
  athlete: ClaimedAthlete & { club: string | null };
  licensee: { prenom: string; nom: string; season: number } | null;
  email_on_member_list: boolean;
  linked_accounts: number;
}

/** Un groupe tel que son membre se le voit — sans membres ni pouvoirs (#197). */
export interface SessionGroup {
  id: number;
  slug: string;
  name: string;
  organisation_id: number;
}

/**
 * Ce qu'une suppression d'épreuve détruirait, chiffré **avant** le geste (#117).
 *
 * `athletes` n'est pas le nombre d'inscrits : c'est celui des coureurs dont
 * toutes les participations sont sur cette épreuve, donc ceux qui
 * disparaîtront avec elle. La confirmation annonce ce nombre-là, sans quoi
 * elle sous-déclarerait un geste sans retour en arrière.
 */
export interface CourseDeletionImpact {
  course_id: number;
  name: string;
  participations: number;
  athletes: number;
}

/** Le travail humain détruit avec les résultats, qu'aucune source ne republie (#1972, #1897). */
export interface ManualWorkImpact {
  manual_entries: number;
  locked_results: number;
  composed_relays: number;
  pending_claims: number;
}

/**
 * Ce qu'une purge totale des résultats détruirait (#384).
 *
 * `athletes` est le compte total de fiches coureur : vider `participations`
 * entièrement laisse *toute* fiche orpheline — `Participation.athlete_id` est
 * la seule FK vers `Athlete` jamais peuplée — donc c'est le compte de la table
 * entière, pas seulement des coureurs inscrits quelque part.
 */
export interface ParticipationsWipeImpact extends ManualWorkImpact {
  participations: number;
  athletes: number;
}

/**
 * Ce qu'une purge totale des épreuves détruirait (#384, suite).
 *
 * Contrairement à `ParticipationsWipeImpact`, ce geste emporte aussi les
 * épreuves elles-mêmes et leurs sources — `courses` s'ajoute donc aux deux
 * compteurs déjà connus.
 */
export interface CoursesWipeImpact extends ManualWorkImpact {
  courses: number;
  participations: number;
  athletes: number;
}

/** Ce qu'une purge totale des résultats a détruit, une fois faite (#501). */
export interface ParticipationsWipeResult {
  participations_deleted: number;
  athletes_purged: number;
  courses_reset: number;
}

/** Ce qu'une purge totale des épreuves a détruit, une fois faite (#501). */
export interface CoursesWipeResult {
  courses_deleted: number;
  athletes_purged: number;
}

/** Une épreuve côté aperçu de fusion — miroir de `MergeImpactCourse` (#286). */
export interface MergeImpactCourse {
  id: number;
  name: string;
  event_date: string | null;
  event_type: string;
  is_relay: boolean;
  provider: string;
  participations: number;
}

/**
 * Ce qu'une fusion emporterait, chiffré **avant** le geste (#286).
 *
 * `participations_without_match` est le nombre de résultats de `absorbed` qui
 * n'ont pas d'équivalent chez `target` : ces athlètes disparaissent purement et
 * simplement de l'épreuve, la fusion ne re-scrape rien pour les récupérer.
 * `tcn_participations_without_match` isole ceux du club dans ce total — le
 * chiffre qui pèse le plus dans la décision d'un administrateur.
 */
export interface CourseMergeImpact {
  target: MergeImpactCourse;
  absorbed: MergeImpactCourse;
  participations_without_match: number;
  tcn_participations_without_match: number;
  athletes_orphaned: number;
  /** Saisies manuelles de l'absorbée reportées sur la cible. */
  manual_entries_carried: number;
  /** Saisies en attente qui cèdent à un résultat publié de la cible. */
  manual_entries_ceding: number;
  /** Résultats publiés de la cible remplacés par une saisie validée. */
  results_replaced: number;
  /** Non vide : la fusion est refusée. */
  blockers: string[];
  same_source_url: boolean;
}

/** Résultat d'une fusion (#287) — `sources` dans la forme de `GET /courses/{id}/sources`. */
export interface CourseMergeResult {
  target_id: number;
  absorbed_id: number;
  participations_deleted: number;
  athletes_purged: number;
  source_added: boolean;
  sources: CourseSource[];
}

/** Une épreuve candidate à un doublon — miroir de `DuplicateCourse` (#288). */
export interface DuplicateCourse {
  id: number;
  name: string;
  event_date: string | null;
  event_type: string;
  is_relay: boolean;
  provider: string;
  source_url: string;
  total: number;
  tcn_count: number;
  created_at: string;
}

/** Une paire suspecte, jamais un cluster — miroir de `DuplicateCandidate` (#288). */
export interface DuplicateCandidate {
  reason: "same_source_url" | "shared_event_id" | "close_names" | "same_finishers";
  reason_label: string;
  courses: DuplicateCourse[];
}

export interface DuplicateCandidateList {
  candidates: DuplicateCandidate[];
}

/** Ce que l'écran reçoit après avoir écarté une paire de doublons (#754). */
export interface DuplicateIgnoreResult {
  course_id_a: number;
  course_id_b: number;
  ignored_at: string;
}

/** Une variante de graphie d'une fiche (#1242), en clés normalisées. */
export interface AthleteAlias {
  id: number;
  last_name_key: string;
  first_name_key: string;
  created_at: string;
}

export interface AthleteAliasList {
  aliases: AthleteAlias[];
}

/**
 * Une fiche coureur **complète**, servie derrière le pouvoir `athletes:read` (#117).
 *
 * Deux champs de plus que `AthleteBrief`, et ce sont les deux qui permettent de
 * départager deux homonymes avant un rattachement sans retour en arrière : la
 * date de naissance — seule donnée personnelle fermée du site — et le nombre de
 * résultats portés par la fiche.
 */
export interface AdminAthlete {
  id: number;
  nom: string;
  prenom: string;
  birth_date: string | null;
  gender: string;
  club: string | null;
  participations: number;
}

/** Une fiche telle que l'aperçu d'une fusion la présente (#908). */
export interface AthleteMergeSide {
  id: number;
  nom: string;
  prenom: string;
  club: string | null;
  birth_date: string | null;
  participations: number;
}

/** Les refus de fusion : deux fiches qui sont, ou peuvent être, deux personnes (#908). */
export type AthleteMergeBlockingReason =
  | "same_athlete"
  | "distinct_users"
  | "same_course_bibs"
  | "same_participation"
  | "distinct_birth_dates"
  | "team_and_person"
  | "no_person_kept";

/** Ce qu'une fusion de deux fiches ferait, sans rien écrire (`GET /admin/athletes/{id}/merge-impact`). */
export interface AthleteMergeImpact {
  kept: AthleteMergeSide;
  absorbed: AthleteMergeSide;
  moves: {
    participations: number;
    teammates: number;
    volunteer_actions: number;
    season_validations: number;
    users: number;
  };
  alias_added: boolean;
  blocking_reason: AthleteMergeBlockingReason | null;
  blocking_label: string | null;
}

export type IdentityReviewReason =
  | "same_course_bibs"
  | "multi_club"
  | "club_homonym"
  | "swapped"
  | "concatenated"
  | "alias_collision";

/** Une fiche dans un cas de revue d'identité (#908). */
export interface IdentityReviewAthlete {
  id: number;
  nom: string;
  prenom: string;
  club: string | null;
  gender: string;
  categories: string[];
  participations: number;
  homonym_rank: number;
}

export interface IdentityReviewConflict {
  course_id: number;
  course_name: string;
  event_date: string | null;
  entries: {
    participation_id: number;
    athlete_id: number;
    bib: string | null;
    category: string | null;
    total_time: string | null;
  }[];
}

/** Un club à vérifier sur une fiche (`multi_club`, #1209). */
export interface IdentityReviewClub {
  club: string;
  club_key: string;
  results: number;
}

/** Un cas d'identité à trancher : une fiche (`same_course_bibs`) ou une paire. */
export interface IdentityReviewCandidate {
  reason: IdentityReviewReason;
  reason_label: string;
  athletes: IdentityReviewAthlete[];
  conflicts: IdentityReviewConflict[];
  /** Vide hors `multi_club`. */
  clubs: IdentityReviewClub[];
}

export interface IdentityReviewList {
  candidates: IdentityReviewCandidate[];
}

export interface IdentityClubConfirmResult {
  athlete_id: number;
  club_key: string;
  confirmed_at: string;
}

// Arbitrages à revoir et annuler (#1243).
export interface IgnoredIdentityPair {
  id: number;
  ignored_at: string;
  /** Posée par l'import, sans auteur. */
  automatic: boolean;
  athletes: { id: number; nom: string; prenom: string }[];
}

/** Un cas à une seule fiche écarté de la revue (#1252). */
export interface DismissedIdentityCase {
  id: number;
  reason: IdentityReviewReason;
  reason_label: string;
  dismissed_at: string;
  athlete: { id: number; nom: string; prenom: string };
}

export interface ConfirmedIdentityClub {
  id: number;
  athlete_id: number;
  nom: string;
  prenom: string;
  club_key: string;
  /** Libellé affichable de la clé (#1243). */
  club: string;
  confirmed_at: string;
}

export interface IgnoredCourseDuplicate {
  id: number;
  ignored_at: string;
  courses: { id: number; name: string; event_date: string | null }[];
}

export interface IdentityPairIgnoreResult {
  athlete_id_a: number;
  athlete_id_b: number;
  ignored_at: string;
}

// Miroir de VolunteerActionSelfCreate/Out backend (#778) — formulaire public,
// seul chemin de création restant (#780).
export interface VolunteerActionSelfCreate {
  athlete_id: number;
  title: string;
  description: string;
}

export interface VolunteerActionSelfOut {
  id: number;
  athlete_id: number;
  season: number;
  title: string;
  description: string;
  status: string;
  declared_by_user_id: number | null;
  created_at: string;
}

// Miroir de AdminVolunteerActionOut backend (#779/#781/#817) — file d'admin
// et liste des actions validées d'un athlète. title/description optionnels :
// une ligne créée par le chemin admin existant (#709) ne les renseigne jamais.
export interface AdminVolunteerActionOut {
  id: number;
  athlete_id: number;
  athlete_nom: string;
  athlete_prenom: string;
  season: number;
  title: string | null;
  description: string | null;
  status: string;
  declared_by_user_id: number | null;
  created_at: string;
}

// Miroir de MyVolunteerActionOut backend (#1696) : mes actions validées, sans identité.
export interface MyVolunteerActionOut {
  id: number;
  season: number;
  title: string | null;
  description: string | null;
  status: string;
  created_at: string;
}

// Miroir de MyVolunteerDeclarationOut backend (#1672) : déclarations faites par mon compte.
export interface MyVolunteerDeclarationOut extends MyVolunteerActionOut {
  athlete_id: number;
  athlete_nom: string;
  athlete_prenom: string;
}

// Miroir de SeasonValidationOut backend (#709).
export interface SeasonValidation {
  athlete_id: number;
  season: number;
  validated_by_user_id: number;
  validated_at: string;
}

// Les trois signaux du barème de validation (#709, FR-012).
export interface SeasonQuota {
  validated_count: number;
  has_volunteer_action: boolean;
  has_pending_volunteer_action: boolean;
  season_validated: boolean;
  quota_met: boolean;
  season: number;
  required_events: number;
}

/**
 * Corrections partielles (#117) — seuls les champs **présents** sont écrits.
 *
 * `event_date: null` est une mise à vide légitime et se distingue d'un champ
 * absent : c'est pourquoi ces types sont manipulés en `Partial<>`, jamais en
 * objets complets.
 */
export interface AdminCourseUpdate {
  name: string;
  event_date: string | null;
  event_type: string;
  is_relay: boolean;
}

export interface AdminAthleteUpdate {
  nom: string;
  prenom: string;
  birth_date: string | null;
  /** Club **actuel** : `null` retire le club, `""` est refusé par l'API (#439). */
  club: string | null;
}

/**
 * Un lancement de batch, vu de l'interface (#47).
 *
 * Les énumérations sont **en anglais**, comme le contrat : ce sont des valeurs
 * techniques, et le français d'affichage est produit par les composants. Les
 * traduire côté serveur figerait une traduction dans un contrat d'API.
 */
export interface BatchRun {
  id: number;
  label: string;
  state: "pending" | "running" | "completed";
  outcome: "success" | "failure" | "cancelled" | null;
  started_at: string;
  duration_s: number | null;
  triggered_by: "ui" | "visitor" | "schedule" | "manual";
  report_available: boolean;
  external_url: string;
}

/**
 * Le bilan — la charge `--json` de la CLI, telle quelle.
 *
 * Deux unités s'y côtoient, et l'affichage doit les nommer comme le fait le
 * rapport texte : `unique_supported`, `processed` et `errors` comptent des
 * **épreuves** ; `imported`, `updated` et `skipped` des **participants**.
 */
export interface BatchReport {
  unique_supported: number;
  processed: number;
  errors: number;
  imported: number;
  updated: number;
  skipped: number;
  rows_without_link?: number;
  ignored_by_host?: Record<string, number>;
  interrupted: boolean;
  failures: { url: string; label: string; message: string }[];
}

/** Les options d'une reprise filtrée. La base visée n'en fait pas partie. */
export interface RescrapeLaunch {
  mode: "rescrape";
  provider?: string;
  older_than?: number;
  limit?: number;
  dry_run?: boolean;
}

/** La réponse au lancement — sans identifiant d'exécution : le dispatch n'en rend aucun. */
export interface BatchLaunched {
  correlation_id: string;
  state: "pending";
  /** Renseignés au lancement depuis un fichier seulement. */
  epreuves?: number;
  ignored_by_host?: Record<string, number>;
}

/** Une colonne du fichier téléversé, telle que l'écran la présente. */
export interface ColumnPreview {
  index: number;
  header: string;
  /** Zéro sur une colonne d'hyperliens sans texte — c'est ce qui la rend visible. */
  link_count: number;
  samples: string[];
}

export interface SheetColumns {
  row_count: number;
  /** `null` quand aucune colonne ne porte de lien : l'écran le dit, il ne devine pas. */
  suggested_index: number | null;
  columns: ColumnPreview[];
}

/**
 * Composition des rôles (#115, écran #240).
 *
 * `code` est un identifiant technique **stable** — il traverse la base, un
 * renommage y laisserait des lignes inertes. `label` et `description` sont du
 * français d'affichage, écrits une seule fois, côté serveur
 * (`backend/app/core/permissions.py`) : les retraduire ici en ferait un second
 * lieu où le vocabulaire se décide.
 */
export interface Permission {
  code: string;
  label: string;
  description: string;
}

/**
 * Les pouvoirs d'une fonctionnalité, **dans l'ordre d'affichage du serveur**.
 *
 * Composer un rôle en cochant dans une liste plate de dix-huit codes techniques
 * est le geste qu'on veut éviter : ce regroupement est la feature. Ne pas le
 * ré-aplatir, ne pas le retrier.
 */
export interface PermissionGroup {
  feature: string;
  permissions: Permission[];
}

/**
 * Un rôle, sa composition et son nombre de porteurs.
 *
 * `stale_permissions` liste les codes présents en base mais absents de
 * l'inventaire — inertes, purgeables, jamais bloquants. Les séparer de
 * `permissions` est ce qui rend l'écran honnête : « ce rôle porte un code que
 * l'application ne connaît plus » se lit, « ce rôle porte 4 pouvoirs dont un
 * fantôme » ne se lit pas.
 */
export interface Role {
  id: number;
  organisation_id: number | null;
  slug: string;
  name: string;
  description: string;
  is_system: boolean;
  is_superuser: boolean;
  permissions: string[];
  stale_permissions: string[];
  holders: number;
}

/** Création d'un rôle. Le `slug` est fixé **une fois pour toutes**. */
export interface RoleCreate {
  slug: string;
  name: string;
  description?: string;
  permissions?: string[];
  is_superuser?: boolean;
}

/**
 * Modification d'un rôle. Tout est facultatif, et `permissions` **remplace**
 * l'ensemble — l'envoyer sans que la composition ait changé purgerait les codes
 * périmés en silence.
 *
 * **Ni `slug`, ni `is_system`, ni `holders`** : le schéma serveur est
 * `extra="forbid"`, un champ de trop rend 422 plutôt que d'être ignoré. Le type
 * l'interdit donc à la compilation, où l'erreur coûte le moins cher.
 */
export interface RoleUpdate {
  name?: string;
  description?: string;
  permissions?: string[];
  is_superuser?: boolean;
}

/**
 * Bilan d'une révocation d'urgence (#169).
 *
 * Deux unités, et chaque nom le dit : `sessions` compte des jetons coupés,
 * `accounts` les comptes qui en portaient au moins un — jamais tous ceux de la
 * base, sans quoi un geste dans le vide aurait l'air d'un geste utile.
 */
export interface SessionRevocation {
  sessions: number;
  accounts: number;
}

/** Corps de `POST /feedback` (#267) — route publique. */
export interface FeedbackCreate {
  type: "bug" | "feedback" | "retrait";
  title: string;
  body: string;
  page_url?: string | null;
  user_agent?: string | null;
  /** Champ caché du formulaire : jamais rempli par un visiteur humain. */
  honeypot?: string | null;
}

/** Réponse minimale de `POST /feedback` — identique en cas de honeypot. */
export interface FeedbackCreated {
  id: number;
  status: string;
}

/** Un retour utilisateur, tel que rendu à un pouvoir `feedback:read`. */
export interface Feedback {
  id: number;
  type: "bug" | "feedback" | "retrait";
  title: string;
  body: string;
  page_url: string | null;
  user_agent: string | null;
  status: "nouveau" | "en_cours" | "traite" | "ignore";
  github_url: string | null;
  created_at: string;
  email: string | null;
}

/**
 * `GET /admin/badge-counts` (#1385) : les pastilles du rail, par clé de
 * `nav.config.ts`. Une pastille que la session ne voit pas est absente.
 */
export type AdminBadgeCounts = Partial<
  Record<
    "quality" | "duplicates" | "providers" | "feedback" | "identities" | "members" | "volunteer" | "validation" | "member_requests",
    number
  >
>;

/**
 * Une ligne de `GET /admin/quality/providers` (#1366) : `anomalies` compte les
 * épreuves **non fiables** qui portent chaque code.
 */
export interface ProviderQuality {
  provider: string;
  course_count: number;
  unreliable_count: number;
  anomalies: Record<string, number>;
}

/**
 * `GET /admin/feedback/counts` — le nombre de signalements par statut (#500).
 * Les quatre statuts sont toujours présents, à zéro le cas échéant : la barre
 * de filtres affiche ses quatre entrées même sur une base vide.
 */
export interface FeedbackCounts {
  nouveau: number;
  en_cours: number;
  traite: number;
  ignore: number;
  total: number;
}

/** Corps de `PATCH /admin/feedback/{id}` — champs modifiés seulement. */
export interface FeedbackUpdate {
  status?: Feedback["status"];
  github_url?: string;
}

/** Une entrée du journal d'administration (#501). */
export interface AdminActionLogEntry {
  id: number;
  created_at: string;
  user_name: string;
  action: string;
  entity_type: string;
  entity_id: number;
  payload: Record<string, unknown> | null;
}

/** Une page du journal — `total` porte le compte plein, pas celui de la page. */
export interface AdminActionLogPage {
  entries: AdminActionLogEntry[];
  total: number;
}

/** Identité visée par une opposition (#334) : une fiche, ou un nom et un prénom. */
export type OppositionIdentity = { athlete_id: number } | { nom: string; prenom: string };

/** `POST /admin/oppositions/preview` : ce que l'application toucherait. */
export interface OppositionPreview {
  athletes: number;
  results: number;
  already_opposed: boolean;
}

export interface AdminOppositionPreview extends OppositionPreview {
  /** Fiches atteintes par une variante de fusion, sous un autre nom que celui saisi (#1905). */
  variant_athletes: string[];
}

/** Une opposition appliquée, sans aucun nom (#334). */
export interface Opposition {
  id: number;
  requested_on: string;
  applied_at: string;
  delay_days: number;
  overdue: boolean;
  applied_by_name: string | null;
  anonymised_count: number;
}

/** Licenciés du club par saison (#1202). */
export type ClubMemberLinkStatus = "auto" | "manual" | "unlinked" | "ambiguous";

/** Fiche entre lesquelles trancher, avec son dernier résultat et le club publié dessus. */
export interface ClubMemberCandidate {
  athlete_id: number;
  nom: string;
  prenom: string;
  course_name: string | null;
  event_date: string | null;
  club: string | null;
}

export interface ClubMember {
  id: number;
  season: number;
  licence_id: string | null;
  nom: string;
  prenom: string;
  gender: string;
  athlete_id: number | null;
  link_status: ClubMemberLinkStatus;
  source: "fftri" | "file";
  /** Vide sauf pour un licencié `ambiguous`, ou `unlinked` avec une fiche possible. */
  candidates: ClubMemberCandidate[];
}

export interface MembersSyncReport {
  season: number;
  total: number;
  linked: number;
  unlinked: number;
  ambiguous: number;
}

export interface ClubMembersSeason extends MembersSyncReport {
  seasons: number[];
  members: ClubMember[];
}

/** Adresses d'adhérents par saison (#1334). */
export interface MemberEmail {
  id: number;
  email: string;
  season: number;
  source: "import" | "manual";
  created_at: string;
}

export interface MemberEmailsSeason {
  season: number;
  /** Saison qui compte aujourd'hui : l'en cours si elle a une entrée, sinon la précédente. */
  counting_season: number;
  seasons: number[];
  entries: MemberEmail[];
}

export interface MemberEmailsImportReport {
  season: number;
  added: number;
  removed: number;
  unchanged: number;
  ignored: number;
}

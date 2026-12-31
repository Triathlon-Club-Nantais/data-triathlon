import type { Gender } from "@/lib/scope";
import { purgeCourseCache } from "@/lib/api/course-cache";
import { toQuery } from "@/lib/api/query";
import type {
  AdminActionLogPage,
  AdminAthlete,
  AthleteAliasList,
  AthleteMergeImpact,
  ConfirmedIdentityClub,
  DismissedIdentityCase,
  IgnoredCourseDuplicate,
  IgnoredIdentityPair,
  IdentityClubConfirmResult,
  IdentityPairIgnoreResult,
  IdentityReviewList,
  AdminAthleteUpdate,
  Opposition,
  OppositionIdentity,
  AdminOppositionPreview,
  OppositionPreview,
  AdminCourseUpdate,
  AdminUser,
  AdminVolunteerActionOut,
  AllowedEmail,
  AthleteBrief,
  AthleteDetail,
  AthleteSearchResult,
  AuthMethod,
  BatchLaunched,
  BatchReport,
  BatchRun,
  BenevoleAccessConfig,
  BenevoleAccessGenerated,
  ClubAlias,
  ClubAliasList,
  ClubMember,
  ClubMembersSeason,
  MembersSyncReport,
  MemberEmail,
  AccountIdentity,
  AthleteClaim,
  AthleteClaimReview,
  MemberRequest,
  MemberRequestInput,
  PublicPageSettings,
  PublicPageSettingsWrite,
  SeasonGoal,
  SeasonGoalWrite,
  Teammate,
  AthleteLink,
  MemberRequestReview,
  ResultClaim,
  ResultClaimReview,
  TeamResult,
  MemberEmailsImportReport,
  MemberEmailsSeason,
  CounterScope,
  CounterScopeEntry,
  CourseBrief,
  CourseDeletionImpact,
  CourseDetail,
  CourseMergeImpact,
  CourseMergeResult,
  CourseQuery,
  CourseReliability,
  CourseSource,
  ClubBestTime,
  ClubPodiums,
  ClubRosterRank,
  ClubSplitMedians,
  CourseSummary,
  CoursesWipeImpact,
  CoursesWipeResult,
  DuplicateCandidateList,
  DuplicateIgnoreResult,
  Coach,
  TrainingSession,
  TrainingSessionDetail,
  EventPage,
  Feedback,
  FeedbackCounts,
  AdminBadgeCounts,
  ProviderQuality,
  FeedbackCreate,
  FeedbackCreated,
  FeedbackUpdate,
  GeoEvent,
  Group,
  GroupDetail,
  Participation,
  ParticipationFilters,
  ParticipationSubmitted,
  ManualWorkImpact,
  ParticipationsWipeImpact,
  ParticipationsWipeResult,
  PendingProvider,
  PermissionGroup,
  Profile,
  ProfileDetail,
  TrainingGroup,
  TrainingGroupDetail,
  TrainingRecurrence,
  TrainingRecurrenceInput,
  RescrapeLaunch,
  Role,
  RoleCreate,
  RoleUpdate,
  ScopeKind,
  ScrapedPreview,
  Season,
  SessionRevocation,
  SessionUser,
  SheetColumns,
  SiteAccessConfig,
  SiteAccessGenerated,
  SeasonQuota,
  SeasonValidation,
  PublishedMatch,
  ValidationQueueHistory,
  MyVolunteerActionOut,
  MyVolunteerDeclarationOut,
  VolunteerActionSelfCreate,
  VolunteerActionSelfOut,
} from "@/lib/types";

const BASE = "/api/v1";

/**
 * Erreur d'API porteuse de son statut HTTP.
 *
 * Sans lui, un 401 était indiscernable d'un 500 : les deux arrivaient en `Error`
 * nu. La session en dépend — « pas connecté » est un état normal de la page, pas
 * une panne à signaler. Reste une `Error`, donc rien de l'existant ne change.
 *
 * `retryAfter` (secondes) ne vaut que pour un 429 : le plafond de débit
 * (`deps.py`) renvoie l'attente restante en en-tête `Retry-After`, et sans elle
 * un écran ne peut que dire « réessayez plus tard » là où il pourrait décompter.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly retryAfter: number | null;
  /** Refus par champ d'un 422 de validation (#1019), vide sinon. */
  readonly fieldErrors: Record<string, FieldError>;
  /** Discriminant du serveur entre deux refus au même statut (#877), `null` sinon. */
  readonly code: string | null;
  /** Champs additifs du corps d'erreur (#908 : `conflicting_athlete_id` d'un renommage refusé). */
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    message: string,
    retryAfter: number | null = null,
    fieldErrors: Record<string, FieldError> = {},
    code: string | null = null,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
    this.fieldErrors = fieldErrors;
    this.code = code;
    this.details = details;
  }
}

/** Un champ refusé par la validation Pydantic : son `type` et son message. */
export type FieldError = { type: string; message: string };

/**
 * Le `detail` d'un 422 Pydantic, rangé par champ (`loc` = `["body", "<champ>"]`).
 * Le message reste celui du serveur, préfixe « Value error, » retiré : il porte
 * alors le français d'un validateur maison. Le formulaire qui connaît ses
 * champs traduit les types génériques, que Pydantic rédige en anglais.
 */
export function champsEnErreur(detail: unknown): Record<string, FieldError> {
  if (!Array.isArray(detail)) return {};
  const champs: Record<string, FieldError> = {};
  for (const item of detail) {
    if (typeof item !== "object" || item === null) continue;
    const { loc, type, msg } = item as { loc?: unknown; type?: unknown; msg?: unknown };
    const champ = Array.isArray(loc) ? loc.find((p) => typeof p === "string" && p !== "body") : undefined;
    if (typeof champ !== "string" || champ in champs) continue;
    champs[champ] = {
      type: typeof type === "string" ? type : "",
      message: typeof msg === "string" ? msg.replace(/^Value error, /, "") : "",
    };
  }
  return champs;
}

/**
 * Le `detail` d'une réponse d'erreur, ramené à une chaîne affichable.
 *
 * Les `DomainError` du backend rendent `{"detail": "<français>"}` et se
 * réaffichent verbatim. Mais la validation Pydantic, elle, rend une **liste**
 * d'objets `{loc, msg, …}` : passée telle quelle à `new Error(message)`, elle
 * s'affichait « [object Object] » dans un toast. Le cas est atteignable sur
 * toute route à contrainte de champ ou `extra="forbid"`.
 */
export function messageDErreur(detail: unknown, repli: string): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        typeof item === "object" && item !== null && "msg" in item
          ? String((item as { msg: unknown }).msg).replace(/^Value error, /, "")
          : null,
      )
      .filter(Boolean);
    if (messages.length) return messages.join(" · ");
  }
  return repli || "Erreur réseau";
}

/** Attente en secondes annoncée par `Retry-After`, ou `null` si absente ou
 *  donnée en date (le plafond de débit n'envoie que des secondes). */
export function attenteRetryAfter(res: Response): number | null {
  const attente = Number(res.headers.get("Retry-After") ?? Number.NaN);
  return Number.isFinite(attente) && attente > 0 ? attente : null;
}

/** Repli d'un 5xx sans `detail` lisible : en HTTP/2, `statusText` est vide et
 *  « Erreur réseau » accusait la connexion du visiteur à tort (#1045). */
const SERVICE_INDISPONIBLE = "Le service est momentanément indisponible. Réessayez dans un instant.";
const ERREUR_RESEAU = "Erreur réseau : vérifiez votre connexion puis réessayez.";

async function erreurDeReponse(res: Response): Promise<ApiError> {
  const repli = res.status >= 500 ? SERVICE_INDISPONIBLE : res.statusText;
  const err = await res.json().catch(() => ({ detail: null }));
  return new ApiError(
    res.status,
    messageDErreur(err.detail, repli),
    res.status === 429 ? attenteRetryAfter(res) : null,
    res.status === 422 ? champsEnErreur(err.detail) : {},
    typeof err.code === "string" ? err.code : null,
    err && typeof err === "object" ? err : {},
  );
}

/** `fetch` rejette une `TypeError` sur coupure réseau, dont le message est
 *  celui du navigateur, en anglais : elle devient une `ApiError` de statut 0. */
async function envoyer(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch (erreur) {
    if (erreur instanceof TypeError) throw new ApiError(0, ERREUR_RESEAU);
    throw erreur;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await envoyer(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers ?? {}) },
    ...options,
  });
  if (!res.ok) throw await erreurDeReponse(res);
  if (options.method && options.method !== "GET") await purgeCourseCache();
  if (res.status === 204) return null as T;
  return res.json() as Promise<T>;
}

/**
 * Envoi multipart — **distinct** de `request()`, et il doit le rester.
 *
 * `request()` pose `Content-Type: application/json` sur toutes ses requêtes.
 * Sur un `FormData`, cet en-tête empêche le navigateur d'écrire la frontière
 * (`boundary=…`) qu'il génère, et le serveur ne sait plus découper le corps :
 * le fichier arrive vide, sans qu'aucune erreur ne le dise. On ne pose donc
 * **aucun** `Content-Type` ici — c'est au navigateur de le composer.
 */
async function upload<T>(path: string, form: FormData): Promise<T> {
  const res = await envoyer(`${BASE}${path}`, { method: "POST", body: form });
  if (!res.ok) throw await erreurDeReponse(res);
  await purgeCourseCache();
  return res.json() as Promise<T>;
}

/** Réponse de `GET /scrape/detect` — le contrat, écrit **une seule fois**.
 *
 *  `ProviderDetector` le relaie tel quel à son parent, `TcnScrapeForm` en tire
 *  la portée de l'import : la forme était déclarée dans les trois fichiers, la
 *  plus étroite (`{provider, supported}`) rabotant au passage les deux champs
 *  de #698 pour qui lisait celle-là. Un champ ajouté ici arrive désormais
 *  partout, ou nulle part.
 *
 *  `fanout`/`default_single_heat` sont optionnels : c'est un contrat `/api/v1`
 *  publié, et le front doit rester lisible face à un backend antérieur à #698.
 */
export type DetectedProvider = {
  provider: string;
  supported: boolean;
  /** Le provider fan-oute-t-il, et la bascule a-t-elle un sens sur **cette**
   *  URL ? `false` aussi quand le backend sait que le choix serait ignoré
   *  (URL BreizhChrono fixant déjà un heat). */
  fanout?: boolean;
  /** Ce que le backend recommande de pré-cocher — jamais recalculé ici. */
  default_single_heat?: boolean;
};

export const apiClient = {
  // `supported` vient du registre backend : le front ne tient aucune liste de
  // providers (la sienne avait divergé, cf. ProviderDetector).
  detectProvider: (url: string) =>
    request<DetectedProvider>(`/scrape/detect${toQuery({ url })}`),

  // Même registre, même ordre de détection : le sélecteur de fournisseur du
  // batch ne peut donc proposer que des noms que le lancement accepte.
  listProviders: () =>
    request<{ providers: string[] }>("/scrape/providers").then((r) => r.providers),

  saveParticipation: (data: Partial<ScrapedPreview>) =>
    request<ParticipationSubmitted>("/participations", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  listParticipations: (filters: ParticipationFilters = {}) =>
    request<Participation[]>(`/participations${toQuery(filters as Record<string, unknown>)}`),

  // Liste complète des podiums, chargée au dépliage de `PodiumsList` : `/club`
  // n'en transporte que l'aperçu (#1354).
  getClubPodiums: (
    opts: { federal_only?: boolean; seasons?: number[]; gender?: Gender; rank_type?: keyof ClubPodiums } = {},
  ) =>
    request<ClubPodiums>(`/club/podiums${toQuery(opts as Record<string, unknown>)}`),
  /** Meilleurs temps du club sur un segment (#1960) ; au total, la page les charge côté serveur. */
  getClubBestTimes: (opts: { segment: "swim" | "bike" | "run"; season?: number; federal_only?: boolean }) =>
    request<ClubBestTime[]>(`/club/best-times${toQuery(opts as Record<string, unknown>)}`),
  getClubSplitMedians: (opts: { event_type: string; federal_only?: boolean; seasons?: number[] }) =>
    request<ClubSplitMedians>(`/club/split-medians${toQuery(opts as Record<string, unknown>)}`),
  // Rang exact d'un athlète dans le roster club, au-delà de l'aperçu de 12
  // (#504, #641) — appelé côté client, jamais transporté dans la page
  // (`RosterApercu`, seul appelant, ne le demande que si l'athlète retenu en
  // sort). `null` sur 404 : hors roster est un état normal, pas une panne.
  getClubRosterRank: async (
    athleteId: number,
    opts: { federal_only?: boolean; seasons?: number[]; gender?: "M" | "F" } = {},
  ): Promise<ClubRosterRank | null> => {
    try {
      return await request<ClubRosterRank>(
        `/club/roster/rank/${athleteId}${toQuery(opts as Record<string, unknown>)}`,
      );
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },

  // Premier appel navigateur de cette route : `/athletes/{id}` n'était jusqu'ici
  // lu que par le rendu serveur de la fiche athlète. Mon espace (#1695)
  // l'appelle côté client pour les records et les paliers de la carrière.
  getAthlete: (
    id: number,
    filters: { seasons?: string; federal_only?: boolean } = {},
  ) => request<AthleteDetail>(`/athletes/${id}${toQuery(filters)}`),

  // Palette ⌘K (#484) — distincte de `listParticipations` : interroge les
  // athlètes directement (classés par pertinence côté backend), plus
  // l'agrégation de participations plafonnée à 100 lignes qui pouvait faire
  // disparaître un athlète peu couru sur un patronyme fréquent.
  searchAthletes: (q: string, limit = 13) =>
    request<AthleteSearchResult[]>(`/athletes/search${toQuery({ q, limit })}`),

  // Route du router public, et non `/admin/…` : elle y était déjà avant #439,
  // gardée par `participations:delete` (#115). La déplacer casserait un contrat
  // `/api/v1` publié pour un simple rangement (Principe IV).
  deleteParticipation: (id: number) =>
    request<null>(`/participations/${id}`, { method: "DELETE" }),

  getCourse: (id: number, opts: CourseQuery = {}) =>
    request<CourseDetail>(`/courses/${id}${toQuery(opts as Record<string, unknown>)}`),
  getCourseSummary: (id: number) => request<CourseSummary>(`/courses/${id}/summary`),
  getCourseSources: (id: number) => request<CourseSource[]>(`/courses/${id}/sources`),

  listEvents: (filters: ParticipationFilters = {}) =>
    request<EventPage>(`/courses/events${toQuery(filters as Record<string, unknown>)}`),

  // Version courante du backend — sert au footer du layout (#134) qui compare
  // avec `process.env.NEXT_PUBLIC_APP_VERSION` pour détecter les mismatches.
  getVersion: () => request<{ version: string }>("/version"),

  listSeasons: (opts: { scope?: string; federal_only?: boolean } = {}) =>
    request<Season[]>(`/stats/seasons${toQuery(opts)}`),
  getEventsGeo: (opts: { scope?: string; federal_only?: boolean; seasons?: number[] } = {}) =>
    request<GeoEvent[]>(`/stats/events-geo${toQuery(opts)}`),

  // ── Authentification (#114) ────────────────────────────────────────────────
  // Aucune méthode de connexion n'est codée en dur ici : l'écran de connexion
  // se construit à partir de ce que le backend déclare (FR-031).
  listAuthMethods: () => request<AuthMethod[]>("/auth/methods"),
  getSession: () => request<SessionUser>("/auth/me"),
  logout: () => request<null>("/auth/logout", { method: "POST" }),
  deleteAccount: () => request<null>("/auth/me", { method: "DELETE" }),
  getMyIdentities: () => request<AccountIdentity[]>("/auth/me/identities"),

  // ── Administration des données (#117) ──────────────────────────────────────
  // Six ressources, six pouvoirs distincts côté serveur : l'écran ne fait que
  // cacher ce qu'il ne peut pas faire, il n'autorise rien.
  listCourses: (
    opts: {
      // Filtre exact par identifiant d'épreuve (#718).
      id?: string;
      name?: string;
      event_type?: string;
      date_from?: string;
      date_to?: string;
      // `true` seul, jamais `false` : `toQuery` sérialise tout ce qui n'est ni
      // `undefined`, ni `null`, ni `""` — un `false` partirait en
      // `?unreliable=false` et brouillerait les clés de cache pour rien.
      unreliable?: true;
      // La file telle que la compte sa pastille : sans avis humain (#1232).
      awaiting_review?: true;
      event_type_to_review?: true;
      page?: number;
      page_size?: number;
    } = {},
  ) => request<CourseBrief[]>(`/courses${toQuery(opts)}`),
  countCourses: (
    opts: {
      id?: string;
      name?: string;
      event_type?: string;
      date_from?: string;
      date_to?: string;
      unreliable?: true;
      awaiting_review?: true;
      event_type_to_review?: true;
    } = {},
  ) => request<{ total: number }>(`/courses/count${toQuery(opts)}`),
  getCourseDeletionImpact: (id: number) =>
    request<CourseDeletionImpact>(`/admin/courses/${id}/deletion-impact`),
  deleteCourse: (id: number) =>
    request<null>(`/admin/courses/${id}`, { method: "DELETE" }),
  // Source inactive uniquement — l'active est refusée côté serveur (#739).
  deleteCourseSource: (courseId: number, sourceId: number) =>
    request<null>(`/admin/courses/${courseId}/sources/${sourceId}`, { method: "DELETE" }),

  // ── Purge totale des résultats (#384) ──────────────────────────────────────
  // `participations:wipe_all`. Vide `participations` entièrement ; `courses`
  // et `course_sources` restent intacts — c'est ce qui permet un rescrape
  // immédiat sans tout réimporter depuis les URLs sources.
  getParticipationsWipeImpact: () =>
    request<ParticipationsWipeImpact>("/admin/participations/wipe-impact"),
  // Rend le décompte réel depuis #501 — la route ne rendait qu'un 204 vide.
  wipeAllParticipations: () =>
    request<ParticipationsWipeResult>("/admin/participations", { method: "DELETE" }),

  // ── Purge totale des épreuves (#384, suite) ─────────────────────────────────
  // `courses:wipe_all`. Strictement plus destructeur que ci-dessus : les
  // épreuves elles-mêmes et leurs sources disparaissent aussi.
  getCoursesWipeImpact: () => request<CoursesWipeImpact>("/admin/courses/wipe-impact"),
  wipeAllCourses: () =>
    request<CoursesWipeResult>("/admin/courses", { method: "DELETE" }),

  updateCourse: (id: number, champs: Partial<AdminCourseUpdate>) =>
    request<CourseBrief>(`/admin/courses/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),

  // ── Journal d'administration (#501) ─────────────────────────────────────────
  getActionLog: (page: number, pageSize: number) =>
    request<AdminActionLogPage>(`/admin/action-log${toQuery({ page, page_size: pageSize })}`),

  // ── Revalidation qualité (#119) ────────────────────────────────────────────
  // `quality:override`. `reliability_override: null` **lève** l'avis humain et
  // fait reprendre le verdict calculé ; `notes` motive la décision au journal.
  setCourseReliability: (
    id: number,
    body: { reliability_override: boolean | null; notes?: string },
  ) =>
    request<CourseReliability>(`/admin/courses/${id}/reliability`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  getSwitchSourceImpact: (courseId: number) =>
    request<ManualWorkImpact>(`/admin/courses/${courseId}/sources/switch-impact`),
  // Bascule de la source active (#285) : flux SSE depuis #624
  // (`switchSourceEventStream`, `lib/api/sse.ts`) — plus un appel `request()`
  // classique, le remplacement peut durer plusieurs dizaines de secondes sur
  // une épreuve fan-out.
  listCourseDuplicates: () => request<DuplicateCandidateList>("/admin/courses/duplicates"),
  getCourseMergeImpact: (courseId: number, absorbedId: number) =>
    request<CourseMergeImpact>(
      `/admin/courses/${courseId}/merge-impact${toQuery({ absorbed_id: absorbedId })}`,
    ),
  /** Ne re-scrape rien (#287) : la cible garde son classement, l'absorbée est détruite. */
  mergeCourses: (courseId: number, absorbedId: number) =>
    request<CourseMergeResult>(`/admin/courses/${courseId}/merge`, {
      method: "POST",
      body: JSON.stringify({ absorbed_id: absorbedId }),
    }),
  /** Écarte une paire suspecte (#754) : elle ne revient plus dans la liste ci-dessus. */
  ignoreCourseDuplicate: (courseIdA: number, courseIdB: number) =>
    request<DuplicateIgnoreResult>("/admin/courses/duplicates/ignore", {
      method: "POST",
      body: JSON.stringify({ course_id_a: courseIdA, course_id_b: courseIdB }),
    }),
  listIgnoredCourseDuplicates: () =>
    request<{ pairs: IgnoredCourseDuplicate[] }>("/admin/courses/duplicates/ignored"),
  unignoreCourseDuplicate: (pairId: number) =>
    request<void>(`/admin/courses/duplicates/ignored/${pairId}`, { method: "DELETE" }),
  /** Ce que la fusion de `absorbedId` dans `keptId` ferait, sans rien écrire (#908). */
  getAthleteMergeImpact: (keptId: number, absorbedId: number) =>
    request<AthleteMergeImpact>(
      `/admin/athletes/${keptId}/merge-impact${toQuery({ absorbed_id: absorbedId })}`,
    ),
  /** Absorbe `absorbedId` dans `keptId` ; rend la fiche conservée (#908). */
  mergeAthletes: (keptId: number, absorbedId: number) =>
    request<AdminAthlete>(`/admin/athletes/${keptId}/merge`, {
      method: "POST",
      body: JSON.stringify({ absorbed_id: absorbedId }),
    }),
  /** Sépare des résultats vers une nouvelle fiche d'homonyme ; rend cette fiche (#1209). */
  detachParticipations: (athleteId: number, participationIds: number[]) =>
    request<AdminAthlete>(`/admin/athletes/${athleteId}/detach`, {
      method: "POST",
      body: JSON.stringify({ participation_ids: participationIds }),
    }),
  /** Les variantes de graphie d'une fiche, que l'import lui rattache (#1242). */
  listAthleteAliases: (athleteId: number) =>
    request<AthleteAliasList>(`/admin/athletes/${athleteId}/aliases`),
  removeAthleteAlias: (athleteId: number, aliasId: number) =>
    request<void>(`/admin/athletes/${athleteId}/aliases/${aliasId}`, { method: "DELETE" }),
  listIdentityReview: () => request<IdentityReviewList>("/admin/identity-review"),
  ignoreIdentityPair: (athleteIdA: number, athleteIdB: number) =>
    request<IdentityPairIgnoreResult>("/admin/identity-review/ignore", {
      method: "POST",
      body: JSON.stringify({ athlete_id_a: athleteIdA, athlete_id_b: athleteIdB }),
    }),
  confirmIdentityClub: (athleteId: number, clubKey: string) =>
    request<IdentityClubConfirmResult>("/admin/identity-review/confirm-club", {
      method: "POST",
      body: JSON.stringify({ athlete_id: athleteId, club_key: clubKey }),
    }),
  dismissIdentityCase: (athleteId: number, reason: "same_course_bibs") =>
    request<{ athlete_id: number; reason: string; dismissed_at: string }>("/admin/identity-review/dismiss", {
      method: "POST",
      body: JSON.stringify({ athlete_id: athleteId, reason }),
    }),
  listDismissedIdentityCases: () =>
    request<{ cases: DismissedIdentityCase[] }>("/admin/identity-review/dismissed"),
  undismissIdentityCase: (caseId: number) =>
    request<void>(`/admin/identity-review/dismissed/${caseId}`, { method: "DELETE" }),
  listIgnoredIdentityPairs: () =>
    request<{ pairs: IgnoredIdentityPair[] }>("/admin/identity-review/ignored"),
  unignoreIdentityPair: (pairId: number) =>
    request<void>(`/admin/identity-review/ignored/${pairId}`, { method: "DELETE" }),
  listConfirmedIdentityClubs: () =>
    request<{ clubs: ConfirmedIdentityClub[] }>("/admin/identity-review/confirmed-clubs"),
  unconfirmIdentityClub: (knownId: number) =>
    request<void>(`/admin/identity-review/confirmed-clubs/${knownId}`, { method: "DELETE" }),
  updateAthlete: (id: number, champs: Partial<AdminAthleteUpdate>) =>
    request<AdminAthlete>(`/admin/athletes/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  getAthleteAdmin: (id: number) => request<AdminAthlete>(`/admin/athletes/${id}`),
  // Droit d'opposition (#334), pouvoir `oppositions:manage`.
  listOppositions: () => request<Opposition[]>("/admin/oppositions"),
  previewOpposition: (identity: OppositionIdentity) =>
    request<AdminOppositionPreview>("/admin/oppositions/preview", {
      method: "POST",
      body: JSON.stringify(identity),
    }),
  applyOpposition: (body: OppositionIdentity & { requested_on: string }) =>
    request<Opposition>("/admin/oppositions", { method: "POST", body: JSON.stringify(body) }),
  searchAthletesAdmin: (search: string) =>
    request<AdminAthlete[]>(`/admin/athletes${toQuery({ search })}`),
  reassignParticipation: (participationId: number, athleteId: number) =>
    request<Participation>(`/admin/participations/${participationId}/reassign`, {
      method: "POST",
      body: JSON.stringify({ athlete_id: athleteId }),
    }),
  /** Un équipier est une fiche (`id`) ou, faute de fiche, un nom et un prénom (#894). */
  setParticipationTeammates: (
    participationId: number,
    equipiers: (number | { athlete_name: string; athlete_firstname: string })[],
  ) =>
    request<Participation>(`/admin/participations/${participationId}/teammates`, {
      method: "PUT",
      body: JSON.stringify({
        teammates: equipiers.map((e) => (typeof e === "number" ? { athlete_id: e } : e)),
      }),
    }),
  getSeasonQuota: (athleteId: number, season: number) =>
    request<SeasonQuota>(`/admin/athletes/${athleteId}/season-quota${toQuery({ season })}`),
  listValidatedVolunteerActions: (athleteId: number) =>
    request<AdminVolunteerActionOut[]>(`/admin/athletes/${athleteId}/volunteer-actions/validated`),
  validateSeason: (athleteId: number, season: number) =>
    request<SeasonValidation>(`/admin/athletes/${athleteId}/season-validations`, {
      method: "POST",
      body: JSON.stringify({ season }),
    }),
  unvalidateSeason: (athleteId: number, season: number) =>
    request<void>(`/admin/athletes/${athleteId}/season-validations/${season}`, {
      method: "DELETE",
    }),

  listPendingProviders: () =>
    request<PendingProvider[]>("/admin/pending-providers"),
  // Les pastilles du rail (#1385) : seules celles que la session voit.
  getAdminBadgeCounts: () => request<AdminBadgeCounts>("/admin/badge-counts"),
  getProviderQuality: () => request<ProviderQuality[]>("/admin/quality/providers"),
  reportPendingProvider: (url: string) =>
    request<PendingProvider>("/admin/pending-providers", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  markProviderHandled: (id: number) =>
    request<null>(`/admin/pending-providers/${id}`, { method: "DELETE" }),

  // ── Accès au back-office (#170) ────────────────────────────────────────────
  // Les trois gestes exigent le pouvoir `allowed_emails:manage` ; un anonyme
  // obtient 401 et jamais la liste.
  listAllowedEmails: () => request<AllowedEmail[]>("/admin/allowed-emails"),
  // `roleId` omis (`undefined`) ≠ `null` : le premier laisse le rôle posé
  // intact, le second le **lève**. Le backend ne les distingue que par la
  // présence de la clé, et le second exige `roles:assign`.
  addAllowedEmail: (email: string, roleId?: number | null) =>
    request<AllowedEmail>("/admin/allowed-emails", {
      method: "POST",
      body: JSON.stringify(
        roleId === undefined ? { email } : { email, role_id: roleId },
      ),
    }),
  removeAllowedEmail: (id: number) =>
    request<null>(`/admin/allowed-emails/${id}`, { method: "DELETE" }),

  // ── Rôles des utilisateurs (#115) ──────────────────────────────────────────
  // Trois pouvoirs distincts : `users:read` pour la liste, `roles:read` pour
  // l'inventaire, `roles:assign` pour les deux écritures. `organisation_id` est
  // omis : le backend retombe sur le seul club en base.
  listAdminUsers: () => request<AdminUser[]>("/admin/users"),
  listRoles: () => request<Role[]>("/admin/roles"),
  grantRole: (userId: number, roleId: number) =>
    request<AdminUser>(`/admin/users/${userId}/roles`, {
      method: "POST",
      body: JSON.stringify({ role_id: roleId }),
    }),
  revokeRole: (userId: number, roleId: number) =>
    request<null>(`/admin/users/${userId}/roles/${roleId}`, { method: "DELETE" }),

  // ── Batches (#47) ──────────────────────────────────────────────────────────
  // Deux pouvoirs : `batch:run` pour le lancement, `batch:read` pour le suivi.
  // La base visée n'est **jamais** envoyée — elle vient du réglage de
  // l'instance, et le backend refuse en 422 un `target` reçu du client.
  launchBatch: (options: RescrapeLaunch) =>
    request<BatchLaunched>("/admin/batches", {
      method: "POST",
      body: JSON.stringify(options),
    }),
  listBatchRuns: (limit = 20) =>
    request<BatchRun[]>(`/admin/batches${toQuery({ limit })}`),
  getBatchReport: (runId: number) =>
    request<BatchReport>(`/admin/batches/${runId}/report`),
  // Le fichier fait **deux** allers : le navigateur le garde entre les deux, il
  // n'est jamais stocké côté serveur (FR-011).
  readSheetColumns: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return upload<SheetColumns>("/admin/sheets/columns", form);
  },
  launchBatchFromFile: (file: File, urlColumn: number, dryRun: boolean) => {
    const form = new FormData();
    form.append("file", file);
    form.append("url_column", String(urlColumn));
    form.append("dry_run", String(dryRun));
    return upload<BatchLaunched>("/admin/batches/from-file", form);
  },
  // ── Groupes d'appartenance (#197) ──────────────────────────────────────────
  // Trois pouvoirs : `groups:read` pour les deux lectures, `groups:write` pour
  // le cycle de vie du groupe, `groups:assign` pour sa composition. `slug` n'est
  // pas modifiable — le soumettre à `PATCH` rend 422, jamais un renommage
  // silencieux.
  listGroups: () => request<Group[]>("/admin/groups"),
  getGroup: (id: number) => request<GroupDetail>(`/admin/groups/${id}`),
  createGroup: (body: { slug: string; name: string; description: string }) =>
    request<GroupDetail>("/admin/groups", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateGroup: (id: number, champs: { name?: string; description?: string }) =>
    request<GroupDetail>(`/admin/groups/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  deleteGroup: (id: number) =>
    request<null>(`/admin/groups/${id}`, { method: "DELETE" }),
  addGroupMember: (groupId: number, userId: number) =>
    request<GroupDetail>(`/admin/groups/${groupId}/members`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    }),
  removeGroupMember: (groupId: number, userId: number) =>
    request<null>(`/admin/groups/${groupId}/members/${userId}`, { method: "DELETE" }),
  // ── Calendrier des entraînements jeunes (#868, epic #863) ─────────────────
  // Lecture sous `jeunes:read`, écriture sous `jeunes:write` — deux pouvoirs
  // réellement distincts (cf. `contracts/api.md` de la feature).
  listTrainingSessions: (filtre?: { profileId: number; date: string }) =>
    request<TrainingSession[]>(
      `/admin/training-sessions${toQuery(filtre ? { profile_id: filtre.profileId, date: filtre.date } : {})}`,
    ),
  listTrainingCoaches: () => request<Coach[]>("/admin/training-coaches"),
  getTrainingSession: (id: number) =>
    request<TrainingSessionDetail>(`/admin/training-sessions/${id}`),
  createTrainingSession: (body: {
    date: string;
    start_time?: string | null;
    location?: string | null;
    session_type?: string | null;
    group_ids?: number[];
    coach_ids?: number[];
  }) =>
    request<TrainingSessionDetail>("/admin/training-sessions", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateTrainingSession: (
    id: number,
    champs: {
      date?: string;
      start_time?: string | null;
      location?: string | null;
      session_type?: string | null;
      note?: string;
      group_ids?: number[];
      coach_ids?: number[];
    }
  ) =>
    request<TrainingSessionDetail>(`/admin/training-sessions/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  deleteTrainingSession: (id: number) =>
    request<null>(`/admin/training-sessions/${id}`, { method: "DELETE" }),
  // `present` (#869) pointe le jeune au même geste que son inscription —
  // optionnel, patron de `body.present` côté backend (`ParticipantAdd`).
  addTrainingParticipant: (sessionId: number, profileId: number, present?: boolean) =>
    request<TrainingSessionDetail>(`/admin/training-sessions/${sessionId}/participants`, {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId, present }),
    }),
  removeTrainingParticipant: (sessionId: number, profileId: number) =>
    request<null>(
      `/admin/training-sessions/${sessionId}/participants/${profileId}`,
      { method: "DELETE" }
    ),
  // ── Appel de présence (#869, epic #863) ─────────────────────────────────
  setTrainingParticipantPresence: (sessionId: number, profileId: number, present: boolean) =>
    request<TrainingSessionDetail>(
      `/admin/training-sessions/${sessionId}/participants/${profileId}/presence`,
      { method: "PATCH", body: JSON.stringify({ present }) }
    ),
  // ── Groupes d'entraînement et récurrences (#1291) ──────────────────────────
  listTrainingGroups: () => request<TrainingGroup[]>("/admin/training-groups"),
  getTrainingGroup: (id: number) => request<TrainingGroupDetail>(`/admin/training-groups/${id}`),
  createTrainingGroup: (name: string) =>
    request<TrainingGroupDetail>("/admin/training-groups", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  renameTrainingGroup: (id: number, name: string) =>
    request<TrainingGroupDetail>(`/admin/training-groups/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  deleteTrainingGroup: (id: number) =>
    request<null>(`/admin/training-groups/${id}`, { method: "DELETE" }),
  addTrainingGroupMember: (groupId: number, profileId: number) =>
    request<TrainingGroupDetail>(`/admin/training-groups/${groupId}/members`, {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId }),
    }),
  removeTrainingGroupMember: (groupId: number, profileId: number) =>
    request<TrainingGroupDetail>(`/admin/training-groups/${groupId}/members/${profileId}`, {
      method: "DELETE",
    }),
  listTrainingRecurrences: () => request<TrainingRecurrence[]>("/admin/training-recurrences"),
  previewTrainingRecurrence: (body: TrainingRecurrenceInput) =>
    request<{ occurrence_count: number; dates: string[] }>("/admin/training-recurrences/preview", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createTrainingRecurrence: (body: TrainingRecurrenceInput) =>
    request<TrainingRecurrence & { created_session_count: number }>("/admin/training-recurrences", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateTrainingRecurrence: (id: number, champs: Partial<TrainingRecurrenceInput>) =>
    request<TrainingRecurrence>(`/admin/training-recurrences/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  deleteTrainingRecurrence: (id: number) =>
    request<{ deleted_session_count: number; kept_session_count: number }>(
      `/admin/training-recurrences/${id}`,
      { method: "DELETE" },
    ),
  // ── Profils individuels (#867, epic #863) ──────────────────────────────────
  // Schéma générique côté backend ; `jeunes:read` pour les deux lectures,
  // `jeunes:write` pour la création, la modification et le journal de bord.
  listProfiles: () => request<Profile[]>("/admin/profiles"),
  getProfile: (id: number) => request<ProfileDetail>(`/admin/profiles/${id}`),
  createProfile: (body: {
    first_name: string;
    last_name: string;
    birth_date?: string | null;
    emergency_contact?: string;
    notes?: string;
  }) =>
    request<ProfileDetail>("/admin/profiles", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateProfile: (
    id: number,
    champs: {
      first_name?: string;
      last_name?: string;
      birth_date?: string | null;
      emergency_contact?: string;
      notes?: string;
      membership_ended_on?: string | null;
    },
  ) =>
    request<ProfileDetail>(`/admin/profiles/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  addProfileLogEntry: (id: number, text: string, entryDate: string, idempotencyKey: string) =>
    request<ProfileDetail>(`/admin/profiles/${id}/log-entries`, {
      method: "POST",
      body: JSON.stringify({ text, entry_date: entryDate, idempotency_key: idempotencyKey }),
    }),
  addProfileMeasurement: (
    id: number,
    body: {
      measured_on: string;
      event: string;
      duration_tenths: number;
      training_session_id: number | null;
    },
  ) =>
    request<ProfileDetail>(`/admin/profiles/${id}/measurements`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteProfileMeasurement: (id: number, measurementId: number) =>
    request<null>(`/admin/profiles/${id}/measurements/${measurementId}`, { method: "DELETE" }),
  deleteProfile: (id: number) => request<null>(`/admin/profiles/${id}`, { method: "DELETE" }),
  deleteProfileLogEntry: (id: number, entryId: number) =>
    request<null>(`/admin/profiles/${id}/log-entries/${entryId}`, { method: "DELETE" }),
  listMeasurementEvents: () => request<string[]>("/admin/profiles/measurement-events"),
  // ── Composition des rôles (#115, écran #240) ───────────────────────────────
  // Lecture sous `roles:read`, écriture sous `roles:write`. `listRoles` est
  // celle de l'attribution ci-dessus — même ressource, même cache.
  // `GET /admin/roles/{id}` n'est pas exposée : la liste rend déjà des rôles
  // complets, la demander par rôle ne rendrait rien de neuf.
  listPermissions: () => request<PermissionGroup[]>("/admin/permissions"),
  createRole: (body: RoleCreate) =>
    request<Role>("/admin/roles", { method: "POST", body: JSON.stringify(body) }),
  // `champs` est partiel **par contrat** : `permissions` remplace l'ensemble,
  // donc l'envoyer sans qu'il ait changé purgerait les codes périmés du rôle.
  updateRole: (id: number, champs: RoleUpdate) =>
    request<Role>(`/admin/roles/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  deleteRole: (id: number) => request<null>(`/admin/roles/${id}`, { method: "DELETE" }),

  // ── Révocation d'urgence des sessions (#169) ───────────────────────────────
  // `sessions:revoke`. Sans corps : la ressource est **globale**, fermer les
  // sessions d'un seul compte se fait en retirant son adresse (#170). Elle ferme
  // aussi celle de l'appelant — la requête suivante rendra 401, par construction.
  // Une ressource, deux portées : sans adresse elle ferme **tout** (la session
  // de l'appelant comprise), avec une adresse elle ferme **tous** les comptes
  // qui la portent — `users.email` n'est pas unique, et l'écran des accès liste
  // des adresses, pas des comptes. Même cible que la CLI.
  revokeSessions: (email?: string) =>
    request<SessionRevocation>("/admin/sessions/revoke", {
      method: "POST",
      body: JSON.stringify(email === undefined ? {} : { email }),
    }),

  // ── Mot de passe partagé bénévoles (#271 → cette feature) ─────────────────
  // `benevole_access:manage`. `PUT`/`generate` rendent la même forme que `GET`,
  // sauf `generate` qui ajoute le mot de passe en clair — une seule fois.
  getBenevoleAccessConfig: () =>
    request<BenevoleAccessConfig>("/admin/benevoles/access"),
  replaceBenevoleAccessPassword: (password: string) =>
    request<BenevoleAccessConfig>("/admin/benevoles/access", {
      method: "PUT",
      body: JSON.stringify({ password }),
    }),
  generateBenevoleAccessPassword: () =>
    request<BenevoleAccessGenerated>("/admin/benevoles/access/generate", {
      method: "POST",
    }),

  // ── Mot de passe d'accès au site (#509) ────────────────────────────────────
  siteAccessLogin: (password: string) =>
    request<null>("/site-access/session", { method: "POST", body: JSON.stringify({ password }) }),
  siteAccessLogout: () => request<null>("/site-access/session", { method: "DELETE" }),
  // `site_access:manage`. `PUT`/`generate` rendent la même forme que `GET`,
  // sauf `generate` qui ajoute le mot de passe en clair — une seule fois.
  getSiteAccessConfig: () => request<SiteAccessConfig>("/admin/site-access"),
  replaceSiteAccessPassword: (password: string) =>
    request<SiteAccessConfig>("/admin/site-access", {
      method: "PUT",
      body: JSON.stringify({ password }),
    }),
  generateSiteAccessPassword: () =>
    request<SiteAccessGenerated>("/admin/site-access/generate", { method: "POST" }),

  // ── Portée des compteurs (#95) ─────────────────────────────────────────────
  // Une seule lecture pour les deux listes : l'écran les affiche ensemble, deux
  // appels seraient deux allers-retours pour une page.
  getCounterScope: () => request<CounterScope>("/admin/counter-scope"),
  addCounterScopeEntry: (kind: ScopeKind, value: string) =>
    request<CounterScopeEntry>(`/admin/counter-scope/${kind}`, {
      method: "POST",
      body: JSON.stringify({ value }),
    }),
  // L'entrée est désignée par son identifiant, jamais par sa valeur : un
  // libellé porte des espaces, et le faire transiter par un segment d'URL est
  // une source d'ennuis sans contrepartie.
  removeCounterScopeEntry: (kind: ScopeKind, entryId: number) =>
    request<void>(`/admin/counter-scope/${kind}/${entryId}`, { method: "DELETE" }),
  setCounterScopeAmbiguity: (kind: ScopeKind, entryId: number, ambiguous: boolean) =>
    request<CounterScopeEntry>(`/admin/counter-scope/${kind}/${entryId}`, {
      method: "PATCH",
      body: JSON.stringify({ ambiguous }),
    }),

  // ── Variantes de club (#635) ───────────────────────────────────────────────
  getClubAliases: () => request<ClubAliasList>("/admin/club-aliases"),
  addClubAlias: (canonicalName: string, alias: string) =>
    request<ClubAlias>("/admin/club-aliases", {
      method: "POST",
      body: JSON.stringify({ canonical_name: canonicalName, alias }),
    }),
  removeClubAlias: (entryId: number) =>
    request<void>(`/admin/club-aliases/${entryId}`, { method: "DELETE" }),

  // ── Licenciés du club (#1202) ──────────────────────────────────────────────
  getClubMembers: (season: number) =>
    request<ClubMembersSeason>(`/admin/club-members?season=${season}`),
  syncClubMembers: () => request<MembersSyncReport>("/admin/club-members/sync", { method: "POST" }),
  importClubMembers: (season: number, file: File) => {
    const form = new FormData();
    form.append("season", String(season));
    form.append("file", file);
    return upload<MembersSyncReport>("/admin/club-members/import", form);
  },
  linkClubMember: (memberId: number, athleteId: number) =>
    request<ClubMember>(`/admin/club-members/${memberId}/link`, {
      method: "POST",
      body: JSON.stringify({ athlete_id: athleteId }),
    }),
  unlinkClubMember: (memberId: number) =>
    request<ClubMember>(`/admin/club-members/${memberId}/link`, { method: "DELETE" }),

  // ── Adresses d'adhérents (#1334) ───────────────────────────────────────────
  getMemberEmails: (season: number) =>
    request<MemberEmailsSeason>(`/admin/member-emails?season=${season}`),
  importMemberEmails: (season: number, file: File) => {
    const form = new FormData();
    form.append("season", String(season));
    form.append("file", file);
    return upload<MemberEmailsImportReport>("/admin/member-emails/import", form);
  },
  addMemberEmail: (email: string, season: number) =>
    request<MemberEmail>("/admin/member-emails", {
      method: "POST",
      body: JSON.stringify({ email, season }),
    }),
  removeMemberEmail: (id: number) =>
    request<null>(`/admin/member-emails/${id}`, { method: "DELETE" }),

  // ── Rattachement à une fiche athlète (#1325) ─────────────────────────────────
  requestAthleteClaim: (athleteId: number) =>
    request<AthleteClaim>("/auth/me/athlete-claim", {
      method: "POST",
      body: JSON.stringify({ athlete_id: athleteId }),
    }),
  cancelAthleteClaim: () => request<null>("/auth/me/athlete-claim", { method: "DELETE" }),
  // Demande d'adhésion d'un connecté non adhérent (#1785).
  requestMembership: (body: MemberRequestInput) =>
    request<MemberRequest>("/auth/me/member-request", { method: "POST", body: JSON.stringify(body) }),
  cancelMembershipRequest: () => request<null>("/auth/me/member-request", { method: "DELETE" }),
  getMemberRequests: () => request<MemberRequestReview[]>("/admin/member-requests"),
  approveMemberRequest: (id: number, createdAt: string) =>
    request<null>(`/admin/member-requests/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ created_at: createdAt }),
    }),
  rejectMemberRequest: (id: number, createdAt: string) =>
    request<null>(`/admin/member-requests/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ created_at: createdAt }),
    }),
  detachAthlete: () => request<null>("/auth/me/athlete", { method: "DELETE" }),
  // Droit d'opposition exercé par le membre rattaché lui-même (#1673).
  previewMyOpposition: () => request<OppositionPreview>("/auth/me/opposition/preview", { method: "POST" }),
  applyMyOpposition: () => request<null>("/auth/me/opposition", { method: "POST" }),
  getAthleteClaims: () => request<AthleteClaimReview[]>("/admin/athlete-claims"),
  // ── Objectifs de saison (#1373), privés au compte ───────────────────────────
  getMyVolunteerActions: () => request<MyVolunteerActionOut[]>("/auth/me/volunteer-actions"),
  getMyVolunteerDeclarations: () => request<MyVolunteerDeclarationOut[]>("/auth/me/volunteer-declarations"),
  getMyTeammates: (opts: { federal_only?: boolean; seasons?: number[] } = {}) =>
    request<Teammate[]>(`/auth/me/teammates${toQuery(opts as Record<string, unknown>)}`),
  getSeasonGoals: (season: number) => request<SeasonGoal[]>(`/auth/me/goals?season=${season}`),
  createSeasonGoal: (body: SeasonGoalWrite) =>
    request<SeasonGoal>("/auth/me/goals", { method: "POST", body: JSON.stringify(body) }),
  updateSeasonGoal: (id: number, body: SeasonGoalWrite) =>
    request<SeasonGoal>(`/auth/me/goals/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteSeasonGoal: (id: number) => request<null>(`/auth/me/goals/${id}`, { method: "DELETE" }),
  getAthleteLinks: () => request<AthleteLink[]>("/admin/athlete-links"),
  // ── Réclamations de résultat (#1637) ────────────────────────────────────────
  getPublicPageSettings: () => request<PublicPageSettings>("/auth/me/public-page"),
  savePublicPageSettings: (body: PublicPageSettingsWrite) =>
    request<PublicPageSettings>("/auth/me/public-page", { method: "PUT", body: JSON.stringify(body) }),
  getMySeasonQuota: () => request<SeasonQuota | null>("/auth/me/season-quota"),
  getMyResultClaims: () => request<ResultClaim[]>("/auth/me/result-claims"),
  requestResultClaim: (participationId: number) =>
    request<ResultClaim>("/auth/me/result-claims", {
      method: "POST",
      body: JSON.stringify({ participation_id: participationId }),
    }),
  searchMyTeamResults: (q: string) => request<TeamResult[]>(`/auth/me/team-results${toQuery({ q })}`),
  cancelResultClaim: (id: number) => request<null>(`/auth/me/result-claims/${id}`, { method: "DELETE" }),
  getResultClaims: () => request<ResultClaimReview[]>("/admin/result-claims"),
  approveResultClaim: (id: number) => request<null>(`/admin/result-claims/${id}/approve`, { method: "POST" }),
  rejectResultClaim: (id: number) => request<null>(`/admin/result-claims/${id}/reject`, { method: "POST" }),
  detachAthleteLink: (userId: number) =>
    request<null>(`/admin/athlete-links/${userId}`, { method: "DELETE" }),
  approveAthleteClaim: (id: number, createdAt: string) =>
    request<null>(`/admin/athlete-claims/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ created_at: createdAt }),
    }),
  rejectAthleteClaim: (id: number, createdAt: string) =>
    request<null>(`/admin/athlete-claims/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ created_at: createdAt }),
    }),

  // ── Retours utilisateurs (#267) ────────────────────────────────────────────
  // Route publique, et son chemin le dit : `/feedback`, hors de `/admin` où
  // vivent les trois verbes gardés de la même ressource. Aucune session requise ;
  // l'email de l'émetteur, si connecté, est déduit côté serveur du cookie —
  // jamais un champ de ce corps.
  submitFeedback: (body: FeedbackCreate) =>
    request<FeedbackCreated>("/feedback", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // Lecture réservée `feedback:read`. Pas de pagination dans cette v1
  // (contracts/feedback-api.md — volume attendu modeste). `status` est
  // facultatif : omis, la route rend toute la table, sa forme d'origine.
  listFeedback: (
    sort: "created_at" | "type" | "status",
    order: "asc" | "desc",
    status?: Feedback["status"],
  ) => request<Feedback[]>(`/admin/feedback${toQuery({ sort, order, status })}`),
  // Le compteur de la file (#500) — une route à part, comme `/courses/count` :
  // loger des totaux dans la liste changerait la forme publiée de v1.
  countFeedback: () => request<FeedbackCounts>("/admin/feedback/counts"),
  getFeedback: (id: number) => request<Feedback>(`/admin/feedback/${id}`),
  // `feedback:manage`. `champs` est partiel par contrat — même convention que
  // `updateRole` : n'envoyer que ce qui a changé.
  updateFeedbackStatus: (id: number, champs: Partial<FeedbackUpdate>) =>
    request<Feedback>(`/admin/feedback/${id}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),
  updateFeedbackGithubUrl: (id: number, githubUrl: string) =>
    request<Feedback>(`/admin/feedback/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ github_url: githubUrl }),
    }),

  // ── Page de vérification des résultats par les bénévoles (#271) ────────────
  // Garde par mot de passe partagé (`require_volunteer_access`), **pas** par
  // pouvoir SSO/RBAC — research.md §D1 de la feature, sauf pour qui détient
  // `benevole_access:manage`, admis sans cookie (#1272). `benevoleLogin` répond
  // 401 sur un mot de passe incorrect ou non configuré ; les quatre autres
  // répondent 401 sans le cookie que `benevoleLogin` pose.
  //
  // `searchAthletesBenevole` visait `GET /athletes` jusqu'à #513 : cette route
  // est passée derrière le mot de passe du site (#509), que cette population
  // n'a pas — 401 avalé en « aucun coureur trouvé ». Sa jumelle sous
  // `/benevoles/` porte la garde de la page qui l'appelle. Ne pas la remplacer
  // par `searchAthletesAdmin` : celle-ci rend la date de naissance.
  searchAthletesBenevole: (name: string) =>
    request<AthleteBrief[]>(`/benevoles/athletes${toQuery({ name })}`),
  benevoleLogin: (password: string) =>
    request<null>("/benevoles/session", { method: "POST", body: JSON.stringify({ password }) }),
  benevoleLogout: () => request<null>("/benevoles/session", { method: "DELETE" }),
  getBenevoleQueue: () => request<Participation[]>("/benevoles/queue"),
  getPublishedMatches: () => request<PublishedMatch[]>("/benevoles/queue/published"),
  getValidationQueueHistory: () => request<ValidationQueueHistory>("/benevoles/queue/history"),
  validateParticipationBenevole: (participationId: number) =>
    request<Participation>(`/benevoles/participations/${participationId}/validate`, {
      method: "POST",
    }),
  renameCourseBenevole: (courseId: number, name: string) =>
    request<CourseBrief>(`/benevoles/courses/${courseId}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  reassignParticipationBenevole: (participationId: number, athleteId: number) =>
    request<Participation>(`/benevoles/participations/${participationId}/reassign`, {
      method: "POST",
      body: JSON.stringify({ athlete_id: athleteId }),
    }),
  getBenevoleRejected: () => request<Participation[]>("/benevoles/rejected"),
  rejectParticipationBenevole: (participationId: number) =>
    request<Participation>(`/benevoles/participations/${participationId}/reject`, {
      method: "POST",
    }),
  unrejectParticipationBenevole: (participationId: number) =>
    request<Participation>(`/benevoles/participations/${participationId}/unreject`, {
      method: "POST",
    }),
  updateParticipationFieldsBenevole: (
    participationId: number,
    champs: { bib_number?: string | null; rank_overall?: number | null; club?: string | null; category?: string | null },
  ) =>
    request<Participation>(`/benevoles/participations/${participationId}`, {
      method: "PATCH",
      body: JSON.stringify(champs),
    }),

  // ── Formulaire public de déclaration de bénévolat pour un athlète (#778) ───
  // Self-service, authentifié (`current_user`) — aucun pouvoir RBAC requis.
  createVolunteerAction: (body: VolunteerActionSelfCreate) =>
    request<VolunteerActionSelfOut>("/volunteer-actions", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // ── Validation admin des déclarations de crédit d'athlète (#779/#817) ──────
  listPendingVolunteerActions: () =>
    request<AdminVolunteerActionOut[]>("/admin/volunteer-actions/pending"),
  acceptVolunteerAction: (id: number) =>
    request<AdminVolunteerActionOut>(`/admin/volunteer-actions/${id}/accept`, { method: "POST" }),
  rejectVolunteerAction: (id: number) =>
    request<AdminVolunteerActionOut>(`/admin/volunteer-actions/${id}/reject`, { method: "POST" }),
  deleteVolunteerAction: (id: number) =>
    request<null>(`/admin/volunteer-actions/${id}`, { method: "DELETE" }),
};

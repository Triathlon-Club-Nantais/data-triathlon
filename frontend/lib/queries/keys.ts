import type { ParticipationFilters } from "@/lib/types";

export const queryKeys = {
  events: (filters: ParticipationFilters = {}) => ["events", filters] as const,
  eventsGeo: (scope: string | undefined, seasons: number[]) => ["events-geo", scope ?? null, seasons] as const,
  seasons: (scope: string | undefined) => ["seasons", scope ?? null] as const,
  pendingProviders: () => ["pending-providers"] as const,
  allowedEmails: () => ["allowed-emails"] as const,
  publishedMatches: () => ["benevole-published-matches"] as const,
  benevoleAccessConfig: () => ["benevole-access-config"] as const,
  siteAccessConfig: () => ["site-access-config"] as const,
  adminCourses: (page = 1, filtres: Record<string, string> = {}) =>
    ["admin-courses", page, filtres] as const,
  // Sous le même préfixe que la liste, délibérément : `CACHES_ADMIN.courses`
  // invalide « admin-courses », et un total resté sur l'ancien compte après une
  // suppression annoncerait une page 7 qui n'existe plus.
  adminCoursesCount: (filtres: Record<string, string> = {}) =>
    ["admin-courses", "count", filtres] as const,
  adminAthletes: (search: string) => ["admin-athletes", search] as const,
  adminAthlete: (id: number) => ["admin-athlete", id] as const,
  athleteMergeImpact: (keptId: number, absorbedId: number) =>
    ["athlete-merge-impact", keptId, absorbedId] as const,
  identityReview: () => ["identity-review"] as const,
  // Sous le préfixe de la revue : écarter ou confirmer les rafraîchit aussi (#1243).
  ignoredIdentityPairs: () => ["identity-review", "ignored"] as const,
  confirmedIdentityClubs: () => ["identity-review", "confirmed-clubs"] as const,
  dismissedIdentityCases: () => ["identity-review", "dismissed"] as const,
  // Les pastilles du rail en une requête (#1385), invalidée par toute
  // mutation réussie (`app/providers.tsx`) : une clé hors des préfixes des listes.
  adminBadgeCounts: () => ["admin-badge-counts"] as const,
  memberRequests: () => ["member-requests"] as const,
  athleteClaims: () => ["athlete-claims"] as const,
  myTeammates: (seasons: number[], federalOnly: boolean) => ["my-teammates", federalOnly, seasons] as const,
  myVolunteerActions: () => ["my-volunteer-actions"] as const,
  publicPageSettings: () => ["public-page-settings"] as const,
  myVolunteerDeclarations: () => ["my-volunteer-declarations"] as const,
  // Sans saison : préfixe commun, utilisé pour invalider toutes les saisons.
  seasonGoals: (season?: number) => (season === undefined ? ["season-goals"] : ["season-goals", season]) as readonly unknown[],
  calendarRaces: () => ["calendar-races"] as const,
  athleteLinks: () => ["athlete-links"] as const,
  resultClaims: () => ["result-claims"] as const,
  mySeasonQuota: () => ["my-season-quota"] as const,
  myResultClaims: () => ["my-result-claims"] as const,
  myTeamResults: (q: string) => ["my-team-results", q] as const,
  providerQuality: () => ["provider-quality"] as const,
  // Clé distincte de `courseParticipations` : celle-ci stocke un `CourseDetail`,
  // l'autre un `Participation[]`. Même clé, deux formes = un écran qui plante.
  adminCourseDetail: (courseId: number, q: string) =>
    ["admin-course-detail", courseId, q] as const,
  courseDeletionImpact: (courseId: number) =>
    ["course-deletion-impact", courseId] as const,
  switchSourceImpact: (courseId: number) => ["switch-source-impact", courseId] as const,
  participationsWipeImpact: () => ["participations-wipe-impact"] as const,
  coursesWipeImpact: () => ["courses-wipe-impact"] as const,
  courseDuplicates: () => ["course-duplicates"] as const,
  ignoredCourseDuplicates: () => ["course-duplicates", "ignored"] as const,
  courseMergeImpact: (courseId: number, absorbedId: number) =>
    ["course-merge-impact", courseId, absorbedId] as const,
  adminUsers: () => ["admin-users"] as const,
  // Une seule clé pour `GET /admin/roles`, partagée par l'attribution (#239) et
  // la composition (#240) : deux clés donneraient deux caches de la même liste,
  // dont l'un afficherait un `holders` ou un nom que l'autre vient de changer.
  roles: () => ["roles"] as const,
  groups: () => ["admin-groups"] as const,
  // Clé distincte de la liste : celle-ci stocke un `GroupDetail`, l'autre un
  // `Group[]`. Une écriture sur la composition périme **les deux** — le nombre
  // de membres vit sur la liste.
  group: (id: number) => ["admin-group", id] as const,
  // Même distinction que `groups`/`group` — la liste porte un `TrainingSession[]`,
  // le détail un `TrainingSessionDetail` (participants compris).
  trainingSessions: () => ["admin-training-sessions"] as const,
  // Sous le préfixe de `trainingSessions` : toute invalidation du calendrier la rafraîchit.
  trainingSessionsOn: (profileId: number, date: string) =>
    ["admin-training-sessions", "on", profileId, date] as const,
  measurementEvents: () => ["admin-measurement-events"] as const,
  // Mémoire seule de l'appel (brouillons, envois en cours), vidée avec la session.
  appelLocal: (...parts: (string | number)[]) => ["appel-local", ...parts] as const,
  trainingSession: (id?: number) =>
    id === undefined ? (["admin-training-session"] as const) : (["admin-training-session", id] as const),
  trainingCoaches: () => ["admin-training-coaches"] as const,
  trainingGroups: () => ["admin-training-groups"] as const,
  trainingGroup: (id: number) => ["admin-training-group", id] as const,
  trainingRecurrences: () => ["admin-training-recurrences"] as const,
  // L'inventaire des pouvoirs est servi depuis le code Python : il ne change
  // qu'au déploiement, d'où le `staleTime: Infinity` de son hook.
  adminPermissions: () => ["admin-permissions"] as const,
  session: () => ["session"] as const,
  myIdentities: () => ["my-identities"] as const,
  authMethods: () => ["auth-methods"] as const,
  providers: () => ["providers"] as const,
  batchRuns: () => ["batch-runs"] as const,
  batchReport: (runId: number) => ["batch-report", runId] as const,
  feedbackList: (sort: string, order: string, status: string) =>
    ["admin-feedback", sort, order, status] as const,
  // Sous le **même** préfixe que la liste, à dessein : changer un statut change
  // les deux, et `invalidateQueries({ queryKey: ["admin-feedback"] })` les
  // emporte alors d'un seul geste (#500).
  feedbackCounts: () => ["admin-feedback", "counts"] as const,
  // Clé distincte de la liste : celle-ci stocke un `Feedback` unique, l'autre
  // un tableau. Même patron que `group`/`groups`.
  feedback: (id: number) => ["admin-feedback-detail", id] as const,
  counterScope: () => ["counter-scope"] as const,
  clubAliases: () => ["club-aliases"] as const,
  clubMembers: (season: number) => ["club-members", season] as const,
  memberEmails: (season: number) => ["member-emails", season] as const,
  adminActionLog: (page: number) => ["admin-action-log", page] as const,
  // Chargé à la demande, seulement quand l'athlète retenu est hors de
  // l'aperçu de 12 du roster club (#504, #641) — `RosterApercu`, seul
  // appelant. `federalOnly` fait partie de la clé : c'est un filtre distinct
  // du roster affiché, un rang calculé sur l'autre base afficherait un nombre
  // incohérent avec la liste sous les yeux.
  clubRosterRank: (athleteId: number, federalOnly: boolean, seasons: string, gender?: string) =>
    ["club-roster-rank", athleteId, federalOnly, seasons, gender ?? null] as const,
  epreuvesSaison: (athleteId: number, seasons: string, federalOnly: boolean) =>
    ["epreuves-saison", athleteId, seasons, federalOnly] as const,
  pendingVolunteerActions: () => ["pending-volunteer-actions"] as const,
  // Clé distincte de la liste : celle-ci stocke un `ProfileDetail` (journal
  // compris), l'autre un `Profile[]`. Même patron que `group`/`groups`.
  profiles: () => ["admin-profiles"] as const,
  oppositions: () => ["admin-oppositions"] as const,
  profile: (id: number) => ["admin-profile", id] as const,
};

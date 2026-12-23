import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { rendreNullSi404 } from "@/lib/api/null-si-404";
import { queryKeys } from "./keys";
import { localToday } from "@/lib/utils/date";
import type {
  AdminAthleteUpdate,
  AdminBadgeCounts,
  OppositionIdentity,
  AdminCourseUpdate,
  Feedback,
  RoleCreate,
  RoleUpdate,
  ScopeKind,
  TrainingRecurrenceInput,
} from "@/lib/types";

export function usePendingProviders() {
  return useQuery({
    queryKey: queryKeys.pendingProviders(),
    queryFn: () => apiClient.listPendingProviders(),
  });
}

/** Fiabilité par fournisseur (#1366), pour l'accueil admin. */
export function useProviderQuality() {
  return useQuery({
    queryKey: queryKeys.providerQuality(),
    queryFn: () => apiClient.getProviderQuality(),
    // Relu à chaque arrivée sur /admin : un verdict posé dans la file le change.
    staleTime: 0,
  });
}

/** Reporte la taille d'une liste de revue sur sa pastille, sans la redemander (#1352). */
function seedBadge(qc: QueryClient, key: "duplicates" | "identities", total: number) {
  qc.setQueryData<AdminBadgeCounts>(queryKeys.adminBadgeCounts(), (old) =>
    old && key in old ? { ...old, [key]: total } : old,
  );
}

export function useMarkProviderHandled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.markProviderHandled(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.pendingProviders() }),
  });
}

export function useAllowedEmails() {
  return useQuery({
    queryKey: queryKeys.allowedEmails(),
    queryFn: () => apiClient.listAllowedEmails(),
  });
}

export function useAddAllowedEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ email, roleId }: { email: string; roleId?: number | null }) =>
      apiClient.addAllowedEmail(email, roleId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.allowedEmails() }),
  });
}

export function useRemoveAllowedEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.removeAllowedEmail(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.allowedEmails() }),
  });
}

// ── Administration des données (#117) ────────────────────────────────────────

/**
 * Les caches qu'un geste correctif périme, par leur préfixe de clé.
 *
 * `admin-course-detail` est le plus facile à oublier et le plus visible : c'est
 * lui que lit la liste des résultats d'une épreuve, et une correction de coureur
 * ou un rattachement y laisserait l'ancien nom affiché jusqu'à ce qu'on ferme la
 * modale. Invalider large est ici moins coûteux qu'une liste qui ment.
 */
const CACHES_ADMIN = {
  courses: ["admin-courses"] as const,
  detailEpreuve: ["admin-course-detail"] as const,
  coureurs: ["admin-athletes"] as const,
  ficheCoureur: ["admin-athlete"] as const,
  resultatsPublics: ["course-participations"] as const,
};

/** Le catalogue d'épreuves, tel que le sert la lecture publique. */
export const TAILLE_PAGE_ADMIN = 20;

/** Les filtres du catalogue, tels que `GET /courses` les accepte. */
export type FiltresCourses = {
  /** Filtre exact par identifiant d'épreuve (#718). */
  id?: string;
  name?: string;
  event_type?: string;
  date_from?: string;
  date_to?: string;
  /** La file de revalidation (#119). `true` seul — voir `client.listCourses`. */
  unreliable?: true;
  /** La même file, réduite à ce que compte sa pastille (#1232). */
  awaiting_review?: true;
  /** Les épreuves dont le type vient du repli triathlon, à confirmer. */
  event_type_to_review?: true;
};

export function useAdminCourses(page = 1, filtres: FiltresCourses = {}, enabled = true) {
  return useQuery({
    queryKey: queryKeys.adminCourses(page, filtres as Record<string, string>),
    queryFn: () =>
      apiClient.listCourses({ ...filtres, page, page_size: TAILLE_PAGE_ADMIN }),
    placeholderData: (precedent) => precedent,
    enabled,
  });
}

/**
 * Le total du catalogue aux mêmes filtres — le « sur 7 » de la pagination.
 *
 * Clé **sans la page** : feuilleter ne redemande pas un total qui ne bouge pas.
 *
 * `actif` sert le badge de navigation (#119), monté sur **toutes** les pages :
 * sans lui, chaque visiteur paierait un comptage qu'il n'a pas le droit de voir.
 */
export function useAdminCoursesCount(filtres: FiltresCourses = {}, actif = true) {
  return useQuery({
    queryKey: queryKeys.adminCoursesCount(filtres as Record<string, string>),
    queryFn: () => apiClient.countCourses(filtres),
    placeholderData: (precedent) => precedent,
    enabled: actif,
  });
}

/**
 * Ce que la suppression détruirait — chargé **à l'ouverture de la modale**.
 *
 * `enabled` plutôt qu'un appel au montage : une liste de cinquante épreuves ne
 * doit pas déclencher cinquante chiffrages d'impact pour un geste qui n'aura
 * peut-être pas lieu.
 */
export function useCourseDeletionImpact(courseId: number | null) {
  return useQuery({
    queryKey: queryKeys.courseDeletionImpact(courseId ?? 0),
    queryFn: () => apiClient.getCourseDeletionImpact(courseId as number),
    enabled: courseId !== null,
    retry: false,
  });
}

export function useDeleteCourse() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteCourse(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.courses });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
    },
  });
}

/**
 * Ce qu'une purge totale des résultats détruirait — chargé **à l'ouverture
 * de la modale** (#384), même patron que `useCourseDeletionImpact`.
 */
export function useParticipationsWipeImpact(enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.participationsWipeImpact(),
    queryFn: () => apiClient.getParticipationsWipeImpact(),
    enabled,
    retry: false,
  });
}

/**
 * La purge totale des résultats (#384). Invalide tout ce qu'un résultat
 * alimente : le catalogue d'épreuves (leur `scraped_at` vient de changer),
 * le détail d'une épreuve, la liste et les fiches coureur, et les résultats
 * publics.
 *
 * **Son propre chiffrage en fait partie**, et c'est le plus facile à oublier :
 * sans lui, rouvrir la modale après une purge repeindrait les comptes d'avant
 * — donnée en cache, `isLoading` à `false`, donc pas même un squelette pour
 * signaler qu'elle est périmée.
 */
export function useWipeAllParticipations() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.wipeAllParticipations(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.participationsWipeImpact() });
      // Symétrique de `useWipeAllCourses` : le chiffrage de l'autre purge lit
      // aussi `participations`, une modale restée en cache mentirait pareil.
      qc.invalidateQueries({ queryKey: queryKeys.coursesWipeImpact() });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.courses });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: queryKeys.courseDuplicates() });
    },
  });
}

/**
 * Ce qu'une purge totale des épreuves détruirait — même patron que
 * `useParticipationsWipeImpact` (#384, suite).
 */
export function useCoursesWipeImpact(enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.coursesWipeImpact(),
    queryFn: () => apiClient.getCoursesWipeImpact(),
    enabled,
    retry: false,
  });
}

/**
 * La purge totale des épreuves (#384, suite). Emporte aussi les résultats
 * (`DELETE` de masse côté backend, enfants d'abord), donc invalide les deux
 * chiffrages — le sien et celui de `useWipeAllParticipations` — en plus des
 * mêmes caches. `courseDuplicates` aussi : le catalogue vidé, la liste de
 * doublons suspects ne peut plus contenir que des entrées fantômes.
 */
export function useWipeAllCourses() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.wipeAllCourses(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.coursesWipeImpact() });
      qc.invalidateQueries({ queryKey: queryKeys.participationsWipeImpact() });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.courses });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: queryKeys.courseDuplicates() });
    },
  });
}

// Bascule de la source active d'une épreuve (#285, #291) : flux SSE depuis
// #624 (`useSwitchSourceStream`, `hooks/useSwitchSourceStream.ts`), état géré
// à la main comme `useRescrapeStream` — pas de mutation React Query ici,
// patron identique et même raison (research.md R1 : un seul consommateur, le
// navigateur qui a cliqué).

/** Le travail humain qu'une bascule détruirait (#1897), relu à chaque ouverture de la modale. */
export function useSwitchSourceImpact(courseId: number, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.switchSourceImpact(courseId),
    queryFn: () => apiClient.getSwitchSourceImpact(courseId),
    enabled,
    staleTime: 0,
    retry: false,
  });
}

/** Doublons suspects entre épreuves (#288), pour le panel d'administration (#292). */
export function useCourseDuplicates() {
  const qc = useQueryClient();
  return useQuery({
    queryKey: queryKeys.courseDuplicates(),
    queryFn: async () => {
      const liste = await apiClient.listCourseDuplicates();
      seedBadge(qc, "duplicates", liste.candidates.length);
      return liste;
    },
  });
}

/**
 * Ce qu'une fusion emporterait — chargé **à la sélection de la cible**, sur le
 * même patron que `useCourseDeletionImpact` : tant que l'administrateur n'a
 * pas choisi quelle épreuve des deux survit, il n'y a rien à chiffrer.
 */
export function useCourseMergeImpact(courseId: number | null, absorbedId: number | null) {
  return useQuery({
    queryKey: queryKeys.courseMergeImpact(courseId ?? 0, absorbedId ?? 0),
    queryFn: () => apiClient.getCourseMergeImpact(courseId as number, absorbedId as number),
    enabled: courseId !== null && absorbedId !== null,
    retry: false,
  });
}

/** Fusion de deux épreuves (#287) : la paire fusionnée doit sortir de la liste des doublons. */
export function useMergeCourses() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ courseId, absorbedId }: { courseId: number; absorbedId: number }) =>
      apiClient.mergeCourses(courseId, absorbedId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.courseDuplicates() });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.courses });
    },
  });
}

/**
 * Écarte une paire de doublons suspects (#754) : un faux positif vérifié une
 * fois par un humain ne doit plus revenir au chargement suivant.
 *
 * Contrairement à `useMergeCourses`, aucune invalidation de `CACHES_ADMIN.courses` :
 * ignorer une paire ne touche à aucune donnée d'épreuve, seulement à l'état
 * d'exclusion que `find_candidates` filtre côté serveur. `queryKeys.courseDuplicates()`
 * suffit à périmer aussi le compte (#726) — même préfixe, à dessein.
 */
export function useIgnoreCourseDuplicate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ courseIdA, courseIdB }: { courseIdA: number; courseIdB: number }) =>
      apiClient.ignoreCourseDuplicate(courseIdA, courseIdB),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.courseDuplicates() });
    },
  });
}

/**
 * Recherche de coureurs réservée — la seule lecture qui rend une date de naissance.
 *
 * `enabled` sur une saisie non vide : sans lui, l'ouverture d'une modale
 * déclencherait une recherche à blanc qui ramènerait les vingt premiers
 * coureurs de la base, sans rapport avec ce que l'administrateur cherche.
 */
export function useAdminAthleteSearch(search: string) {
  return useQuery({
    queryKey: queryKeys.adminAthletes(search),
    queryFn: () => apiClient.searchAthletesAdmin(search),
    enabled: search.trim().length > 0,
  });
}

/**
 * La fiche **complète** d'un coureur, chargée avant d'ouvrir son édition.
 *
 * Un résultat ne porte qu'un `AthleteBrief`, sans date de naissance. Ouvrir
 * l'édition avec cette fiche tronquée puis enregistrer effacerait une date que
 * l'écran n'a jamais lue — une perte de données silencieuse.
 */
export function useAdminAthlete(id: number | null) {
  return useQuery({
    queryKey: queryKeys.adminAthlete(id ?? 0),
    queryFn: () => apiClient.getAthleteAdmin(id as number),
    enabled: id !== null,
  });
}

export function useReassignParticipation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ participationId, athleteId }: { participationId: number; athleteId: number }) =>
      apiClient.reassignParticipation(participationId, athleteId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

/**
 * Séparer une fiche (#1209) : mêmes écrans que le rattachement, plus la revue
 * d'identité, d'où un cas peut sortir.
 */
export function useDetachParticipations() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteId, participationIds }: { athleteId: number; participationIds: number[] }) =>
      apiClient.detachParticipations(athleteId, participationIds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

/**
 * Les résultats d'une fiche, pour séparer depuis la revue d'identité (#1241).
 * Sous `ficheCoureur` : séparer, rattacher, supprimer et corriger la relisent.
 */
export function useAthleteResults(athleteId: number, enabled: boolean) {
  return useQuery({
    queryKey: [...CACHES_ADMIN.ficheCoureur, "resultats", athleteId],
    queryFn: () => apiClient.getAthlete(athleteId),
    select: (fiche) => fiche.participations,
    enabled,
  });
}

/** Les variantes de graphie d'une fiche (#1242). */
export function useAthleteAliases(athleteId: number, enabled: boolean) {
  return useQuery({
    queryKey: ["athlete-aliases", athleteId],
    queryFn: () => apiClient.listAthleteAliases(athleteId),
    enabled,
  });
}

/** Retirer une variante (#1242) : la revue d'identité peut perdre un cas `alias_collision`. */
export function useRemoveAthleteAlias() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteId, aliasId }: { athleteId: number; aliasId: number }) =>
      apiClient.removeAthleteAlias(athleteId, aliasId),
    onSuccess: (_data, { athleteId }) => {
      qc.invalidateQueries({ queryKey: ["athlete-aliases", athleteId] });
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

/**
 * Attribuer un relais à ses équipiers (#894) : mêmes écrans touchés que le
 * rattachement, auquel ce geste ajoute des coureurs au lieu d'en changer un.
 */
export function useSetParticipationTeammates() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      participationId,
      equipiers,
    }: {
      participationId: number;
      equipiers: Parameters<typeof apiClient.setParticipationTeammates>[1];
    }) => apiClient.setParticipationTeammates(participationId, equipiers),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
    },
  });
}

/**
 * Suppression d'**un** résultat (#439).
 *
 * Mêmes invalidations que `useReassignParticipation` : le geste change les mêmes
 * écrans — les résultats publics, le détail de l'épreuve et la liste des
 * coureurs, dont les compteurs de participations bougent.
 */
export function useDeleteParticipation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (participationId: number) => apiClient.deleteParticipation(participationId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

export function useUpdateCourse() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, champs }: { id: number; champs: Partial<AdminCourseUpdate> }) =>
      apiClient.updateCourse(id, champs),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.courses });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
    },
  });
}

/**
 * Trancher la fiabilité d'une épreuve (#119, `quality:override`).
 *
 * `verdict: null` **lève** l'avis humain. L'invalidation de « admin-courses »
 * suffit à faire sortir la ligne de la file : la file n'est qu'une vue filtrée
 * du catalogue, il n'y a aucune seconde liste à tenir à jour (AC4).
 *
 * `resultatsPublics` aussi, même raison que `useUpdateAthlete` : `is_reliable`
 * pilote un marqueur sur la fiche athlète (`app/athletes/[id]/page.tsx`), qui
 * resterait périmé jusqu'au prochain montage sans cette invalidation.
 */
export function useSetCourseReliability() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      courseId,
      verdict,
      notes,
    }: {
      courseId: number;
      verdict: boolean | null;
      notes?: string;
    }) =>
      apiClient.setCourseReliability(courseId, {
        reliability_override: verdict,
        ...(notes ? { notes } : {}),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.courses });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
    },
  });
}

/**
 * Ce qu'une fusion de deux fiches ferait (#908), chargé **à la sélection de la
 * fiche conservée**, comme `useCourseMergeImpact`.
 */
export function useAthleteMergeImpact(keptId: number | null, absorbedId: number | null) {
  return useQuery({
    queryKey: queryKeys.athleteMergeImpact(keptId ?? 0, absorbedId ?? 0),
    queryFn: () => apiClient.getAthleteMergeImpact(keptId as number, absorbedId as number),
    enabled: keptId !== null && absorbedId !== null,
    retry: false,
  });
}

/** Fusion de deux fiches (#908) : tout ce qui montre un athlète ou la revue est périmé. */
export function useMergeAthletes() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ keptId, absorbedId }: { keptId: number; absorbedId: number }) =>
      apiClient.mergeAthletes(keptId, absorbedId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
      // Validations de saison, bénévolat, rang au club et compte membre ont pu
      // changer de fiche : leurs panneaux ne sont pas rendus côté serveur.
      qc.invalidateQueries({ queryKey: ["season-quota"] });
      qc.invalidateQueries({ queryKey: ["validated-volunteer-actions"] });
      qc.invalidateQueries({ queryKey: ["club-roster-rank"] });
      qc.invalidateQueries({ queryKey: queryKeys.session() });
    },
  });
}

/** Les cas d'identité à trancher (#908). */
export function useIdentityReview() {
  const qc = useQueryClient();
  return useQuery({
    queryKey: queryKeys.identityReview(),
    queryFn: async () => {
      const liste = await apiClient.listIdentityReview();
      seedBadge(qc, "identities", liste.candidates.length);
      return liste;
    },
  });
}

/** Écarte une paire jugée distincte : elle ne revient plus dans la revue (#908). */
export function useIgnoreIdentityPair() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteIdA, athleteIdB }: { athleteIdA: number; athleteIdB: number }) =>
      apiClient.ignoreIdentityPair(athleteIdA, athleteIdB),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

/** Écarte un cas à une seule fiche, sans toucher aux résultats (#1252). */
export function useDismissIdentityCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (athleteId: number) => apiClient.dismissIdentityCase(athleteId, "same_course_bibs"),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.identityReview() }),
  });
}

export function useDismissedIdentityCases() {
  return useQuery({
    queryKey: queryKeys.dismissedIdentityCases(),
    queryFn: () => apiClient.listDismissedIdentityCases(),
  });
}

export function useUndismissIdentityCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (caseId: number) => apiClient.undismissIdentityCase(caseId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.identityReview() }),
  });
}

// Arbitrages à revoir et annuler (#1243). Chaque annulation invalide le préfixe
// de son écran : la liste des arbitrages et la file qu'il rejoint.
export function useIgnoredIdentityPairs() {
  return useQuery({
    queryKey: queryKeys.ignoredIdentityPairs(),
    queryFn: () => apiClient.listIgnoredIdentityPairs(),
  });
}

export function useUnignoreIdentityPair() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (pairId: number) => apiClient.unignoreIdentityPair(pairId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.identityReview() }),
  });
}

export function useConfirmedIdentityClubs() {
  return useQuery({
    queryKey: queryKeys.confirmedIdentityClubs(),
    queryFn: () => apiClient.listConfirmedIdentityClubs(),
  });
}

export function useUnconfirmIdentityClub() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (knownId: number) => apiClient.unconfirmIdentityClub(knownId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.identityReview() }),
  });
}

export function useIgnoredCourseDuplicates() {
  return useQuery({
    queryKey: queryKeys.ignoredCourseDuplicates(),
    queryFn: () => apiClient.listIgnoredCourseDuplicates(),
  });
}

export function useUnignoreCourseDuplicate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (pairId: number) => apiClient.unignoreCourseDuplicate(pairId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.courseDuplicates() }),
  });
}

/** Confirme un club pour une fiche : elle ne sera plus signalée pour lui (#1209). */
export function useConfirmIdentityClub() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteId, clubKey }: { athleteId: number; clubKey: string }) =>
      apiClient.confirmIdentityClub(athleteId, clubKey),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

export function useUpdateAthlete() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, champs }: { id: number; champs: Partial<AdminAthleteUpdate> }) =>
      apiClient.updateAthlete(id, champs),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
      qc.invalidateQueries({ queryKey: queryKeys.identityReview() });
    },
  });
}

/** Les trois signaux du barème de validation d'une saison (#709, FR-012). */
export function useSeasonQuota(athleteId: number, season: number, enabled: boolean) {
  return useQuery({
    queryKey: ["season-quota", athleteId, season],
    queryFn: () => apiClient.getSeasonQuota(athleteId, season),
    enabled,
    // Changer de saison garde l'ancien quota à l'écran le temps de lire le
    // nouveau, plutôt que de retirer la carte (#956).
    placeholderData: keepPreviousData,
  });
}

/** Actions de bénévolat validées d'un athlète, fiche publique (#781). */
export function useValidatedVolunteerActions(athleteId: number, enabled: boolean) {
  return useQuery({
    queryKey: ["validated-volunteer-actions", athleteId],
    queryFn: () => apiClient.listValidatedVolunteerActions(athleteId),
    enabled,
  });
}

export function useValidateSeason() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteId, season }: { athleteId: number; season: number }) =>
      apiClient.validateSeason(athleteId, season),
    onSuccess: (_data, { athleteId, season }) => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: ["season-quota", athleteId, season] });
    },
  });
}

export function useUnvalidateSeason() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteId, season }: { athleteId: number; season: number }) =>
      apiClient.unvalidateSeason(athleteId, season),
    onSuccess: (_data, { athleteId, season }) => {
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: ["season-quota", athleteId, season] });
    },
  });
}

// ── Rôles des utilisateurs (#239) ────────────────────────────────────────────

export function useAdminUsers() {
  return useQuery({
    queryKey: queryKeys.adminUsers(),
    queryFn: () => apiClient.listAdminUsers(),
    // Même raison que `useRoles` : l'écran des groupes (#241) lit cette liste
    // pour choisir qui ajouter, alors que sa propre garde est `groups:assign`.
    // Un porteur de ce seul pouvoir prend un 403 ici, que trois essais ne
    // changeront pas.
    retry: false,
  });
}

/**
 * La liste des rôles, **partagée** par l'attribution (#239) et la composition
 * (#240). Une seconde clé donnerait deux caches de la même ressource, dont l'un
 * afficherait un nom ou un `holders` que l'autre vient de changer.
 */
export function useRoles() {
  return useQuery({
    queryKey: queryKeys.roles(),
    queryFn: () => apiClient.listRoles(),
    // `/admin/acces` lit l'inventaire pour son sélecteur alors que sa propre
    // garde est `allowed_emails:manage` : un porteur de ce seul pouvoir prend un
    // 403 ici. Le réessayer trois fois n'y changera rien.
    retry: false,
  });
}

/**
 * Les deux écritures invalident **aussi** `roles()` : `RoleRead.holders` compte
 * les porteurs, et l'écran voisin (#240) l'affiche.
 */
export function useGrantRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, roleId }: { userId: number; roleId: number }) =>
      apiClient.grantRole(userId, roleId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.adminUsers() });
      qc.invalidateQueries({ queryKey: queryKeys.roles() });
    },
  });
}

export function useRevokeRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, roleId }: { userId: number; roleId: number }) =>
      apiClient.revokeRole(userId, roleId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.adminUsers() });
      qc.invalidateQueries({ queryKey: queryKeys.roles() });
    },
  });
}

// ── Révocation d'urgence des sessions (#169) ─────────────────────────────────

/**
 * Ferme des sessions : toutes sans argument, celles d'une adresse sinon.
 *
 * Invalide la **session**, comme `useLogout`. On avait d'abord cru qu'il ne
 * fallait rien invalider, « tout refetch rendant 401 ». C'est faux là où ça
 * compte : `useSession` traduit un 401 en `null`, par contrat, et le refetch
 * donne donc l'état anonyme correct. Sans lui, la navigation client vers
 * `/login` laisse `AppNav` et `UserMenu` montés dans le layout racine, avec le
 * nom, l'avatar et tout le menu d'administration — un écran d'apparence
 * connectée, exactement ce qu'on cherche à éviter.
 *
 * Invalide aussi la liste des accès : `has_account` n'y bouge pas, mais une
 * portée d'adresse peut viser sa propre adresse, et la ligne doit se relire
 * dans le même état que la topbar.
 */
export function useRevokeSessions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (email?: string) => apiClient.revokeSessions(email),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.session() });
      qc.invalidateQueries({ queryKey: queryKeys.allowedEmails() });
    },
  });
}

// ── Mots de passe partagés : bénévoles (#271) et accès au site (#509) ──────
// Deux ressources de même forme, qui ne diffèrent que par leurs routes et leur
// clé de cache (#1583, pendant front de `shared_password`, #1561).

export type SharedPasswordKind = "site" | "benevole";

const SHARED_PASSWORD = {
  site: {
    queryKey: queryKeys.siteAccessConfig,
    get: () => apiClient.getSiteAccessConfig(),
    replace: (password: string) => apiClient.replaceSiteAccessPassword(password),
    generate: () => apiClient.generateSiteAccessPassword(),
  },
  benevole: {
    queryKey: queryKeys.benevoleAccessConfig,
    get: () => apiClient.getBenevoleAccessConfig(),
    replace: (password: string) => apiClient.replaceBenevoleAccessPassword(password),
    generate: () => apiClient.generateBenevoleAccessPassword(),
  },
} satisfies Record<SharedPasswordKind, unknown>;

export function useSharedPasswordConfig(kind: SharedPasswordKind) {
  const resource = SHARED_PASSWORD[kind];
  return useQuery({ queryKey: resource.queryKey(), queryFn: resource.get, retry: false });
}

export function useReplaceSharedPassword(kind: SharedPasswordKind) {
  const qc = useQueryClient();
  const resource = SHARED_PASSWORD[kind];
  return useMutation({
    mutationFn: resource.replace,
    onSuccess: () => qc.invalidateQueries({ queryKey: resource.queryKey() }),
  });
}

export function useGenerateSharedPassword(kind: SharedPasswordKind) {
  const qc = useQueryClient();
  const resource = SHARED_PASSWORD[kind];
  return useMutation({
    mutationFn: resource.generate,
    onSuccess: () => qc.invalidateQueries({ queryKey: resource.queryKey() }),
  });
}

// ── Portée des compteurs (#95) ───────────────────────────────────────────────

export function useCounterScope() {
  return useQuery({
    queryKey: queryKeys.counterScope(),
    queryFn: () => apiClient.getCounterScope(),
    retry: false,
  });
}

/**
 * Après une écriture, **tout** le cache est périmé — et c'est délibéré.
 *
 * Déclarer un libellé de club ou exclure une discipline change ce que chaque
 * compteur du site additionne : classements, tableaux de bord, badges, listes
 * filtrées. Énumérer les clés concernées reviendrait à tenir à jour, ici, la
 * liste de tous les écrans qui comptent quelque chose — une liste qui se
 * périmerait au prochain écran ajouté, en silence et en affichant des chiffres
 * d'avant la modification.
 *
 * Le coût est nul à l'échelle : ces écritures sont rares (quelques par an), et
 * elles ont lieu dans le back-office, pas sur un chemin chaud.
 */
function useInvalidationDeLaPorteeDesCompteurs() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries();
}

export function useAddCounterScopeEntry() {
  const toutPerimer = useInvalidationDeLaPorteeDesCompteurs();
  return useMutation({
    mutationFn: ({ kind, value }: { kind: ScopeKind; value: string }) =>
      apiClient.addCounterScopeEntry(kind, value),
    onSuccess: toutPerimer,
  });
}

export function useRemoveCounterScopeEntry() {
  const toutPerimer = useInvalidationDeLaPorteeDesCompteurs();
  return useMutation({
    mutationFn: ({ kind, entryId }: { kind: ScopeKind; entryId: number }) =>
      apiClient.removeCounterScopeEntry(kind, entryId),
    onSuccess: toutPerimer,
  });
}

export function useSetCounterScopeAmbiguity() {
  const toutPerimer = useInvalidationDeLaPorteeDesCompteurs();
  return useMutation({
    mutationFn: ({
      kind,
      entryId,
      ambiguous,
    }: {
      kind: ScopeKind;
      entryId: number;
      ambiguous: boolean;
    }) => apiClient.setCounterScopeAmbiguity(kind, entryId, ambiguous),
    onSuccess: toutPerimer,
  });
}

// ── Variantes de club (#635) ─────────────────────────────────────────────────

export function useClubAliases() {
  return useQuery({
    queryKey: queryKeys.clubAliases(),
    queryFn: () => apiClient.getClubAliases(),
    retry: false,
  });
}

export function useAddClubAlias() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ canonical_name, alias }: { canonical_name: string; alias: string }) =>
      apiClient.addClubAlias(canonical_name, alias),
    // Tout le cache est périmé, même raison que `useAddCounterScopeEntry` :
    // ceci change ce que « Top clubs » et le filtre du classement affichent
    // sur potentiellement toutes les épreuves.
    onSuccess: () => qc.invalidateQueries(),
  });
}

export function useRemoveClubAlias() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (entryId: number) => apiClient.removeClubAlias(entryId),
    onSuccess: () => qc.invalidateQueries(),
  });
}

// ── Groupes d'appartenance (#241) ────────────────────────────────────────────

export function useGroups() {
  return useQuery({
    queryKey: queryKeys.groups(),
    queryFn: () => apiClient.listGroups(),
  });
}

/**
 * La composition d'un groupe, chargée **à l'ouverture** de son détail.
 *
 * `enabled` plutôt qu'un appel au montage, comme pour l'impact d'une
 * suppression : une liste de dix groupes ne doit pas demander dix compositions
 * que personne ne regardera.
 */
export function useGroup(groupId: number, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.group(groupId),
    queryFn: () => apiClient.getGroup(groupId),
    enabled,
  });
}

/**
 * Les cinq écritures invalident la **liste**, et celles qui portent sur un
 * groupe précis invalident aussi son détail : `member_count` vit sur la liste,
 * `members` sur le détail, et un ajout déplace les deux.
 */
export function useCreateGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (groupe: { slug: string; name: string; description: string }) =>
      apiClient.createGroup(groupe),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.groups() }),
  });
}

export function useUpdateGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      champs,
    }: {
      id: number;
      champs: { name?: string; description?: string };
    }) => apiClient.updateGroup(id, champs),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.groups() });
      qc.invalidateQueries({ queryKey: queryKeys.group(id) });
    },
  });
}

export function useDeleteGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteGroup(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.groups() }),
  });
}

export function useAddGroupMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ groupId, userId }: { groupId: number; userId: number }) =>
      apiClient.addGroupMember(groupId, userId),
    onSuccess: (_donnees, { groupId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.groups() });
      qc.invalidateQueries({ queryKey: queryKeys.group(groupId) });
      // Et sa **propre** session : `GET /auth/me` rend `groups`, que le menu
      // utilisateur affiche. S'ajouter à un groupe sans la périmer laisserait
      // son propre menu mentir sur soi jusqu'au prochain rechargement.
      qc.invalidateQueries({ queryKey: queryKeys.session() });
    },
  });
}

export function useRemoveGroupMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ groupId, userId }: { groupId: number; userId: number }) =>
      apiClient.removeGroupMember(groupId, userId),
    onSuccess: (_donnees, { groupId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.groups() });
      qc.invalidateQueries({ queryKey: queryKeys.group(groupId) });
      // Et sa **propre** session : `GET /auth/me` rend `groups`, que le menu
      // utilisateur affiche. S'ajouter à un groupe sans la périmer laisserait
      // son propre menu mentir sur soi jusqu'au prochain rechargement.
      qc.invalidateQueries({ queryKey: queryKeys.session() });
    },
  });
}

// ── Calendrier des entraînements jeunes (#868, epic #863) ───────────────────

export function useTrainingSessions() {
  return useQuery({
    queryKey: queryKeys.trainingSessions(),
    queryFn: () => apiClient.listTrainingSessions(),
  });
}

/**
 * Le détail d'un entraînement, chargé **à l'ouverture** de sa fiche.
 *
 * `enabled` plutôt qu'un appel au montage, même patron que `useGroup` : un
 * calendrier de vingt séances ne doit pas demander vingt listes de
 * participants que personne ne regardera.
 */
export function useTrainingSession(sessionId: number | null) {
  return useQuery({
    queryKey: queryKeys.trainingSession(sessionId ?? 0),
    queryFn: () => apiClient.getTrainingSession(sessionId as number).catch(rendreNullSi404),
    enabled: sessionId !== null,
  });
}

export function useCreateTrainingSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (entrainement: {
      date: string;
      start_time?: string | null;
      location?: string | null;
      session_type?: string | null;
      group_ids?: number[];
    }) => apiClient.createTrainingSession(entrainement),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() }),
  });
}

export function useUpdateTrainingSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      champs,
    }: {
      id: number;
      champs: {
        date?: string;
        start_time?: string | null;
        location?: string | null;
        session_type?: string | null;
        note?: string;
        group_ids?: number[];
      };
    }) => apiClient.updateTrainingSession(id, champs),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(id) });
    },
  });
}

/** Un appel change les taux d'assiduité des groupes et des fiches de profil (#1364). */
function perimerAssiduite(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: queryKeys.trainingGroups() });
  qc.invalidateQueries({ queryKey: ["admin-profile"] });
}

export function useDeleteTrainingSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTrainingSession(id),
    onSuccess: (_donnees, id) => {
      qc.removeQueries({ queryKey: queryKeys.trainingSession(id) });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      perimerAssiduite(qc);
    },
  });
}

export function useAddTrainingParticipant() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      sessionId,
      profileId,
      present,
    }: {
      sessionId: number;
      profileId: number;
      present?: boolean;
    }) => apiClient.addTrainingParticipant(sessionId, profileId, present),
    onSuccess: (_donnees, { sessionId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(sessionId) });
      perimerAssiduite(qc);
    },
  });
}

export function useRemoveTrainingParticipant() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ sessionId, profileId }: { sessionId: number; profileId: number }) =>
      apiClient.removeTrainingParticipant(sessionId, profileId),
    onSuccess: (_donnees, { sessionId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(sessionId) });
      perimerAssiduite(qc);
    },
  });
}

/** Bascule le statut présent/absent d'un jeune déjà inscrit (#869, appel de
 * début). Ne crée jamais d'inscription — `useAddTrainingParticipant`
 * s'en charge. */
export function useSetPresence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      sessionId,
      profileId,
      present,
    }: {
      sessionId: number;
      profileId: number;
      present: boolean;
    }) => apiClient.setTrainingParticipantPresence(sessionId, profileId, present),
    onSuccess: (_donnees, { sessionId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(sessionId) });
      perimerAssiduite(qc);
    },
  });
}

// ── Groupes d'entraînement et récurrences (#1291) ────────────────────────────

/** Une composition de groupe ou une récurrence change les inscrits des séances
 * à venir, la fiche des profils et les comptes de membres : tout se périme. */
function perimerJeunes(qc: ReturnType<typeof useQueryClient>) {
  for (const queryKey of [
    queryKeys.trainingGroups(),
    ["admin-training-group"],
    queryKeys.trainingRecurrences(),
    queryKeys.trainingSessions(),
    ["admin-training-session"],
    queryKeys.profiles(),
    ["admin-profile"],
  ]) {
    qc.invalidateQueries({ queryKey });
  }
}

export function useTrainingGroups() {
  return useQuery({
    queryKey: queryKeys.trainingGroups(),
    queryFn: () => apiClient.listTrainingGroups(),
  });
}

export function useTrainingGroup(groupId: number | null) {
  return useQuery({
    queryKey: queryKeys.trainingGroup(groupId ?? 0),
    queryFn: () => apiClient.getTrainingGroup(groupId as number).catch(rendreNullSi404),
    enabled: groupId !== null,
  });
}

export function useCreateTrainingGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => apiClient.createTrainingGroup(name),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.trainingGroups() }),
  });
}

export function useRenameTrainingGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) => apiClient.renameTrainingGroup(id, name),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useDeleteTrainingGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTrainingGroup(id),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useAddTrainingGroupMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ groupId, profileId }: { groupId: number; profileId: number }) =>
      apiClient.addTrainingGroupMember(groupId, profileId),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useRemoveTrainingGroupMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ groupId, profileId }: { groupId: number; profileId: number }) =>
      apiClient.removeTrainingGroupMember(groupId, profileId),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useTrainingRecurrences() {
  return useQuery({
    queryKey: queryKeys.trainingRecurrences(),
    queryFn: () => apiClient.listTrainingRecurrences(),
  });
}

/** L'aperçu d'une récurrence (FR-011) : désactivé tant que la période n'est pas saisie. */
export function useTrainingRecurrencePreview(champs: TrainingRecurrenceInput | null) {
  return useQuery({
    queryKey: ["admin-training-recurrence-preview", champs],
    queryFn: () => apiClient.previewTrainingRecurrence(champs as TrainingRecurrenceInput),
    enabled: champs !== null,
    retry: false,
  });
}

export function useCreateTrainingRecurrence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (champs: TrainingRecurrenceInput) => apiClient.createTrainingRecurrence(champs),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useUpdateTrainingRecurrence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, champs }: { id: number; champs: Partial<TrainingRecurrenceInput> }) =>
      apiClient.updateTrainingRecurrence(id, champs),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useDeleteTrainingRecurrence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTrainingRecurrence(id),
    onSuccess: () => perimerJeunes(qc),
  });
}

// ── Profils individuels (#867, epic #863) ────────────────────────────────────

export function useProfiles() {
  return useQuery({
    queryKey: queryKeys.profiles(),
    queryFn: () => apiClient.listProfiles(),
  });
}

/**
 * Le détail d'un profil, journal compris, chargé **à l'ouverture** de l'écran
 * de détail — patron `useGroup`.
 */
export function useProfile(profileId: number | null) {
  return useQuery({
    queryKey: queryKeys.profile(profileId ?? 0),
    queryFn: () => apiClient.getProfile(profileId as number).catch(rendreNullSi404),
    enabled: profileId !== null,
  });
}

export function useCreateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (profil: {
      first_name: string;
      last_name: string;
      birth_date?: string | null;
      emergency_contact?: string;
      notes?: string;
    }) => apiClient.createProfile(profil),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.profiles() }),
  });
}

export function useUpdateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      champs,
    }: {
      id: number;
      champs: {
        first_name?: string;
        last_name?: string;
        birth_date?: string | null;
        emergency_contact?: string;
        notes?: string;
        membership_ended_on?: string | null;
      };
    }) => apiClient.updateProfile(id, champs),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profiles() });
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
      // La fin d'adhésion change les inscrits des séances à venir (#1967).
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: ["admin-training-session"] });
    },
  });
}

/** L'entrée est datée du jour **local** : laissée au serveur, elle prendrait
 * sa date UTC, la veille pour une note saisie après minuit à Paris. */
export function useAddProfileLogEntry() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, text }: { id: number; text: string }) =>
      apiClient.addProfileLogEntry(id, text, localToday()),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
    },
  });
}

export function useAddProfileMeasurement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: number;
      measured_on: string;
      event: string;
      duration_tenths: number;
      training_session_id: number | null;
    }) => apiClient.addProfileMeasurement(id, body),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
      qc.invalidateQueries({ queryKey: queryKeys.measurementEvents() });
    },
  });
}

export function useDeleteProfileMeasurement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, measurementId }: { id: number; measurementId: number }) =>
      apiClient.deleteProfileMeasurement(id, measurementId),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
      qc.invalidateQueries({ queryKey: queryKeys.measurementEvents() });
    },
  });
}

/** Les épreuves déjà saisies, proposées en suggestions du champ « Épreuve ». */
export function useMeasurementEvents() {
  return useQuery({
    queryKey: queryKeys.measurementEvents(),
    queryFn: () => apiClient.listMeasurementEvents(),
  });
}

/** Les séances du jour auxquelles ce jeune est inscrit, pour rattacher un test. */
export function useTrainingSessionsOn(profileId: number, date: string) {
  return useQuery({
    queryKey: queryKeys.trainingSessionsOn(profileId, date),
    queryFn: () => apiClient.listTrainingSessions({ profileId, date }),
    enabled: date !== "",
  });
}

// ── Composition des rôles (#115, écran #240) ─────────────────────────────────

/**
 * L'inventaire des pouvoirs, **déjà regroupé par fonctionnalité** par le serveur.
 *
 * `staleTime: Infinity` : il est servi depuis le code Python
 * (`core/permissions.py`), sans table ni migration — il ne peut changer qu'au
 * déploiement, et le redemander pendant une session ne rendrait jamais rien de
 * neuf.
 *
 * `retry: false`, comme `useRoles` : un 403 est une réponse, pas une panne. Le
 * réessayer trois fois retarde d'autant le message d'accès refusé.
 */
export function useAdminPermissions() {
  return useQuery({
    queryKey: queryKeys.adminPermissions(),
    queryFn: () => apiClient.listPermissions(),
    staleTime: Infinity,
    retry: false,
  });
}

/**
 * Les trois gestes de composition périment **les rôles, la session et les
 * utilisateurs**.
 *
 * La session, parce que recomposer un rôle qu'on porte soi-même est le cas
 * nominal — c'est le seul rôle qu'un administrateur ait toujours sous la main.
 * Sans elle, `session.permissions` reste sur l'ancien état et la grille continue
 * de figer des cases que l'on porte désormais.
 *
 * Les utilisateurs, parce que `UserRolesTable` (#239) affiche le **nom** des
 * rôles attribués : c'est le symétrique exact de ce que font `useGrantRole` et
 * `useRevokeRole` sur `roles()` pour le compte de porteurs.
 */
function useRoleMutation<TVariables, TData>(
  mutationFn: (variables: TVariables) => Promise<TData>,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.roles() });
      qc.invalidateQueries({ queryKey: queryKeys.session() });
      qc.invalidateQueries({ queryKey: queryKeys.adminUsers() });
    },
  });
}

export function useCreateRole() {
  return useRoleMutation((body: RoleCreate) => apiClient.createRole(body));
}

export function useUpdateRole() {
  return useRoleMutation(({ id, champs }: { id: number; champs: RoleUpdate }) =>
    apiClient.updateRole(id, champs),
  );
}

export function useDeleteRole() {
  return useRoleMutation((id: number) => apiClient.deleteRole(id));
}

// ── Retours utilisateurs (#267) ──────────────────────────────────────────────

/** `statut` à `"tous"` rend toute la table : la file affiche alors l'historique. */
export function useFeedbackList(
  sort: "created_at" | "type" | "status",
  order: "asc" | "desc",
  statut: Feedback["status"] | "tous",
) {
  return useQuery({
    queryKey: queryKeys.feedbackList(sort, order, statut),
    queryFn: () => apiClient.listFeedback(sort, order, statut === "tous" ? undefined : statut),
    // Le filtre change à chaque clic de la barre : sans cela, la file clignote
    // vers son squelette entre deux statuts déjà chargés.
    placeholderData: (precedent) => precedent,
  });
}

/**
 * Le nombre de signalements par statut (#500) — ce qui remplit « N nouveaux »
 * et le décompte de chaque filtre.
 *
 * Une requête à part, jamais un comptage sur la liste affichée : celle-ci est
 * filtrée, donc elle ne peut pas dire combien de lignes portent les trois
 * autres statuts.
 *
 * `actif` sert la pastille de la nav (#726), montée sur **toutes** les
 * pages — même patron que `useAdminCoursesCount`. `FeedbackTable`, seul autre
 * appelant, ne le passe pas : sa page exige déjà `feedback:read`.
 */
export function useFeedbackCounts(actif = true) {
  return useQuery({
    queryKey: queryKeys.feedbackCounts(),
    queryFn: () => apiClient.countFeedback(),
    enabled: actif,
  });
}

/**
 * Le détail complet d'un signalement, chargé **à l'ouverture** de sa modale.
 *
 * `enabled` plutôt qu'un appel au montage : même raison que `useGroup` — une
 * liste de signalements ne doit pas déclencher un détail par ligne pour un
 * geste que personne n'a demandé.
 */
export function useFeedback(id: number | null) {
  return useQuery({
    queryKey: queryKeys.feedback(id ?? 0),
    queryFn: () => apiClient.getFeedback(id as number),
    enabled: id !== null,
  });
}

/**
 * Change le statut d'un signalement. Périme la liste **et** le détail : la
 * liste affiche le statut de chaque ligne, le détail celui qu'on vient de
 * changer — les deux mentiraient sinon jusqu'au prochain montage.
 */
export function useUpdateFeedbackStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: Feedback["status"] }) =>
      apiClient.updateFeedbackStatus(id, { status }),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: ["admin-feedback"] });
      qc.invalidateQueries({ queryKey: queryKeys.feedback(id) });
    },
  });
}

/** Enregistre l'URL de l'issue créée à la main — aucun appel à l'API GitHub. */
export function useUpdateFeedbackGithubUrl() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, githubUrl }: { id: number; githubUrl: string }) =>
      apiClient.updateFeedbackGithubUrl(id, githubUrl),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: ["admin-feedback"] });
      qc.invalidateQueries({ queryKey: queryKeys.feedback(id) });
    },
  });
}

// ── Journal d'administration (#501) ─────────────────────────────────────────

export const TAILLE_PAGE_JOURNAL = 20;

export function useAdminActionLog(page = 1) {
  return useQuery({
    queryKey: queryKeys.adminActionLog(page),
    queryFn: () => apiClient.getActionLog(page, TAILLE_PAGE_JOURNAL),
    placeholderData: (precedent) => precedent,
  });
}

// ── Validation admin des déclarations de crédit d'athlète (#779/#817) ────────

export function usePendingVolunteerActions() {
  return useQuery({
    queryKey: queryKeys.pendingVolunteerActions(),
    queryFn: () => apiClient.listPendingVolunteerActions(),
  });
}

export function useAcceptVolunteerAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.acceptVolunteerAction(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.pendingVolunteerActions() }),
  });
}

export function useRejectVolunteerAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.rejectVolunteerAction(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.pendingVolunteerActions() }),
  });
}

/**
 * Suppression d'une déclaration (#818), commune aux deux écrans où elle
 * s'affiche (file d'attente, fiche athlète) — chacun invalide une query key
 * différente, donc pas d'`onSuccess` fixé ici : l'appelant le passe à
 * `mutateAsync(id, { onSuccess })`.
 */
export function useDeleteVolunteerAction() {
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteVolunteerAction(id),
  });
}

/** Les oppositions appliquées (#334), les plus récentes d'abord. */
export function useOppositions() {
  return useQuery({ queryKey: queryKeys.oppositions(), queryFn: () => apiClient.listOppositions() });
}

/** Applique une opposition : résultats et fiches changent, tout ce qui les montre est périmé. */
export function useApplyOpposition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: OppositionIdentity & { requested_on: string }) => apiClient.applyOpposition(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.oppositions() });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.coureurs });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.ficheCoureur });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.detailEpreuve });
      qc.invalidateQueries({ queryKey: CACHES_ADMIN.resultatsPublics });
    },
  });
}

// ── Licenciés du club (#1202) ────────────────────────────────────────────────

export function useClubMembers(season: number) {
  return useQuery({
    queryKey: queryKeys.clubMembers(season),
    queryFn: () => apiClient.getClubMembers(season),
    retry: false,
  });
}

// Tout le cache est périmé après une écriture, même raison que
// `useAddCounterScopeEntry` : un licencié rattaché change ce que tous les
// compteurs du club additionnent.
export function useSyncClubMembers() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.syncClubMembers(),
    onSuccess: () => qc.invalidateQueries(),
  });
}

export function useImportClubMembers() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ season, file }: { season: number; file: File }) =>
      apiClient.importClubMembers(season, file),
    onSuccess: () => qc.invalidateQueries(),
  });
}

export function useLinkClubMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ memberId, athleteId }: { memberId: number; athleteId: number }) =>
      apiClient.linkClubMember(memberId, athleteId),
    onSuccess: () => qc.invalidateQueries(),
  });
}

export function useUnlinkClubMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (memberId: number) => apiClient.unlinkClubMember(memberId),
    onSuccess: () => qc.invalidateQueries(),
  });
}

// ── Adresses d'adhérents (#1334) ─────────────────────────────────────────────
// Aucun compteur n'en dépend : une écriture ne périme que la liste, toutes
// saisons confondues (`counting_season` et `seasons` bougent avec elle).

const MEMBER_EMAILS = ["member-emails"] as const;

export function useMemberEmails(season: number) {
  return useQuery({
    queryKey: queryKeys.memberEmails(season),
    queryFn: () => apiClient.getMemberEmails(season),
    retry: false,
  });
}

export function useImportMemberEmails() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ season, file }: { season: number; file: File }) =>
      apiClient.importMemberEmails(season, file),
    onSuccess: () => qc.invalidateQueries({ queryKey: MEMBER_EMAILS }),
  });
}

export function useAddMemberEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ email, season }: { email: string; season: number }) =>
      apiClient.addMemberEmail(email, season),
    onSuccess: () => qc.invalidateQueries({ queryKey: MEMBER_EMAILS }),
  });
}

export function useRemoveMemberEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.removeMemberEmail(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: MEMBER_EMAILS }),
  });
}

// ── Demandes d'adhésion (#1785) ──────────────────────────────────────────────

export function useMemberRequests() {
  return useQuery({
    queryKey: queryKeys.memberRequests(),
    queryFn: () => apiClient.getMemberRequests(),
    retry: false,
  });
}

export function useDecideMemberRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, createdAt, decision }: { id: number; createdAt: string; decision: "approve" | "reject" }) =>
      decision === "approve" ? apiClient.approveMemberRequest(id, createdAt) : apiClient.rejectMemberRequest(id, createdAt),
    onSuccess: () => {
      // Une validation ajoute l'adresse du compte à la liste des adhérents.
      void qc.invalidateQueries({ queryKey: MEMBER_EMAILS });
      return qc.invalidateQueries({ queryKey: queryKeys.memberRequests() });
    },
    // Une demande changée depuis l'affichage est refusée : montrer sa version actuelle.
    onError: () => qc.invalidateQueries({ queryKey: queryKeys.memberRequests() }),
  });
}

// ── Rattachements de fiche (#1325) ───────────────────────────────────────────
// La pastille suit d'elle-même : toute mutation réussie invalide les compteurs
// du rail (`app/providers.tsx`).

export function useAthleteClaims() {
  return useQuery({
    queryKey: queryKeys.athleteClaims(),
    queryFn: () => apiClient.getAthleteClaims(),
    retry: false,
  });
}

export function useDecideAthleteClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, createdAt, decision }: { id: number; createdAt: string; decision: "approve" | "reject" }) =>
      decision === "approve" ? apiClient.approveAthleteClaim(id, createdAt) : apiClient.rejectAthleteClaim(id, createdAt),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.athleteClaims() });
      // Une validation ajoute un compte à la liste des rattachés (#1633).
      return qc.invalidateQueries({ queryKey: queryKeys.athleteLinks() });
    },
    // Une demande changée depuis l'affichage est refusée : montrer sa version actuelle.
    onError: () => qc.invalidateQueries({ queryKey: queryKeys.athleteClaims() }),
  });
}

export function useResultClaims() {
  return useQuery({
    queryKey: queryKeys.resultClaims(),
    queryFn: () => apiClient.getResultClaims(),
    retry: false,
  });
}

export function useDecideResultClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decision }: { id: number; decision: "approve" | "reject" }) =>
      decision === "approve" ? apiClient.approveResultClaim(id) : apiClient.rejectResultClaim(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.resultClaims() }),
  });
}

export function useAthleteLinks() {
  return useQuery({
    queryKey: queryKeys.athleteLinks(),
    queryFn: () => apiClient.getAthleteLinks(),
    retry: false,
  });
}

export function useDetachAthleteLink() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (userId: number) => apiClient.detachAthleteLink(userId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.athleteLinks() }),
  });
}

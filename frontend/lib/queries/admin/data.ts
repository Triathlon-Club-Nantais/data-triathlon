import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";
import type {
  AdminAthleteUpdate,
  AdminBadgeCounts,
  OppositionIdentity,
  AdminCourseUpdate,
} from "@/lib/types";

/** Reporte la taille d'une liste de revue sur sa pastille, sans la redemander (#1352). */
function seedBadge(qc: QueryClient, key: "duplicates" | "identities", total: number) {
  qc.setQueryData<AdminBadgeCounts>(queryKeys.adminBadgeCounts(), (old) =>
    old && key in old ? { ...old, [key]: total } : old,
  );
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

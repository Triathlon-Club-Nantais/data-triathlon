import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";
import type { Feedback } from "@/lib/types";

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

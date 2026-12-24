import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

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

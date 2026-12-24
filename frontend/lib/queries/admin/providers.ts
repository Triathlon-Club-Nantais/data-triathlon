import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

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

export function useMarkProviderHandled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.markProviderHandled(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.pendingProviders() }),
  });
}

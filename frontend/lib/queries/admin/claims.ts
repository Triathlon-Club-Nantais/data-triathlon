import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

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

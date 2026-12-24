import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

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

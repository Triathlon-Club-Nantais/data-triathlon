import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

// ── Journal d'administration (#501) ─────────────────────────────────────────

export const TAILLE_PAGE_JOURNAL = 20;

export function useAdminActionLog(page = 1) {
  return useQuery({
    queryKey: queryKeys.adminActionLog(page),
    queryFn: () => apiClient.getActionLog(page, TAILLE_PAGE_JOURNAL),
    placeholderData: (precedent) => precedent,
  });
}

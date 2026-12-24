import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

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

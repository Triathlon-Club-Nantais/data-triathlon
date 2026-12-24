import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";

/** Carrière entière de l'athlète : une seule requête, partagée par le cache de tout Mon espace. */
export function useCarriere(athleteId: number | undefined, federalOnly: boolean) {
  return useQuery({
    queryKey: ["mon-espace", "carriere", athleteId, federalOnly],
    queryFn: () => apiClient.getAthlete(athleteId!, { federal_only: federalOnly }),
    enabled: athleteId !== undefined,
    retry: false,
  });
}

import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";

/** Carrière entière de l'athlète. Appelé par `MonEspace` seul : un second observateur relancerait la requête à son montage. */
export function useCarriere(athleteId: number | undefined, federalOnly: boolean) {
  return useQuery({
    queryKey: ["mon-espace", "carriere", athleteId, federalOnly],
    queryFn: () => apiClient.getAthlete(athleteId!, { federal_only: federalOnly }),
    enabled: athleteId !== undefined,
    retry: false,
  });
}

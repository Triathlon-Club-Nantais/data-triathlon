import { useQuery, useQueryClient } from "@tanstack/react-query";

/**
 * État qui survit à la sortie de l'écran, dans le cache React Query : en mémoire
 * seule (appareils partagés, données de mineurs), vidé avec la session.
 */
export function useMemoire<T>(queryKey: readonly unknown[], initiale: T) {
  const client = useQueryClient();
  const { data } = useQuery({ queryKey, queryFn: () => initiale, initialData: initiale, enabled: false, gcTime: Infinity });
  // Rien n'est recréé une fois la mémoire vidée : un envoi en vol n'y réécrit pas.
  const ecrire = (modifier: (actuelle: T) => T) =>
    client.setQueryData<T>(queryKey, (actuelle) => (actuelle === undefined ? undefined : modifier(actuelle)));
  return [data !== undefined ? data : initiale, ecrire] as const;
}

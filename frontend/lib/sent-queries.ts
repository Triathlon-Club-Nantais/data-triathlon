/**
 * Requêtes de `/resultats` demandées et pas encore posées dans l'URL, dans l'ordre d'envoi (#2064).
 * Partagées entre les filtres, le tri, la portée et la saison : chacun réécrit l'adresse entière.
 */
export const sentQueries = new Set<string>();

/** Demande née hors de `ResultsFilters` et qui change ses filtres : ses champs la suivent tout de suite. */
export const FILTERS_REPLACED = "resultats:filters-replaced";

/** Tant qu'une navigation tarde, l'URL rend l'ancienne adresse : la dernière demande fait foi. */
export function latestQuery(current: string): string {
  return [...sentQueries].at(-1) ?? current;
}

export function recordQuery(query: string, current: string) {
  // Revenir à l'adresse affichée ne la changera pas : rien ne resterait à attendre.
  if (query === current) sentQueries.clear();
  else {
    sentQueries.delete(query);
    sentQueries.add(query);
  }
}

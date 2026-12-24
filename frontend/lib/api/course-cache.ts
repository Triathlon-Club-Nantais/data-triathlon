/** Data Cache de la synthèse et des sources d'une épreuve (#2009). */
export const COURSE_CACHE_TAG = "course-data";
export const COURSE_CACHE_PURGE_PATH = "/cache/courses";

/**
 * À attendre après toute écriture faite depuis le navigateur, avant le
 * `router.refresh()` : sans purge, la page relirait la valeur d'avant.
 */
export async function purgeCourseCache(): Promise<void> {
  if (typeof window === "undefined") return;
  try {
    await fetch(COURSE_CACHE_PURGE_PATH, { method: "POST", signal: AbortSignal.timeout(5_000) });
  } catch {
    // L'écriture a réussi : la fenêtre de 30 s rattrapera la purge manquée.
  }
}

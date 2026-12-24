"use client";
import { useEffect } from "react";
import { TAILLE_PAGE_ADMIN, useAdminCourses, useAdminCoursesCount } from "@/lib/queries/admin/data";

/**
 * Quitte une page vide au-delà de la première (#1974) : sa dernière ligne vient
 * d'être traitée, ou l'adresse vise trop loin. Rend `true` tant que la liste
 * affichée ne prouve pas que tout est vide ; l'écran garde alors son squelette.
 */
export function useLeaveEmptyPage(
  page: number,
  list: ReturnType<typeof useAdminCourses>,
  count: ReturnType<typeof useAdminCoursesCount>,
  goTo: (page: number) => void,
): boolean {
  const empty = list.data?.length === 0;
  // `isPlaceholderData` : une relance suspendue n'est plus `isFetching`, et `data`
  // est encore celle de la page quittée.
  const settled = !list.isFetching && !list.isPlaceholderData && !count.isFetching && !list.error;
  const total = count.data?.total ?? 0;
  const leaving = empty && settled && page > 1;
  // `page - 1` borne un total périmé, qui renverrait sur la même page vide.
  const target = Math.max(1, Math.min(page - 1, Math.ceil(total / TAILLE_PAGE_ADMIN)));

  useEffect(() => {
    if (leaving) goTo(target);
    // `goTo` change à chaque rendu : seule la destination relance le saut.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [leaving, target]);

  return empty && !list.error && (page > 1 || list.isPlaceholderData);
}

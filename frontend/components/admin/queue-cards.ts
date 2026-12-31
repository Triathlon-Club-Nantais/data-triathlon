import { useCallback, useRef } from "react";

/**
 * Classes communes aux files de décision du back-office.
 *
 * `QUEUE_CARDS` se pose sur `Table` : sous `sm`, chaque ligne devient une carte,
 * pour que la personne, les indices et les boutons (44 px) tiennent ensemble à
 * 360 px. Un seul arbre, contrairement à `LigneCarte` : les gestes ne sont pas
 * montés deux fois. Surcharger `display` peut retirer la sémantique de tableau,
 * d'où les `role` explicites des tables qui l'emploient (`tableaux.md`).
 */
export const QUEUE_CARDS =
  "max-sm:block max-sm:[&_thead]:sr-only max-sm:[&_tbody]:block " +
  "max-sm:[&_tbody_tr]:grid max-sm:[&_tbody_tr]:gap-2 max-sm:[&_tbody_tr]:p-4 " +
  "max-sm:[&_td]:block max-sm:[&_td]:p-0 max-sm:[&_td]:whitespace-normal max-sm:[&_td]:wrap-anywhere " +
  "max-sm:[&_button]:h-11 max-sm:[&_button]:flex-1";

/**
 * Mêmes cartes que `QUEUE_CARDS`, mais sur la largeur du `@container` qui
 * entoure la table : de 640 à 900 px la barre latérale laisse moins que le
 * tableau, et les actions sortaient du cadre (#2303, #2310).
 *
 * Un seuil par largeur de tableau, pour ne pas mettre en cartes un tableau qui
 * tient. Les trois chaînes sont écrites en entier : Tailwind ne génère que les
 * classes qu'il lit telles quelles.
 */
export const QUEUE_CARDS_BELOW_30REM =
  "@max-[30rem]:block @max-[30rem]:[&_thead]:sr-only @max-[30rem]:[&_tbody]:block " +
  "@max-[30rem]:[&_tbody_tr]:grid @max-[30rem]:[&_tbody_tr]:gap-2 @max-[30rem]:[&_tbody_tr]:p-4 " +
  "@max-[30rem]:[&_td]:block @max-[30rem]:[&_td]:p-0 @max-[30rem]:[&_td]:whitespace-normal @max-[30rem]:[&_td]:wrap-anywhere " +
  "@max-[30rem]:[&_button]:h-11 @max-[30rem]:[&_button]:flex-1";
export const QUEUE_CARDS_BELOW_44REM =
  "@max-[44rem]:block @max-[44rem]:[&_thead]:sr-only @max-[44rem]:[&_tbody]:block " +
  "@max-[44rem]:[&_tbody_tr]:grid @max-[44rem]:[&_tbody_tr]:gap-2 @max-[44rem]:[&_tbody_tr]:p-4 " +
  "@max-[44rem]:[&_td]:block @max-[44rem]:[&_td]:p-0 @max-[44rem]:[&_td]:whitespace-normal @max-[44rem]:[&_td]:wrap-anywhere " +
  "@max-[44rem]:[&_button]:h-11 @max-[44rem]:[&_button]:flex-1";
export const QUEUE_CARDS_BELOW_52REM =
  "@max-[52rem]:block @max-[52rem]:[&_thead]:sr-only @max-[52rem]:[&_tbody]:block " +
  "@max-[52rem]:[&_tbody_tr]:grid @max-[52rem]:[&_tbody_tr]:gap-2 @max-[52rem]:[&_tbody_tr]:p-4 " +
  "@max-[52rem]:[&_td]:block @max-[52rem]:[&_td]:p-0 @max-[52rem]:[&_td]:whitespace-normal @max-[52rem]:[&_td]:wrap-anywhere " +
  "@max-[52rem]:[&_button]:h-11 @max-[52rem]:[&_button]:flex-1";

/** La file reçoit le focus après une décision : la ligne qui le portait disparaît. */
export const QUEUE_FOCUS =
  "rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--tcn-orange)]";

/**
 * `ref` de la file et rappel à appeler après une décision. La réponse du serveur
 * peut arriver quand la personne tape déjà ailleurs : le focus n'est repris que
 * s'il est perdu ou resté dans la file, hors d'un champ de saisie. Sans `preventScroll`, la page saute et la
 * barre mobile masque le premier nom.
 */
export function useQueueFocus() {
  const ref = useRef<HTMLDivElement>(null);
  const refocus = useCallback(() => {
    const active = document.activeElement;
    if (active?.matches("select, input, textarea")) return;
    if (active === document.body || ref.current?.contains(active)) ref.current?.focus({ preventScroll: true });
  }, []);
  return [ref, refocus] as const;
}

/**
 * `finalFocus` d'un dialog fermé par une décision. La file est focalisée ici :
 * rendue à Base UI, non tabulable, elle le ferait viser son premier bouton.
 * Sans file (renoncement), Base UI rend le focus au déclencheur.
 */
export function queueFinalFocus(queue: HTMLElement | null | undefined) {
  if (!queue) return true;
  queue.focus({ preventScroll: true });
  return false;
}

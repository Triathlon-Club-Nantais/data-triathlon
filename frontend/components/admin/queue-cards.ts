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

/** La file reçoit le focus après une décision : la ligne qui le portait disparaît. */
export const QUEUE_FOCUS =
  "rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--tcn-orange)]";

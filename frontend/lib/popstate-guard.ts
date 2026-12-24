/**
 * Passe le retour du navigateur à la saisie à protéger avant le routeur.
 *
 * Sur `window`, `popstate` suit l'ordre d'inscription, capture ou non : l'écoute
 * doit donc être posée avant l'App Router, d'où l'import par `instrumentation-client`.
 */
export const popStateGuards = new Set<(e: PopStateEvent) => void>();

let laisserPasser = false;

/** Le prochain retour a été accepté : aucune saisie ne le reprend. */
export function allowNextPopState() {
  laisserPasser = true;
}

if (typeof window !== "undefined") {
  window.addEventListener("popstate", (e) => {
    if (laisserPasser) laisserPasser = false;
    else popStateGuards.values().next().value?.(e);
  });
}

"use client";
import { useCallback, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { allowNextPopState, popStateGuards } from "@/lib/popstate-guard";

/** Le lien interne qu'un clic s'apprête à suivre dans cet onglet, sinon `null`. */
function destination(e: MouseEvent): string | null {
  if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return null;
  const lien = (e.target as Element).closest?.("a[href]") as HTMLAnchorElement | null;
  if (!lien || (lien.target && lien.target !== "_self") || lien.hasAttribute("download")) return null;
  const url = new URL(lien.href);
  if (url.origin !== location.origin) return null;
  if (url.pathname === location.pathname && url.search === location.search) return null;
  return url.pathname + url.search + url.hash;
}

/**
 * Demande confirmation avant de perdre une saisie : lien interne, retour du
 * navigateur, fermeture de l'onglet. Rend `peutQuitter`, pour les sorties que
 * l'écran gère lui-même (fermeture d'une fenêtre).
 */
export function useUnsavedGuard(enJeu: boolean, description: string) {
  const confirmer = useDangerConfirm();
  const router = useRouter();
  const demandeOuverte = useRef(false);

  const peutQuitter = useCallback(
    async () =>
      !enJeu ||
      confirmer({
        titre: "Quitter sans enregistrer ?",
        description,
        libelleAction: "Quitter sans enregistrer",
        libelleAnnulation: "Continuer la modification",
      }),
    [enJeu, description, confirmer],
  );

  useEffect(() => {
    if (!enJeu) return;
    // L'App Router n'offre rien pour retenir un retour : on revient sur la page
    // avant qu'il ne l'apprenne, puis on rejoue le retour s'il est accepté.
    const index = () => window.navigation?.currentEntry?.index;
    const ici = index();
    const adresse = () => location.pathname + location.search;
    const page = adresse();
    let retourEnCours = false;
    let ecart = -1;

    async function auRetour(e: PopStateEvent) {
      if (retourEnCours) {
        e.stopImmediatePropagation();
        retourEnCours = false;
        return;
      }
      // Une ancre de la page émet aussi `popstate`, sans rien quitter.
      if (adresse() === page) return;
      e.stopImmediatePropagation();
      const la = index();
      ecart = ici !== undefined && la !== undefined && la !== ici ? la - ici : -1;
      retourEnCours = true;
      history.go(-ecart);
      if (demandeOuverte.current) return;
      demandeOuverte.current = true;
      const accord = await peutQuitter();
      demandeOuverte.current = false;
      if (!accord) return;
      allowNextPopState();
      history.go(ecart);
    }

    async function auClic(e: MouseEvent) {
      const url = destination(e);
      if (!url) return;
      e.preventDefault();
      if (await peutQuitter()) router.push(url);
    }

    const aLaFermeture = (e: BeforeUnloadEvent) => e.preventDefault();

    popStateGuards.add(auRetour);
    window.addEventListener("click", auClic, true);
    window.addEventListener("beforeunload", aLaFermeture);
    return () => {
      popStateGuards.delete(auRetour);
      window.removeEventListener("click", auClic, true);
      window.removeEventListener("beforeunload", aLaFermeture);
    };
  }, [enJeu, peutQuitter, router]);

  return peutQuitter;
}

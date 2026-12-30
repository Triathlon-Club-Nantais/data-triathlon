import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { cache, type ReactNode } from "react";
import { BookOpen } from "lucide-react";
import { SiteAccessGate } from "@/components/site-access/SiteAccessGate";
import { SiteAccessOpenMarker } from "@/components/site-access/site-access-open";
import { ApiError } from "@/lib/api/client";
import { apiServer } from "@/lib/api/server";
import { connexionAdherent } from "@/lib/site-access-login";

/** Le backend n'a pas répondu, ou a répondu autre chose que 200/401 : "invalide" n'est pas établi. */
const INDISPONIBLE = Symbol("accès site indisponible");

/**
 * Le sentinelle, en journalisant d'abord ce qui a échoué — même idiome que
 * `admin/layout.tsx` : la même conduite (laisser passer plutôt que fermer un
 * incident) mais un diagnostic différent selon le statut, sans quoi la garde
 * se dégraderait en silence.
 */
function panne(erreur: unknown): typeof INDISPONIBLE {
  // Les signaux internes de Next (rendu dynamique au prérendu) repartent (#1532).
  unstable_rethrow(erreur);
  // Un contrôle hors délai mène à l'écran d'erreur, sans rien rendre (#1915).
  if (erreur instanceof Error && erreur.name === "TimeoutError") throw erreur;
  const statut = erreur instanceof ApiError ? erreur.status : "sans réponse";
  console.error(`[site-access] session indisponible (${statut}) : ${erreur}`);
  return INDISPONIBLE;
}

/** Un seul appel par requête, partagé entre le layout et la page. */
const accessState = cache(async () => {
  try {
    return await apiServer.checkSiteAccess();
  } catch (erreur) {
    return panne(erreur);
  }
});

const codeScreen = cache(async () => {
  return <SiteAccessGate connexion={await connexionAdherent()} />;
});

/**
 * Garde de **page** (#1915). Next rend la page en même temps que ses layouts et
 * la sérialise dans le flux RSC même quand le layout ne l'affiche pas : sans
 * elle, le contenu partait avant la réponse du contrôle, et à un anonyme.
 * Toute page serveur du groupe passe par là (`app/routes-garde-site.test.ts`).
 */
export function guardPage<A extends unknown[], R extends ReactNode | Promise<ReactNode>>(page: (...args: A) => R) {
  return async (...args: A) => ((await accessState()) === false ? codeScreen() : page(...args));
}

export async function SiteAccessGuard({ children }: { children: ReactNode }) {
  const acces = await accessState();
  // `=== false` et non `!acces` : seul un 401 **avéré** dit que le cookie est
  // absent ou invalide. Une panne rend le sentinelle, et ne doit jamais être
  // lue comme un refus — cf. `admin/layout.tsx` pour le même raisonnement.
  //
  // Le formulaire est rendu **à la place** des enfants, et non par une
  // redirection vers `/acces` : un layout serveur ne reçoit ni le chemin
  // demandé ni les `searchParams` (Next 16), donc `redirect("/acces")` perdait
  // la destination — quelqu'un qui suivait un lien partagé vers `/courses/42`
  // saisissait le mot de passe et atterrissait sur le tableau de bord (relevé
  // en revue de #513). Sur place, l'URL ne bouge pas : le rafraîchissement qui
  // suit la connexion rejoue ce layout, cookie en main, et rend la page
  // demandée. Il n'y a plus de destination à transporter, donc pas de
  // paramètre `next` à valider contre la redirection ouverte — et toujours pas
  // de `middleware.ts`, seul autre endroit d'où le chemin serait lisible.
  //
  // `/acces` reste une route à part entière, cible d'une navigation directe et
  // point d'entrée après une déconnexion : c'est le même formulaire, avec
  // `apres="accueil"` puisqu'il n'y a là aucune page demandée à rejouer.
  if (acces === false) {
    return codeScreen();
  }
  return (
    <>
      {/* Lien fixe vers le guide (#865), hors de `nav.config.ts` depuis #878 :
          retiré du rail pour ne pas concurrencer les destinations réelles sur
          l'entrée la plus fréquentée de la nav — même arbitrage, et même
          habillage discret, que le guide admin (`app/admin/layout.tsx`). */}
      <div
        className="mx-auto flex justify-end px-4 pt-4 sm:px-8 md:px-10 print:hidden"
        style={{ maxWidth: "var(--tcn-content-max)" }}
      >
        <Link
          href="/guide"
          // 44 px sous md (#1510) ; `.tcn-cible-tactile` porterait le lien de 20 à 28 px sur bureau.
          className="inline-flex items-center gap-1.5 max-md:min-h-11 text-sm font-medium text-[var(--tcn-text-faint)] transition-colors hover:text-foreground"
        >
          <BookOpen className="size-4" aria-hidden />
          Guide
        </Link>
      </div>
      {/* Accès avéré seulement (ni refus, ni panne) : c'est lui qui ouvre le
          geste « Oublier le code d'accès » du pied de page (#1057). */}
      {acces === true && <SiteAccessOpenMarker />}
      {children}
    </>
  );
}

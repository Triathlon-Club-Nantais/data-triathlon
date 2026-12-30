import type { ReactNode } from "react";
import { unstable_rethrow } from "next/navigation";
import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import { EN_TETE_BENEVOLAT } from "@/components/benevolat/en-tete";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { UnavailableScreen } from "@/components/layout/UnavailableScreen";
import { destinationVisible, rankOf } from "@/components/layout/nav.config";
import { guardPage } from "@/components/site-access/site-access-guard";
import { InvitationMonEspace } from "@/components/mon-espace/InvitationMonEspace";
import { ApiError } from "@/lib/api/client";
import { apiServer } from "@/lib/api/server";
import type { SessionUser } from "@/lib/types";

/**
 * Déclaration de bénévolat, ouverte à l'adhérent rattaché à sa fiche (#1976) :
 * même règle que le rail, les autres lisent comment y accéder. Garde d'écran
 * seulement, l'API n'exige que le code du site (#809).
 *
 * Une session **illisible** (5xx, réseau) n'est pas une session sans fiche :
 * elle rend l'indisponibilité du site plutôt que d'affirmer un refus.
 *
 * Monte aussi le dialog de confirmation partagé (#499), nécessaire à la
 * suppression.
 */
async function BenevolatLayout({ children }: { children: ReactNode }) {
  let session: SessionUser | null;
  try {
    session = await apiServer.getSession();
  } catch (erreur) {
    // Les signaux internes de Next (rendu dynamique, redirection) repartent.
    unstable_rethrow(erreur);
    const statut = erreur instanceof ApiError ? erreur.status : "sans réponse";
    console.error(`[benevolat] session indisponible (${statut}) : ${erreur}`);
    return <UnavailableScreen />;
  }
  if (!destinationVisible("/benevolat", new Set(session?.permissions ?? []), rankOf(session))) {
    return (
      <PageShell>
        <div className="space-y-6">
          <PageHeader {...EN_TETE_BENEVOLAT} description={undefined} />
          <InvitationMonEspace
            session={session}
            intro="La déclaration de bénévolat est réservée aux membres du club dont le compte est rattaché à leur fiche d'athlète."
          />
        </div>
      </PageShell>
    );
  }
  return <DangerConfirmProvider>{children}</DangerConfirmProvider>;
}

export default guardPage(BenevolatLayout);

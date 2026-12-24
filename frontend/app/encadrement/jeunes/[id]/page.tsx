import type { Metadata } from "next";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { idDeRoute } from "@/lib/utils/id-de-route";
import { ProfileDetail } from "@/components/admin/ProfileDetail";

export const metadata: Metadata = { title: "Profil" };

/**
 * Détail d'un profil (#867) — route dédiée plutôt qu'une modale, pour rester
 * mobile-first et partageable (research.md D3 de la feature : un panneau
 * latéral suppose une largeur que l'écran cible, le téléphone, n'a pas).
 */
export default async function AdminJeunePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ appel?: string | string[] }>;
}) {
  const profileId = idDeRoute((await params).id);
  // Posé par « Voir le profil » depuis un appel : le retour y ramène.
  const { appel } = await searchParams;
  const retour =
    typeof appel === "string" && /^\d+$/.test(appel)
      ? { backHref: `/encadrement/jeunes/appel/${appel}`, backLabel: "Retour à l'appel" }
      : { backHref: "/encadrement/jeunes", backLabel: "Retour aux jeunes" };

  return (
    <PageShell>
      <div className="space-y-10">
        <PageHeader title="Profil" {...retour} />
        <ProfileDetail profileId={profileId} />
      </div>
    </PageShell>
  );
}

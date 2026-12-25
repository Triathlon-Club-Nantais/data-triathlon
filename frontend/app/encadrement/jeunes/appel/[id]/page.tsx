import type { Metadata } from "next";
import { PageShell } from "@/components/layout/PageShell";
import { idDeRoute } from "@/lib/utils/id-de-route";
import { AppelPresence } from "@/components/admin/jeunes/AppelPresence";

export const metadata: Metadata = { title: "Appel" };

/**
 * L'appel d'une séance donnée (#869, epic #863) — route dédiée plutôt qu'une
 * modale, même raisonnement que le détail d'un profil (#867) : mobile-first,
 * et partageable en cas de relais entre deux encadrants.
 */
export default async function AdminJeuneAppelPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ profil?: string | string[] }>;
}) {
  const sessionId = idDeRoute((await params).id);
  // Posé par les séances à relire d'un profil : le retour y ramène.
  const { profil } = await searchParams;
  const retourProfil = typeof profil === "string" && /^\d+$/.test(profil) ? profil : undefined;

  return (
    <PageShell>
      <AppelPresence sessionId={sessionId} retourProfil={retourProfil} />
    </PageShell>
  );
}

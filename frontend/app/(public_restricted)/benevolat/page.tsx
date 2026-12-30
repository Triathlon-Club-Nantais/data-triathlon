import type { Metadata } from "next";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { MesDeclarations } from "@/components/benevolat/MesDeclarations";
import { VolunteerActionForm } from "@/components/benevolat/VolunteerActionForm";
import { EN_TETE_BENEVOLAT } from "@/components/benevolat/en-tete";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Bénévolat" };

/**
 * Crédit du quota de saison d'un athlète (#778/#809) — seul chemin de
 * déclaration de bénévolat depuis le retrait de l'auto-déclaration (#751,
 * #816). La garde est dans `layout.tsx` (#1976).
 */
function BenevolatPage() {
  return (
    <PageShell>
      <div className="space-y-6">
        <PageHeader {...EN_TETE_BENEVOLAT} />
        <VolunteerActionForm />
        <MesDeclarations />
      </div>
    </PageShell>
  );
}

export default guardPage(BenevolatPage);

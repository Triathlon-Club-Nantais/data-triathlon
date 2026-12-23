import type { Metadata } from "next";
import { PageHeader } from "@/components/layout/PageHeader";
import { ecran } from "@/components/layout/nav.config";
import { PageShell } from "@/components/layout/PageShell";
import { AdminVolunteerActionsTable } from "@/components/benevolat/AdminVolunteerActionsTable";

export const metadata: Metadata = { title: ecran("/encadrement/benevolat").title };

/**
 * Écran de validation des déclarations de crédit d'athlète (#779, jamais
 * construit avant #817) — remplace l'ancien contenu d'auto-déclaration
 * retiré par #816. L'API ne demande que `athletes:volunteer_validate` : le
 * tableau rend lui-même son refus à qui ne le porte pas (#1977).
 */
export default function AdminBenevolatPage() {
  return (
    <PageShell>
      <div className="space-y-6">
        <PageHeader {...ecran("/encadrement/benevolat")} />
        <AdminVolunteerActionsTable />
      </div>
    </PageShell>
  );
}

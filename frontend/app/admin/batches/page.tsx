import type { Metadata } from "next";
import { PageHeader } from "@/components/layout/PageHeader";
import { ecran } from "@/components/layout/nav.config";
import { PageShell } from "@/components/layout/PageShell";
import { BatchLauncher } from "@/components/admin/BatchLauncher";
import { BatchReadOnlyNotice } from "@/components/admin/BatchReadOnlyNotice";
import { BatchRunList } from "@/components/admin/BatchRunList";
import { PermissionSections } from "@/components/admin/PermissionSections";
import { SheetUpload } from "@/components/admin/SheetUpload";

export const metadata: Metadata = { title: ecran("/admin/batches").title };

/**
 * Lancer et suivre les batches (#47).
 *
 * Sous `/admin`, donc couvert par `app/admin/layout.tsx`. Cette garde ne
 * protège aucune donnée : le lancement exige `batch:run` côté API, la
 * consultation `batch:read`, et les deux sont vérifiés route par route.
 *
 * Le batch ne tourne pas dans le service web mais sur un runner : cet écran ne
 * fait que demander, puis relire.
 */
export default function AdminBatchesPage() {
  return (
    <PageShell>
      <div className="space-y-10">
        <PageHeader {...ecran("/admin/batches")}>
          {/* Le fait, dit à l'écran et plus seulement dans ce commentaire :
              l'exécution est sur un runner, pas dans l'onglet (ADM-3). En gris
              faible, il devenait le second de deux paragraphes indiscernables
              sous le titre — et c'est celui des deux qui porte une consigne. */}
          <p className="max-w-2xl text-sm font-medium text-foreground">
            Le traitement continue même si vous fermez cet onglet ; revenez ici
            pour lire le bilan.
          </p>
        </PageHeader>
        <BatchReadOnlyNotice />
        <PermissionSections
          refus={{ sujet: "batches", action: "lancer ou consulter les batches" }}
          sections={[
            {
              permission: "batch:run",
              content: (
                <>
                  <section className="space-y-4">
                    <h2 className="text-lg font-bold">Reprise de la base</h2>
                    <BatchLauncher />
                  </section>
                  <section className="space-y-4">
                    <h2 className="text-lg font-bold">Import d&apos;un fichier</h2>
                    <SheetUpload />
                  </section>
                </>
              ),
            },
            {
              permission: "batch:read",
              content: (
                <section className="space-y-4">
                  <h2 className="text-lg font-bold">Lancements récents</h2>
                  <BatchRunList />
                </section>
              ),
            },
          ]}
        />
      </div>
    </PageShell>
  );
}

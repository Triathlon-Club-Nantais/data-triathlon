import type { Metadata } from "next";
import { PageHeader } from "@/components/layout/PageHeader";
import { ecran } from "@/components/layout/nav.config";
import { PageShell } from "@/components/layout/PageShell";
import { AllowedEmailsTable } from "@/components/admin/AllowedEmailsTable";
import { BenevoleAccessConfig } from "@/components/admin/BenevoleAccessConfig";
import { PermissionSections } from "@/components/admin/PermissionSections";
import { SiteAccessConfig } from "@/components/admin/SiteAccessConfig";
import { RevokeSessionsCard } from "@/components/admin/RevokeSessionsCard";

export const metadata: Metadata = { title: ecran("/admin/acces").title };

/**
 * Premier écran de la section « Gestion des utilisateurs » (#170).
 *
 * Sous `/admin`, donc couvert par `app/admin/layout.tsx` sans rien y ajouter —
 * cette garde a été écrite pour couvrir les sous-routes à venir. Elle ne
 * protège aucune donnée : chaque ressource exige son pouvoir côté API, et
 * chaque carte ne se rend qu'à qui le porte (#1975).
 *
 * **Qui entre et qui reste entré tiennent au même endroit** (#169) : la
 * révocation par adresse vit dans le tableau, ligne par ligne, et la révocation
 * globale dans la carte ci-dessous. Les séparer aurait demandé un second écran
 * et une entrée de navigation pour un unique bouton.
 */
export default function AdminAccesPage() {
  return (
    <PageShell>
      <div className="space-y-10">
        <PageHeader {...ecran("/admin/acces")} />
        <PermissionSections
          refus={{ sujet: "accès", action: "gérer les accès et mots de passe" }}
          sections={[
            { permission: "allowed_emails:manage", content: <AllowedEmailsTable /> },
            { permission: "site_access:manage", content: <SiteAccessConfig /> },
            { permission: "benevole_access:manage", content: <BenevoleAccessConfig /> },
            { permission: "sessions:revoke", content: <RevokeSessionsCard /> },
          ]}
        />
      </div>
    </PageShell>
  );
}

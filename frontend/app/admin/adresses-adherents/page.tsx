"use client";
import { useState } from "react";
import { PageHeader } from "@/components/layout/PageHeader";
import { ecran } from "@/components/layout/nav.config";
import { PageShell } from "@/components/layout/PageShell";
import { MemberRequestsTable } from "@/components/admin/MemberRequestsTable";
import { MemberEmailsPanel } from "@/components/admin/MemberEmailsPanel";
import { PermissionSections } from "@/components/admin/PermissionSections";
import { EmptyState } from "@/components/ui/empty-state";
import { messageDeRefus } from "@/lib/api/refus";
import { useMemberEmails } from "@/lib/queries/admin/member-emails";
import { currentSeason } from "@/lib/utils/season";

const REFUS = { sujet: "adresses d'adhérents", action: "gérer les adresses d'adhérents" };

/** Un seul pouvoir pour lire et écrire (`member_emails:manage`) : un refus de lecture rend la section passive. */
function MemberEmails() {
  const [season, setSeason] = useState(() => currentSeason());
  const { data, isLoading, error } = useMemberEmails(season);
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  return <MemberEmailsPanel season={season} onSeasonChange={setSeason} data={data} isLoading={isLoading} />;
}

/** Adresses d'adhérents par saison (#1334) et demandes d'adhésion (#1785), chacune sous son pouvoir. */
export default function AdminAdressesAdherentsPage() {
  return (
    <PageShell>
      <div className="space-y-10">
        <PageHeader {...ecran("/admin/adresses-adherents")} />
        <PermissionSections
          refus={REFUS}
          sections={[
            {
              permission: "member_requests:review",
              content: (
                <section className="space-y-4" aria-labelledby="demandes-adhesion">
                  <h2 id="demandes-adhesion" className="font-[var(--tcn-font-display)] text-xl">
                    Demandes d&apos;adhésion
                  </h2>
                  <MemberRequestsTable />
                </section>
              ),
            },
            { permission: "member_emails:manage", content: <MemberEmails /> },
          ]}
        />
      </div>
    </PageShell>
  );
}

import { buttonVariants } from "@/components/ui/button";

/** La copie d'un profil, pour répondre à une demande d'accès (#1964). */
export function ExportProfile({ profileId }: { profileId: number }) {
  return (
    <div className="space-y-2">
      <a
        href={`/api/v1/admin/profiles/${profileId}/export`}
        download
        aria-describedby="export-profil-aide"
        className={buttonVariants({ variant: "outline", size: "sm", className: "tcn-cible-tactile" })}
      >
        Exporter le profil (JSON)
      </a>
      <p id="export-profil-aide" className="text-[var(--tcn-text-faint)] text-xs">
        Pour une demande d&apos;accès. Avant de transmettre le fichier, relisez les notes et le journal : ils
        peuvent citer d&apos;autres personnes. Les notes de séance n&apos;y figurent pas.
      </p>
    </div>
  );
}

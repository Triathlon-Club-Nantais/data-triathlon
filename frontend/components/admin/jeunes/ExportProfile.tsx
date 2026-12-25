import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatDate } from "@/lib/utils/date";

/** La copie d'un profil, pour répondre à une demande d'accès (#1964). */
export function ExportProfile({
  profileId,
  sessionsWithNote,
}: {
  profileId: number;
  sessionsWithNote: { id: number; date: string; start_time: string | null }[];
}) {
  return (
    <Card className="space-y-2 p-4">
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
      {sessionsWithNote.length > 0 && (
        <>
          <p id="notes-a-relire" className="text-sm">
            Notes de séance à relire, à l&apos;export comme avant de supprimer le profil :
          </p>
          <ul aria-labelledby="notes-a-relire" className="flex flex-wrap gap-x-4 text-sm">
            {sessionsWithNote.map((session) => (
              <li key={session.id}>
                <Link
                  href={`/encadrement/jeunes/appel/${session.id}?profil=${profileId}`}
                  className="tcn-cible-tactile inline-flex items-center underline underline-offset-2"
                >
                  Séance du {formatDate(session.date)}
                  {session.start_time && `, ${session.start_time.slice(0, 5)}`}
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

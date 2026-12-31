import type { Metadata } from "next";
import Link from "next/link";
import { RaceCalendar } from "@/components/calendar/RaceCalendar";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { Alert } from "@/components/tcn";
import { fetchRaces } from "@/lib/calendar/fetch-races";
import { parisDay, SOURCE_URL, upcomingRaces } from "@/lib/calendar/races";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Calendrier" };

function SourceLink({ path, children }: { path: string; children: React.ReactNode }) {
  return (
    <a href={`${SOURCE_URL}${path}`} target="_blank" rel="noopener noreferrer" className="font-semibold underline underline-offset-2">
      {children}
    </a>
  );
}

async function CalendrierPage() {
  const races = await fetchRaces();
  return (
    <PageShell>
      <div className="space-y-6">
        <PageHeader
          eyebrow="Épreuves à venir"
          title="Calendrier"
          description="Les épreuves à venir en Pays de la Loire et l'état de leurs inscriptions."
        />
        <p className="text-sm">
          <Link href="/guide#mots" className="tcn-cible-tactile inline-flex items-center font-semibold underline underline-offset-2">
            Que veulent dire XS, S, M et L ?
          </Link>
        </p>
        {races ? (
          <RaceCalendar races={upcomingRaces(races, parisDay(new Date()))} />
        ) : (
          <Alert status="error" title="Calendrier indisponible">
            Le calendrier n&apos;a pas pu être lu. Consultez-le directement sur <SourceLink path="/">le site de Clément</SourceLink>.
          </Alert>
        )}
        <footer className="space-y-2 text-sm text-[var(--tcn-text-body)]">
          <p>
            <SourceLink path="/">Calendrier tenu par Clément</SourceLink>, membre du club. Le suivi des ouvertures
            d&apos;inscription n&apos;est pas exhaustif : « Inscriptions non vérifiées » ne veut pas dire fermées.
          </p>
          <p>
            Pour signaler un changement, ouvrez la fiche de l&apos;épreuve. Voir aussi les{" "}
            <SourceLink path="/hors-region/">rendez-vous hors région</SourceLink>.
          </p>
        </footer>
      </div>
    </PageShell>
  );
}

export default guardPage(CalendrierPage);

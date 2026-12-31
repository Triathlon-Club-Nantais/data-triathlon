import type { Metadata } from "next";
import { apiServer, SHORT_REVALIDATE_SECONDS } from "@/lib/api/server";
import { SCOPE_CLUB, federalOnlyFromParam } from "@/lib/scope";
import { currentSeason, parseSeasonsParam } from "@/lib/utils/season";
import { PageShell } from "@/components/layout/PageShell";
import { EnTeteMonEspace } from "@/components/mon-espace/EnTeteMonEspace";
import { MonEspace } from "@/components/mon-espace/MonEspace";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Mon espace" };

async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  // Mon espace : portée TCN forcée, pas de choix « Tous »
  // (validé par Vincent, issue #6). Le paramètre `?scope` est volontairement
  // ignoré, mais on lit `?seasons` pour le sélecteur de saison (issue #7) et
  // `?sports` pour le filtre fédéral/hors-fédération (issue #76).
  const sp = await searchParams;

  // Calcul de la sélection de saisons depuis l'URL, avec fallback sur la saison en cours
  const fromUrl = parseSeasonsParam(sp.seasons);
  const selected = fromUrl.length > 0 ? fromUrl : [currentSeason()];
  const federal_only = federalOnlyFromParam(sp.sports);

  // Les saisons proposées sont celles du club (revalidation courte, #352) ; les
  // chiffres, eux, viennent de la fiche rattachée, côté client.
  const seasons = await apiServer.listSeasons({ scope: SCOPE_CLUB, federal_only }, { revalidateSeconds: SHORT_REVALIDATE_SECONDS });

  return (
    <PageShell>
      <EnTeteMonEspace seasons={seasons} selected={selected} />

      <MonEspace seasons={selected} federalOnly={federal_only ?? false} />
    </PageShell>
  );
}

export default guardPage(DashboardPage);

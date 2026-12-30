import type { Metadata } from "next";
import { apiServer, SHORT_REVALIDATE_SECONDS } from "@/lib/api/server";
import { scopeFromParam } from "@/lib/scope";
import { sortFromParam } from "@/lib/sort";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { ScopeToggle } from "@/components/layout/ScopeToggle";
import { ResultsFilters } from "@/components/results/ResultsFilters";
import { EventList } from "@/components/results/EventList";
import { CoverageTimeline } from "@/components/charts/CoverageTimeline";
import { SeasonSelector, SeasonTags } from "@/components/dashboard/SeasonSelector";
import { EVENTS_PAGE_SIZE } from "@/lib/queries/events";
import { monthlyCoverage } from "@/lib/utils/coverage";
import { formatCount, plural } from "@/lib/utils/format";
import { currentSeason, parseSeasonsParam } from "@/lib/utils/season";
import type { EventOut, EventPage, ParticipationFilters } from "@/lib/types";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Résultats" };

// Plafond de la route /courses/events (`page_size`, `le=200`) : pas de
// `page_size=all` pour les épreuves (contrairement au classement d'une
// épreuve unique). Quelques requêtes suffisent à l'échelle actuelle
// (~300 épreuves) — à revoir si le volume grossit d'un ordre de grandeur.
const COVERAGE_PAGE_SIZE = 200;

/** Toutes les épreuves de la sélection, indépendamment de la recherche en
 * cours — la couverture est une vue d'ensemble qui précède le filtrage, pas
 * un résumé du résultat filtré (US11, #466). `scope` (portée club/toutes) et
 * `seasons` (défaut : saison en cours, #772) restent respectés : ce sont des
 * réglages de page, pas des filtres de recherche ponctuels. */
async function fetchAllEventsForCoverage(
  scope: ParticipationFilters["scope"],
  seasons: number[],
): Promise<EventPage> {
  const items: EventOut[] = [];
  let page = 1;
  let batch: EventPage;
  do {
    // Même fenêtre que les appels voisins : la couverture ne dépend que de
    // `scope` et `seasons`, la clé de cache est donc partagée entre les
    // frappes de la recherche live (#1027).
    batch = await apiServer.listEvents(
      { scope, seasons, page, page_size: COVERAGE_PAGE_SIZE },
      { revalidateSeconds: SHORT_REVALIDATE_SECONDS },
    );
    items.push(...batch.items);
    page += 1;
  } while (items.length < batch.total_events && batch.items.length > 0);
  return { ...batch, items };
}

async function ResultatsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const sp = await searchParams;

  // Saison en cours par défaut (#772), appliquée à toute la page (#924) :
  // `?seasons` retenu s'il porte une valeur, même défaut que `SeasonSelector`.
  const selectedSeasons = (() => {
    const fromUrl = parseSeasonsParam(sp.seasons);
    return fromUrl.length > 0 ? fromUrl : [currentSeason()];
  })();

  const filters: ParticipationFilters = {
    name: sp.name,
    event_type: sp.event_type,
    event_name: sp.event_name,
    date_from: sp.date_from,
    date_to: sp.date_to,
    scope: scopeFromParam(sp.scope),
    sort: sortFromParam(sp.sort),
    seasons: selectedSeasons,
  };

  // Sans filtre ni tri, la page 1 est le début de la frise : pas de second appel (#2010).
  const isDefaultList = ![filters.name, filters.event_type, filters.event_name, filters.date_from, filters.date_to, filters.sort].some(Boolean);
  const coveragePromise = fetchAllEventsForCoverage(filters.scope, selectedSeasons);

  // Page 1 récupérée côté serveur : compteurs honnêtes + données initiales (pas de flash).
  const [firstPage, allEvents, seasons] = await Promise.all([
    isDefaultList
      ? coveragePromise.then((all) => ({ ...all, items: all.items.slice(0, EVENTS_PAGE_SIZE) }))
      : apiServer.listEvents(
          { ...filters, page: 1, page_size: EVENTS_PAGE_SIZE },
          { revalidateSeconds: SHORT_REVALIDATE_SECONDS },
        ),
    coveragePromise,
    apiServer.listSeasons({ scope: filters.scope }, { revalidateSeconds: SHORT_REVALIDATE_SECONDS }),
  ]);
  const { total_events, total_participations } = firstPage;
  const coverage = monthlyCoverage(allEvents.items);

  return (
    <PageShell>
      <div className="space-y-6">
        <div className="space-y-3">
          <PageHeader
            eyebrow="Toutes les épreuves"
            title="Résultats"
            description={
              `${formatCount(total_events)} ${plural(total_events, "épreuve")}` +
              ` · ${formatCount(total_participations)} ${plural(total_participations, "résultat")}`
            }
            actions={
              <>
                <ScopeToggle />
                <SeasonSelector seasons={seasons} />
              </>
            }
          />
          <SeasonTags seasons={seasons} className="justify-start sm:justify-end" />
        </div>
        {/* Sans épreuve trouvée, la frise repousserait la sortie de l'état vide. */}
        {total_events > 0 && <CoverageTimeline months={coverage} />}
        <ResultsFilters />
        <EventList filters={filters} initial={firstPage} availableSeasons={seasons.map((s) => s.start_year)} />
      </div>
    </PageShell>
  );
}

export default guardPage(ResultatsPage);

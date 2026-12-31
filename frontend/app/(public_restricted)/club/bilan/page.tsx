import type { Metadata } from "next";
import Link from "next/link";
import { apiServer, SHORT_REVALIDATE_SECONDS } from "@/lib/api/server";
import { PrintButton } from "@/components/club/PrintButton";
import { DisciplineToggle } from "@/components/layout/DisciplineToggle";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { CLUB_NAME } from "@/lib/club";
import { eventTypeLabel } from "@/lib/constants";
import { podiumScopeLabel } from "@/lib/labels";
import { SPORTS_ALL, SPORTS_PARAM, federalOnlyFromParam } from "@/lib/scope";
import type { ClubSeasonFigures, ClubSeasonReport } from "@/lib/club-season-report";
import { formatDate } from "@/lib/utils/date";
import { disciplineOf, formatCount, motCompte, ordinalFr } from "@/lib/utils/format";
import { currentSeason, parseSeasonsParam, seasonLabel } from "@/lib/utils/season";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Bilan de saison" };

const FIGURES = [
  ["participations", "Participations"],
  ["events", "Épreuves"],
  ["athletes", "Athlètes ayant couru"],
  ["licensees_raced", "Licenciés ayant couru"],
  ["podiums", "Podiums"],
] as const;

function byDiscipline(figures: ClubSeasonFigures): Map<string, number> {
  const totals = new Map<string, number>();
  for (const [type, count] of Object.entries(figures.by_type)) {
    const discipline = disciplineOf(type);
    totals.set(discipline, (totals.get(discipline) ?? 0) + count);
  }
  return totals;
}

// Podiums qui accompagnent la note de bas de page d'une page à l'autre.
const TAIL = 2;

function PodiumList({ podiums }: { podiums: ClubSeasonReport["podiums"] }) {
  return (
    <ul className="text-sm">
      {podiums.map((p, index) => (
        <li key={index} className="break-inside-avoid border-b py-1">
          <span className="font-semibold">{p.names.join(", ")}</span>
          {` · ${ordinalFr(p.rank)} ${podiumScopeLabel(p.scope).toLowerCase()} · ${p.event_name} (${formatDate(p.event_date)})`}
        </li>
      ))}
    </ul>
  );
}

// Une variante dont la famille est déjà exclue n'est pas répétée.
function scopeSentence(excluded: string[]): string {
  const labels = excluded
    .filter((type) => disciplineOf(type) === type || !excluded.includes(disciplineOf(type)))
    .map(eventTypeLabel)
    .sort((a, b) => a.localeCompare(b, "fr"));
  if (labels.length === 0) return "Toutes les disciplines sont comptées.";
  const list = new Intl.ListFormat("fr", { type: "conjunction" }).format(labels);
  return `${labels.length > 1 ? "Disciplines exclues" : "Discipline exclue"} : ${list}.`;
}

function ComparisonTable({
  caption,
  seasons,
  rows,
}: {
  caption: string;
  seasons: [number, number];
  rows: [string, number | null, number | null][];
}) {
  return (
    <section className="break-inside-avoid space-y-2">
      <table className="w-full text-sm tabular-nums max-sm:[&_tr>*+*]:pl-3">
        <caption className="pb-2 text-left text-base font-bold">{caption}</caption>
        <thead>
          <tr className="border-b text-right">
            <td />
            <th scope="col" className="py-1">{seasonLabel(seasons[0])}</th>
            <th scope="col">{seasonLabel(seasons[1])}</th>
            <th scope="col">Écart</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, value, before]) => (
            <tr key={label} className="border-b text-right">
              <th scope="row" className="py-1 text-left font-semibold">{label}</th>
              <td>{value === null ? "—" : formatCount(value)}</td>
              <td>{before === null ? "—" : formatCount(before)}</td>
              <td>
                {value === null || before === null
                  ? "—"
                  : (value - before).toLocaleString("fr-FR", { signDisplay: "exceptZero" })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

// Bilan pour l'assemblée générale (#1954) : une saison, comparée à la précédente.
async function SeasonReportPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const sp = await searchParams;
  const asked = parseSeasonsParam(sp.season)[0];
  // Les bornes de l'API : au-delà, elle répondrait 422.
  const season = asked !== undefined && asked >= 2000 && asked <= 2100 ? asked : currentSeason();
  const federal_only = federalOnlyFromParam(sp.sports);

  const [report, seasonList] = await Promise.all([
    apiServer.getClubSeasonReport({ season, federal_only }),
    apiServer.listSeasons({ scope: "club", federal_only }, { revalidateSeconds: SHORT_REVALIDATE_SECONDS }).catch(() => []),
  ]);
  const { current, previous, podiums } = report;
  const seasons: [number, number] = [current.season, previous.season];

  const now = byDiscipline(current);
  const before = byDiscipline(previous);
  const disciplines = [...new Set([...now.keys(), ...before.keys()])].sort(
    (a, b) => (now.get(b) ?? 0) - (now.get(a) ?? 0),
  );
  const scope = scopeSentence(federal_only ? report.excluded_disciplines : []);
  // Une saison entamée se compare à une saison complète : le document le dit.
  const asOf =
    season === currentSeason()
      ? ` Saison en cours, chiffres au ${new Date().toLocaleDateString("fr-FR", { timeZone: "Europe/Paris", day: "2-digit", month: "2-digit", year: "numeric" })}.`
      : "";
  const unnamed = current.podiums - podiums.length;
  const noList = [current, previous]
    .filter((figures) => figures.licensees_raced === null)
    .map((figures) => `la ${seasonLabel(figures.season).toLowerCase()}`);
  const sportsSuffix = federal_only ? "" : `&${SPORTS_PARAM}=${SPORTS_ALL}`;

  return (
    <PageShell>
      <div className="space-y-8 print:space-y-5">
        <PageHeader
          backHref="/club"
          backLabel="Espace club"
          eyebrow={CLUB_NAME}
          title="Bilan de saison"
          description={`${seasonLabel(season)}, comparée à la précédente.${asOf} ${scope}`}
          actions={
            <div className="flex flex-wrap items-center gap-3 print:hidden">
              <DisciplineToggle />
              <PrintButton />
            </div>
          }
        />
        <nav aria-label="Saison du bilan" className="flex flex-wrap gap-3 text-sm print:hidden">
          {seasonList.map(({ start_year }) => (
            <Link
              key={start_year}
              href={`/club/bilan?season=${start_year}${sportsSuffix}`}
              aria-current={start_year === season ? "page" : undefined}
              className="tcn-cible-tactile inline-flex items-center text-accent-ink underline-offset-2 hover:underline aria-[current=page]:font-bold aria-[current=page]:underline"
            >
              {seasonLabel(start_year)}
            </Link>
          ))}
        </nav>

        <div className="space-y-2">
          <ComparisonTable
            caption="En chiffres"
            seasons={seasons}
            rows={FIGURES.map(([key, label]) => [label, current[key], previous[key]])}
          />
          {noList.length > 0 && (
            <p className="text-xs text-muted-foreground">Aucune liste de licenciés pour {noList.join(" et ")}.</p>
          )}
        </div>
        {disciplines.length > 0 ? (
          <ComparisonTable
            caption="Participations par discipline"
            seasons={seasons}
            rows={disciplines.map((d) => [eventTypeLabel(d), now.get(d) ?? 0, before.get(d) ?? 0])}
          />
        ) : (
          <p className="text-sm">Aucune participation sur ces deux saisons.</p>
        )}

        {/* Chromium ignore `break-before: avoid` : la note reste avec les derniers podiums en partageant leur bloc. */}
        <div>
          <section>
            <h2 className="break-after-avoid pb-2 text-base font-bold">Podiums de la saison</h2>
            {podiums.length > TAIL && <PodiumList podiums={podiums.slice(0, -TAIL)} />}
          </section>
          <div className="break-inside-avoid">
            {podiums.length > 0 && <PodiumList podiums={podiums.slice(-TAIL)} />}
            {current.podiums === 0 && <p className="text-sm">Aucun podium sur cette saison.</p>}
            {unnamed > 0 && (
              <p className="pt-2 text-sm">
                {podiums.length > 0 ? `Et ${motCompte(unnamed, "autre")} ${unnamed > 1 ? "podiums" : "podium"}` : motCompte(unnamed, "podium")}
                {" sans nom publié (mineurs, oppositions, âge non établi)."}
              </p>
            )}
            <p className="pt-8 text-xs text-muted-foreground print:pt-5">
              Résultats vérifiés portant le nom du club, ou d&apos;un licencié rattaché à sa fiche, même sans le nom du club. Les licenciés ayant couru suivent le même périmètre de disciplines, équipiers de relais compris.
            </p>
          </div>
        </div>
      </div>
    </PageShell>
  );
}

export default guardPage(SeasonReportPage);

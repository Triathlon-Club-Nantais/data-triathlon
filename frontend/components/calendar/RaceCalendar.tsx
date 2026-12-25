"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Alert, AnnonceStatut, Badge, Button, Card, Input, SegmentedControl } from "@/components/tcn";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  buildIcs,
  checkedLabel,
  DEPARTMENT_NAMES,
  filterRaces,
  goalCandidates,
  NO_FILTERS,
  STATUS_LABELS,
  statusLabel,
  type Race,
  type RaceFilters,
  type RegistrationStatus,
} from "@/lib/calendar/races";
import { useHydratedSession } from "@/lib/queries/auth";
import { formatDate, formatMonth } from "@/lib/utils/date";
import { motCompte } from "@/lib/utils/format";

const RaceMap = dynamic(() => import("./RaceMap").then((m) => m.RaceMap), {
  ssr: false,
  loading: () => <Skeleton className="h-[320px] w-full rounded-md sm:h-[480px]" />,
});

const departmentLabel = (code: string) => (DEPARTMENT_NAMES[code] ? `${DEPARTMENT_NAMES[code]} (${code})` : code);

type Option = { value: string; label: string };

function options(races: Race[], value: (race: Race) => string, label: (value: string) => string): Option[] {
  return [...new Set(races.map(value))]
    .map((v) => ({ value: v, label: label(v) }))
    .sort((a, b) => a.label.localeCompare(b.label, "fr"));
}

const ALL = "all";

function FilterSelect({
  label,
  all,
  value,
  onChange,
  choices,
}: {
  label: string;
  all: string;
  value: string;
  onChange: (value: string) => void;
  choices: Option[];
}) {
  return (
    <Select value={value || ALL} onValueChange={(v) => onChange(v === ALL ? "" : (v as string))}>
      <SelectTrigger aria-label={label} className="tcn-cible-tactile h-9 w-full sm:w-56">
        <SelectValue>{(v) => choices.find((c) => c.value === v)?.label ?? all}</SelectValue>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{all}</SelectItem>
        {choices.map((c) => (
          <SelectItem key={c.value} value={c.value}>
            {c.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function downloadIcs(races: Race[]) {
  const url = URL.createObjectURL(new Blob([buildIcs(races, new Date())], { type: "text/calendar;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "calendrier-tcn.ics";
  link.click();
  // Révoquée au tour suivant : Safari perd le téléchargement si l'URL tombe dans le même tour.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

const externalLink = { target: "_blank", rel: "noopener noreferrer" };

function RaceCard({ race, canTarget }: { race: Race; canTarget: boolean }) {
  const checked = checkedLabel(race);
  return (
    <Card padding={16} style={{ height: "100%", minWidth: 0 }}>
      <div className="flex h-full flex-col gap-2 text-sm text-[var(--tcn-text-body)] [overflow-wrap:anywhere]">
        <div className="eyebrow">{formatDate(race.date)}</div>
        <h3 className="text-base font-bold text-foreground">{race.name}</h3>
        <p>
          {race.town ?? "Commune à confirmer"} · {departmentLabel(race.department)} · {race.kind}
        </p>
        {race.formats && <p>{race.formats}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <Badge
            variant={race.status === "ouvert" ? "orange" : "neutral"}
            style={{ borderRadius: "var(--tcn-radius-lg)" }}
          >
            {statusLabel(race)}
          </Badge>
          {checked && <span className="text-xs text-[var(--tcn-text-faint)]">{checked}</span>}
        </div>
        <details className="group">
          <summary className="flex min-h-11 cursor-pointer items-center gap-1 md:min-h-7">
            Accès depuis Nantes : {race.access}
            <ChevronDown className="size-4 shrink-0 group-open:rotate-180" aria-hidden />
          </summary>
          <div className="space-y-1 pb-1">
            {race.journey && <p>{race.journey}</p>}
            {race.lastMile && <p>{race.lastMile}</p>}
            <p className="text-xs text-[var(--tcn-text-faint)]">
              Trajet indicatif, à vérifier pour la date de l&apos;épreuve.
            </p>
          </div>
        </details>
        <div className="mt-auto flex flex-wrap items-center gap-3 pt-1">
          {race.registrationUrl && (
            <a
              href={race.registrationUrl}
              {...externalLink}
              aria-label={`S'inscrire : ${race.name}`}
              className="tcn-btn tcn-btn--sm tcn-btn--primary"
            >
              S&apos;inscrire
            </a>
          )}
          <a
            href={race.pageUrl}
            {...externalLink}
            aria-label={`Fiche et signalement : ${race.name}`}
            className="tcn-lien-action tcn-lien-action--tactile"
          >
            Fiche et signalement
          </a>
          {canTarget && (
            <Link
              prefetch={false}
              href={`/mon-espace?onglet=objectifs&epreuve=${encodeURIComponent(race.id)}`}
              aria-label={`En faire mon objectif : ${race.name}`}
              className="tcn-lien-action tcn-lien-action--tactile"
            >
              En faire mon objectif
            </Link>
          )}
        </div>
      </div>
    </Card>
  );
}

const FILTER_PARAMS = { query: "q", department: "departement", kind: "discipline", status: "inscriptions" } as const;
const VIEW_PARAM = "vue";

/** Une valeur qu'aucune épreuve ne porte est ignorée : son filtre ne saurait pas se nommer. */
function filtersFrom(params: URLSearchParams, races: Race[]): RaceFilters {
  const known = (key: "department" | "kind" | "status") => {
    const value = params.get(FILTER_PARAMS[key]);
    return races.some((race) => race[key] === value) ? value! : "";
  };
  return {
    query: params.get(FILTER_PARAMS.query) ?? "",
    department: known("department"),
    kind: known("kind"),
    status: known("status"),
  };
}

/** `races` : les épreuves à venir, déjà triées par date. */
export function RaceCalendar({ races }: { races: Race[] }) {
  const sp = useSearchParams();
  const [filters, setFilters] = useState(() => filtersFrom(sp, races));
  const [view, setView] = useState(() => (sp.get(VIEW_PARAM) === "carte" ? "map" : "list"));
  const [unfolded, setUnfolded] = useState(false);
  const panelId = useId();

  // Sans tableau de dépendances : le lien « Calendrier » de la navigation vide l'adresse, pas les filtres.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const write = (name: string, value: string) => (value ? params.set(name, value) : params.delete(name));
    for (const key of Object.keys(FILTER_PARAMS) as (keyof RaceFilters)[]) write(FILTER_PARAMS[key], filters[key]);
    write(VIEW_PARAM, view === "map" ? "carte" : "");
    const qs = params.toString();
    const search = qs ? `?${qs}` : "";
    // L'état existant, pas `null` : Next y verrait une navigation à chaque frappe (cf. `EventList`).
    if (search !== window.location.search) {
      window.history.replaceState(window.history.state, "", `${window.location.pathname}${search}`);
    }
  });

  const attached = Boolean(useHydratedSession().data?.athlete);
  const targets = new Set(attached ? goalCandidates(races, "", new Date()).map((r) => r.id) : []);
  const set = (key: keyof RaceFilters) => (value: string) => setFilters((f) => ({ ...f, [key]: value }));

  if (races.length === 0) {
    return (
      <Alert status="warning" title="Aucune épreuve à venir">
        Le calendrier source ne contient aucune épreuve à partir d&apos;aujourd&apos;hui.
      </Alert>
    );
  }

  const active = [filters.department, filters.kind, filters.status].filter(Boolean).length;
  const shown = filterRaces(races, filters);
  const count = motCompte(shown.length, "épreuve");
  const unplaced = shown.filter((r) => !r.coords).length;
  // Pas de `Map.groupBy` : absent des Safari antérieurs à 17.4.
  const months = new Map<string, Race[]>();
  for (const race of shown) {
    const month = race.date.slice(0, 7);
    months.set(month, [...(months.get(month) ?? []), race]);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center" role="group" aria-label="Filtrer les épreuves">
        <Input
          type="search"
          aria-label="Rechercher une épreuve ou une commune"
          placeholder="Épreuve ou commune"
          value={filters.query}
          onChange={(e) => set("query")(e.target.value)}
          containerStyle={{ padding: "8px 14px" }}
        />
        <div className="sm:hidden">
          <Button
            variant="secondary"
            size="sm"
            aria-expanded={unfolded}
            aria-controls={panelId}
            iconRight={<ChevronDown className={`size-4 ${unfolded ? "rotate-180" : ""}`} aria-hidden />}
            onClick={() => setUnfolded((open) => !open)}
          >
            {active > 0 ? `Filtres (${motCompte(active, "actif")})` : "Filtres"}
          </Button>
        </div>
        <div id={panelId} className={`${unfolded ? "flex" : "hidden"} flex-col gap-3 sm:contents`}>
          <FilterSelect
            label="Département"
            all="Tous les départements"
            value={filters.department}
            onChange={set("department")}
            choices={options(races, (r) => r.department, departmentLabel)}
          />
          <FilterSelect
            label="Discipline"
            all="Toutes les disciplines"
            value={filters.kind}
            onChange={set("kind")}
            choices={options(races, (r) => r.kind, (v) => v)}
          />
          <FilterSelect
            label="État des inscriptions"
            all="Toutes les inscriptions"
            value={filters.status}
            onChange={set("status")}
            choices={options(races, (r) => r.status, (v) => STATUS_LABELS[v as RegistrationStatus])}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          options={[
            { value: "list", label: "Liste" },
            { value: "map", label: "Carte" },
          ]}
          value={view}
          onChange={setView}
        />
        <Button variant="secondary" size="sm" disabled={shown.length === 0} onClick={() => downloadIcs(shown)}>
          Exporter (.ics)
        </Button>
      </div>

      <p className="text-sm font-semibold">{count}</p>
      <AnnonceStatut texte={count} />

      {shown.length === 0 ? (
        <Alert
          status="warning"
          title="Aucune épreuve ne correspond à ces filtres"
          action={
            <Button variant="secondary" size="sm" onClick={() => setFilters(NO_FILTERS)}>
              Réinitialiser les filtres
            </Button>
          }
        />
      ) : view === "map" ? (
        <>
          <RaceMap races={shown} />
          <p className="text-xs text-[var(--tcn-text-body)]">
            Les repères marquent le centre de la commune, pas le lieu du départ. La vue liste donne les mêmes épreuves au
            clavier.
            {unplaced > 0 &&
              ` ${motCompte(unplaced, "épreuve")} sans position ${unplaced > 1 ? "ne figurent" : "ne figure"} pas sur la carte.`}
          </p>
        </>
      ) : (
        [...months].map(([month, list]) => (
          <section key={month} className="space-y-3">
            <h2 className="font-heading text-2xl first-letter:uppercase">{formatMonth(month)}</h2>
            <ul className="grid gap-3 md:grid-cols-2">
              {list.map((race) => (
                <li key={race.id} className="min-w-0">
                  <RaceCard race={race} canTarget={targets.has(race.id)} />
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
    </div>
  );
}

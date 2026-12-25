"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Button, Card, Badge, FormatChip, AnnonceStatut, LigneCarte } from "@/components/tcn";
import { EmptyState } from "@/components/ui/empty-state";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useInfiniteEvents } from "@/lib/queries/events";
import { FILTERS_REPLACED, latestQuery, recordQuery } from "@/lib/sent-queries";
import { eventTypeLabel } from "@/lib/constants";
import { formatCount, formatToken, motCompte, plural } from "@/lib/utils/format";
import { formatDate } from "@/lib/utils/date";
import { formatEventName, pendingOnlyLabel } from "@/lib/utils/event";
import { groupEventsByCompetition, eventSuffix, type EventGroup } from "@/lib/utils/eventGroups";
import { ReliabilityMark } from "@/components/results/ReliabilityMark";
import { SeasonEmptyState } from "@/components/dashboard/SeasonEmptyState";
import { gridColumns, gridMinWidth, type Track } from "@/lib/utils/table";
import { CLUB_NAME, CLUB_NAME_SHORT } from "@/lib/club";
import { seasonAbsenceLabel, serializeSeasons } from "@/lib/utils/season";
import type { EventOut, EventPage, ParticipationFilters } from "@/lib/types";

const SORT_OPTIONS = [
  { value: "date_desc", label: "Date (récent)" },
  { value: "date_asc", label: "Date (ancien)" },
  { value: "name", label: "Nom" },
  { value: "tcn_desc", label: "Nombre de membres TCN" },
];

// #577 : pendant une recherche d'épreuve, le backend classe toujours par
// similarité en tête (`event_name` déclenche `similarity(Course.name, …)`,
// `_events_order`) — le tri choisi ne fait que départager. « Pertinence »
// n'a de sens que dans ce contexte, donc n'apparaît qu'alors, sélectionnée
// d'office tant qu'aucun tri n'a été explicitement posé.
const PERTINENCE_OPTION = { value: "pertinence", label: "Pertinence" };

// Date | Épreuve | Type | Format | Résultats | TCN | →
const TRACKS: Track[] = [120, { flexMin: 200 }, 150, 90, 110, 90, 28];
const GAP = 18;
const PADDING_X = 26;
const COLS = gridColumns(TRACKS);
const MIN_WIDTH = gridMinWidth(TRACKS, { gap: GAP, paddingX: PADDING_X });

const FILTRES_DE_RECHERCHE = ["name", "event_name", "event_type", "date_from", "date_to"];

/** Compétitions dépliées, notées dans l'adresse pour les retrouver au retour d'une épreuve. */
const OPEN_GROUPS_PARAM = "ouverts";

/** Fiche de l'épreuve, ouverte sur les lignes de l'athlète cherché : `?q=` accepte les mêmes saisies que `?name=`. */
function useEventHref(id: number): string {
  const name = useSearchParams().get("name")?.trim();
  return name ? `/courses/${id}?${new URLSearchParams({ q: name })}#titre-classement` : `/courses/${id}`;
}

export function EventList({
  filters,
  initial,
  availableSeasons = [],
}: {
  filters: ParticipationFilters;
  initial?: EventPage;
  /** Saisons qui ont des épreuves, pour élargir une recherche restée vide. */
  availableSeasons?: number[];
}) {
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isFetchNextPageError, isPending } =
    useInfiniteEvents(filters, initial);
  const router = useRouter();
  const sp = useSearchParams();
  const sentinel = useRef<HTMLDivElement | null>(null);

  const [ouverts, setOuverts] = useState<ReadonlySet<number>>(
    () => new Set((sp.get(OPEN_GROUPS_PARAM) ?? "").split(",").map(Number).filter(Boolean)),
  );

  const events = data?.pages.flatMap((p) => p.items) ?? [];
  // #463 : replier les épreuves d'une même compétition sous une ligne parente.
  // ponytail: totaux sommés sur les seules épreuves chargées — un groupe à
  // cheval sur deux pages du défilement infini affiche donc un total partiel
  // jusqu'à la page suivante. Un compteur exact dès la 1re page demanderait un
  // agrégat côté backend (events_page), à ouvrir si la gêne se constate.
  const groups = groupEventsByCompetition(events);

  function basculer(id: number) {
    const next = new Set(ouverts);
    if (!next.delete(id)) next.add(id);
    setOuverts(next);
  }

  // Sans tableau de dépendances : filtres, tri, portée et saison reconstruisent l'adresse
  // sans `ouverts`, et `sp` ne voit pas nos propres écritures.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const value = [...ouverts].join(",");
    if ((params.get(OPEN_GROUPS_PARAM) ?? "") === value) return;
    if (value) params.set(OPEN_GROUPS_PARAM, value);
    else params.delete(OPEN_GROUPS_PARAM);
    const qs = params.toString();
    // Aucun rendu serveur ne lit ce paramètre : pas de `router` (#328). L'état existant, pas
    // `null` : Next y verrait une navigation, et les champs de filtre reprendraient l'URL.
    window.history.replaceState(window.history.state, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
  });

  const totalEvents = data?.pages[0]?.total_events ?? 0;
  const totalParticipations = data?.pages[0]?.total_participations ?? 0;

  // Scroll infini : charge la page suivante quand la sentinelle entre dans le viewport.
  useEffect(() => {
    const el = sentinel.current;
    // Après un échec, seul « Réessayer » relance : l'observateur rappellerait
    // sinon en boucle tant que la sentinelle reste visible (#1039).
    if (!el || !hasNextPage || isFetchNextPageError) return;
    const io = new IntersectionObserver((entries) => {
      if (entries[0]?.isIntersecting && !isFetchingNextPage) fetchNextPage();
    });
    io.observe(el);
    return () => io.disconnect();
  }, [hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage]);

  const appliedParams = () => new URLSearchParams(latestQuery(sp.toString()));

  function pushQuery(params: URLSearchParams) {
    const qs = params.toString();
    recordQuery(qs, sp.toString());
    router.push(`/resultats${qs ? `?${qs}` : ""}`);
  }

  function resetFilters() {
    const params = appliedParams();
    FILTRES_DE_RECHERCHE.forEach((cle) => params.delete(cle));
    window.dispatchEvent(new CustomEvent(FILTERS_REPLACED, { detail: params.toString() }));
    pushQuery(params);
  }

  function searchAllSeasons() {
    const params = appliedParams();
    params.set("seasons", serializeSeasons(availableSeasons));
    pushQuery(params);
  }

  function setSort(value: string) {
    const params = appliedParams();
    // « Pertinence » n'est pas une clé de tri backend : elle représente
    // l'absence de tri explicitement choisi (`sort` par défaut, similarité en
    // tête). La reposer, c'est retirer le paramètre.
    if (value === "pertinence") {
      params.delete("sort");
    } else {
      params.set("sort", value);
    }
    pushQuery(params);
  }

  const rechercheEpreuveActive = !!sp.get("event_name");
  const sortOptions = rechercheEpreuveActive ? [PERTINENCE_OPTION, ...SORT_OPTIONS] : SORT_OPTIONS;
  const currentSort =
    rechercheEpreuveActive && !sp.get("sort") ? "pertinence" : (sp.get("sort") ?? "date_desc");

  // WCAG 4.1.3 (#477) : filtrer ou trier remplace la liste sans déplacer le
  // focus, et le défilement infini y ajoute des pages sans un mot — sans
  // cette annonce, un lecteur d'écran ne signale ni l'un ni l'autre. Le
  // décompte d'épreuves chargées (`events.length`) est inclus précisément
  // pour que le défilement infini change le texte annoncé : les totaux seuls
  // (`totalEvents`/`totalParticipations`) sont ceux de la sélection entière et
  // ne bougent pas d'une page à l'autre. Rendue avant le retour anticipé sur
  // liste vide, à dessein : sinon la région disparaît du DOM précisément
  // quand un filtre venant de tout effacer aurait le plus besoin de le dire.
  //
  // #463 y ajoute les compétitions repliées : `events.length` compte les
  // épreuves **chargées**, pas les lignes **visibles**, donc replier quinze
  // lignes en une ne changeait pas un mot de l'annonce. Mention omise quand
  // rien n'est replié, pour ne pas allonger le cas courant.
  const repliees = groups.filter(
    (g) => g.events.length > 1 && !ouverts.has(g.events[0].id),
  ).length;
  const annonce = (
    <AnnonceStatut
      texte={
        `${formatCount(totalEvents)} ${plural(totalEvents, "épreuve")}, ${formatCount(totalParticipations)} ${plural(totalParticipations, "résultat")}` +
        (events.length > 0 ? `, ${motCompte(events.length, "affichée")}` : "") +
        (repliees > 0
          ? ` dans ${motCompte(repliees, "compétition")} ${plural(repliees, "repliée")}`
          : "") +
        (isFetchNextPageError ? ". Impossible de charger la suite des épreuves." : "")
      }
    />
  );

  if (!isPending && events.length === 0) {
    // Une recherche filtrée vide ne dit rien de la base : elle porte sa sortie
    // au lieu d'inviter à réimporter (#1038). `scope`, `sort` et `seasons`
    // restent, ce ne sont pas des filtres de recherche.
    const filtreActif = FILTRES_DE_RECHERCHE.some((cle) => sp.get(cle));
    if (filtreActif) {
      const selected = filters.seasons ?? [];
      const widen = availableSeasons.some((season) => !selected.includes(season));
      return (
        <>
          {annonce}
          <EmptyState
            title="Aucune épreuve ne correspond à ces filtres"
            description={widen ? `Recherche faite sur ${seasonAbsenceLabel(selected)}.` : undefined}
            action={
              <div className="flex flex-wrap items-center justify-center gap-2">
                {widen && (
                  <Button size="sm" onClick={searchAllSeasons}>
                    Chercher dans toutes les saisons
                  </Button>
                )}
                <Button variant="secondary" size="sm" onClick={resetFilters}>
                  Réinitialiser
                </Button>
              </div>
            }
          />
        </>
      );
    }
    // Sans filtre de recherche, seule la saison vide la liste (#1404) : même
    // état vide que le tableau de bord, qui nomme la saison et en offre la sortie.
    const withoutSeasons = new URLSearchParams(sp.toString());
    withoutSeasons.delete("seasons");
    const currentSeasonQuery = withoutSeasons.toString();
    return (
      <>
        {annonce}
        <SeasonEmptyState
          seasons={filters.seasons ?? []}
          currentSeasonHref={`/resultats${currentSeasonQuery ? `?${currentSeasonQuery}` : ""}`}
        />
      </>
    );
  }

  return (
    <Card padding={0} style={{ overflow: "hidden" }}>
      {annonce}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 12,
          padding: "20px 26px 16px",
        }}
      >
        <div>
          <div style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, color: "var(--tcn-ink)" }}>
            Toutes les épreuves
          </div>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          <span id="libelle-tri-epreuves" style={{ fontSize: 13, fontWeight: 700, color: "var(--tcn-text-muted)" }}>
            Trier par
          </span>
          <Select value={currentSort} onValueChange={(v) => setSort(v as string)}>
            <SelectTrigger aria-labelledby="libelle-tri-epreuves" className="tcn-cible-tactile h-9 w-52">
              <SelectValue>
                {(v) => sortOptions.find((o) => o.value === v)?.label ?? "Trier"}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {sortOptions.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      <div
        data-testid="epreuves-grille"
        data-affichage="grille"
        // `min-[1105px]` = MIN_WIDTH (948) + CHROME_RAIL_REPLIE (`lib/utils/table.ts`),
        // pas le cran Tailwind `md:` (768) : ce dernier rouvrait une bande de
        // défilement horizontal entre 768 et 1105px (revue UI/UX #461).
        className="hidden min-[1105px]:block overflow-x-auto"
        role="region"
        aria-label="Épreuves, défilement horizontal"
        tabIndex={0}
      >
        <div style={{ minWidth: MIN_WIDTH }}>
          <table className="tcn-table" role="table">
          <thead role="rowgroup">
          <tr
            role="row"
            style={{
              display: "grid",
              gridTemplateColumns: COLS,
              columnGap: GAP,
              padding: `0 ${PADDING_X}px 12px`,
              fontSize: 12,
              fontWeight: 700,
              textTransform: "uppercase",
              letterSpacing: ".04em",
              color: "var(--tcn-text-faint)",
              borderBottom: "1px solid var(--tcn-border)",
            }}
          >
            <th role="columnheader" scope="col">Date</th>
            <th role="columnheader" scope="col">Épreuve</th>
            <th role="columnheader" scope="col">Type</th>
            <th role="columnheader" scope="col">Format</th>
            <th role="columnheader" scope="col">Résultats</th>
            <th role="columnheader" scope="col" title={CLUB_NAME}>{CLUB_NAME_SHORT}</th>
            {/* Nommée en `sr-only` plutôt que laissée vide : un `<th>` sans
                nom accessible est une colonne anonyme, et son contenu — la
                flèche — était annoncé à chaque ligne (revue UI/UX #481). */}
            <th role="columnheader" scope="col"><span className="sr-only">Ouvrir</span></th>
          </tr>
          </thead>

          {groups.map((groupe) =>
            groupe.events.length === 1 ? (
              <tbody role="rowgroup" key={groupe.events[0].id}>
                <EventRow event={groupe.events[0]} />
              </tbody>
            ) : (
              <CompetitionRows
                key={groupe.events[0].id}
                groupe={groupe}
                ouvert={ouverts.has(groupe.events[0].id)}
                onBascule={() => basculer(groupe.events[0].id)}
              />
            ),
          )}
          </table>
        </div>
      </div>

      {/* Sous 1105 px (948 px de grille + CHROME_RAIL_REPLIE), la grille ne
          tient plus (#461, WCAG 1.4.10). Le repli par compétition (#463) y
          est plus utile encore : c'est en carte que quinze lignes coûtent
          quinze écrans. */}
      <div data-testid="epreuves-cartes" data-affichage="cartes" className="min-[1105px]:hidden">
        {groups.map((groupe) =>
          groupe.events.length === 1 ? (
            <CarteEpreuve key={groupe.events[0].id} event={groupe.events[0]} />
          ) : (
            <CartesCompetition
              key={groupe.events[0].id}
              groupe={groupe}
              ouvert={ouverts.has(groupe.events[0].id)}
              onBascule={() => basculer(groupe.events[0].id)}
            />
          ),
        )}
      </div>

      {isPending && events.length === 0 && (
        <p style={{ padding: 24, textAlign: "center", fontSize: 14, color: "var(--tcn-text-faint)" }}>
          Chargement…
        </p>
      )}

      <div ref={sentinel} aria-hidden />
      {isFetchingNextPage && !isFetchNextPageError && (
        <p style={{ padding: 16, textAlign: "center", fontSize: 14, color: "var(--tcn-text-faint)" }}>
          Chargement…
        </p>
      )}
      {isFetchNextPageError && (
        <div style={{ padding: 16, textAlign: "center", fontSize: 14, color: "var(--tcn-text-faint)" }}>
          <p>Impossible de charger la suite des épreuves.</p>
          {/* Reste monté pendant la nouvelle tentative, `aria-busy` plutôt que
              démonté : le focus clavier ne retombe pas sur le <body>. */}
          <Button
            variant="secondary"
            size="sm"
            aria-busy={isFetchingNextPage}
            onClick={() => {
              if (!isFetchingNextPage) fetchNextPage();
            }}
            style={{ marginTop: 10 }}
          >
            Réessayer
          </Button>
        </div>
      )}
    </Card>
  );
}

const ROW_STYLE = {
  display: "grid",
  gridTemplateColumns: COLS,
  columnGap: GAP,
  alignItems: "center",
  padding: `15px ${PADDING_X}px`,
  borderBottom: "1px solid var(--tcn-border-faint)",
} as const;

/**
 * Compteur TCN : la pastille du club, ou le tiret d'absence — jamais `null`,
 * qui viderait la cellule au lieu de dire « zéro » (revue #461, régression
 * réelle sur `CartesCompetition`).
 */
function tcnCompteur(count: number) {
  return count > 0 ? (
    <Badge count>
      {count}{" "}
      {/* La carte n'a pas d'en-tête de colonne : le nombre seul n'y dit rien. */}
      <span className="sr-only">{plural(count, "membre")} TCN</span>
    </Badge>
  ) : (
    <>
      <span aria-hidden style={{ color: "var(--tcn-text-faint)" }}>—</span>
      <span className="sr-only">aucun membre TCN</span>
    </>
  );
}

/**
 * Ce que la grille et les cartes lisent identiquement pour une épreuve — un
 * seul calcul, pour que les deux arbres ne puissent pas diverger en silence
 * (#461).
 */
function eventDerived(ev: EventOut, label?: string) {
  return {
    date: formatDate(ev.event_date),
    nom: formatEventName(label ?? ev.event_name, ev.is_relay),
    relais: ev.is_relay ? <Badge variant="orange">Relais</Badge> : null,
    type: eventTypeLabel(ev.event_type),
    format: formatToken(ev.event_type, ev.distance_km),
    resultats: libelleResultats(ev.total, ev.pending_count),
    tcn: tcnCompteur(ev.tcn_count),
  };
}

/** Une épreuve qui n'a que des résultats en attente le dit, au lieu de « 0 résultat » (#1273). */
function libelleResultats(total: number, pendingCount: number | undefined): string {
  return pendingOnlyLabel(total, pendingCount) ?? motCompte(total, "résultat");
}

/** Même dérivation pour une ligne de compétition parente. */
function groupDerived(groupe: EventGroup) {
  return {
    date: formatDate(groupe.events[0].event_date),
    epreuves: `${groupe.events.length} épreuves`,
    resultats: libelleResultats(groupe.total, groupe.pendingCount),
    tcn: tcnCompteur(groupe.tcnCount),
  };
}

/** Une épreuve. `label` remplace son nom quand un groupe porte déjà le préfixe. */
function EventRow({ event: ev, label, indent }: { event: EventOut; label?: string; indent?: boolean }) {
  const { date, nom, relais, type, format, resultats, tcn } = eventDerived(ev, label);
  const href = useEventHref(ev.id);
  return (
    <tr role="row" className="tcn-rowlink" style={ROW_STYLE}>
      <td
        role="cell"
        style={{
          fontSize: 14,
          color: "var(--tcn-text-muted)",
          fontWeight: 600,
          paddingLeft: indent ? 22 : 0,
        }}
      >
        {date}
      </td>
      <td role="cell" style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
        <Link href={href} className="tcn-rowlink__cible" style={{ fontSize: 15, color: "var(--tcn-ink)", fontWeight: 700 }}>
          {nom}
        </Link>
        {relais}
        {/* Même marque et même vocabulaire que la page épreuve (#486) : la
            colonne n'a pas la place d'un libellé, d'où la forme compacte. */}
        <ReliabilityMark isReliable={ev.is_reliable} issues={ev.quality_issues} compact />
      </td>
      <td role="cell" style={{ fontSize: 14, color: "var(--tcn-text-body)" }}>{type}</td>
      <td role="cell">
        <FormatChip>{format}</FormatChip>
      </td>
      <td role="cell" style={{ fontSize: 14, color: "var(--tcn-text-body)" }}>
        {resultats}
      </td>
      <td role="cell">{tcn}</td>
      <td role="cell" style={{ textAlign: "right", color: "var(--tcn-text-disabled)", fontSize: 16 }}><span aria-hidden>→</span></td>
    </tr>
  );
}

/** Ligne de compétition parente dépliable, suivie de ses épreuves quand elle l'est. */
function CompetitionRows({
  groupe,
  ouvert,
  onBascule,
}: {
  groupe: EventGroup;
  ouvert: boolean;
  onBascule: () => void;
}) {
  const { date, epreuves, resultats, tcn } = groupDerived(groupe);
  return (
    <tbody role="rowgroup">
      <tr
        role="row"
        className="tcn-rowlink"
        style={{
          ...ROW_STYLE,
          borderBottom: "1px solid var(--tcn-border-faint)",
          cursor: "pointer",
        }}
        // Pas de `background` ici : `.tcn-rowlink` le pose en couche CSS pour
        // que son `:hover` gagne, et un style en ligne le battrait — la ligne
        // de groupe serait la seule de la liste sans retour au survol.
      >
        <td role="cell" style={{ fontSize: 14, color: "var(--tcn-text-muted)", fontWeight: 600 }}>
          {date}
        </td>
        <td role="cell" style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          {/* Un **bouton**, et il le reste : cette ligne déplie, elle ne
              navigue pas. En faire un lien serait la régression 4.1.2 que #481
              corrige sur le classement d'épreuve. */}
          <button
            type="button"
            onClick={onBascule}
            aria-expanded={ouvert}
            className="tcn-rowlink__cible"
            style={{ font: "inherit", fontSize: 15, color: "var(--tcn-ink)", fontWeight: 700, background: "none", border: "none", padding: 0, textAlign: "left", cursor: "pointer" }}
          >
            {groupe.prefix}
          </button>
        </td>
        {/* Le décompte tient la colonne « Type » : les épreuves d'une même
            compétition n'en partagent ni le type ni le format. */}
        <td role="cell" style={{ fontSize: 14, color: "var(--tcn-text-muted)" }}>
          {epreuves}
        </td>
        <td role="cell" />
        <td role="cell" style={{ fontSize: 14, color: "var(--tcn-text-body)" }}>
          {resultats}
        </td>
        <td role="cell">{tcn}</td>
        {/* `aria-hidden` sur le glyphe, **jamais** sur la cellule : posé sur le
            `<td>`, il retirait la cellule de l'arbre et la ligne de groupe
            annonçait 6 cellules pour 7 colonnes — l'incohérence même que la
            promesse 1.3.1 de #481 interdit. L'état déplié est déjà porté par
            l'`aria-expanded` du bouton. */}
        <td
          role="cell"
          style={{ textAlign: "right", color: "var(--tcn-text-muted)", fontSize: 16 }}
        >
          <span aria-hidden>{ouvert ? "▾" : "▸"}</span>
        </td>
      </tr>
      {ouvert &&
        groupe.events.map((ev) => (
          <EventRow key={ev.id} event={ev} label={eventSuffix(ev.event_name, groupe.prefix)} indent />
        ))}
    </tbody>
  );
}

/** Une épreuve, repliée en carte. `label` remplace son nom sous un groupe. */
function CarteEpreuve({ event: ev, label }: { event: EventOut; label?: string }) {
  const { date, nom, relais, type, format, resultats, tcn } = eventDerived(ev, label);
  const href = useEventHref(ev.id);
  return (
    <LigneCarte
      href={href}
      surtitre={date}
      titre={
        <>
          {nom}
          {relais}
          {/* Même marque que la ligne de grille (#486) : la perdre sous `md`
              retirerait le signal de fiabilité à la moitié mobile du trafic. */}
          <ReliabilityMark isReliable={ev.is_reliable} issues={ev.quality_issues} compact />
        </>
      }
      valeur={tcn}
      meta={
        <>
          <span>{type}</span>
          <FormatChip>{format}</FormatChip>
          <span>{resultats}</span>
        </>
      }
    />
  );
}

/** Carte de compétition dépliable, suivie de ses épreuves quand elle l'est. */
function CartesCompetition({
  groupe,
  ouvert,
  onBascule,
}: {
  groupe: EventGroup;
  ouvert: boolean;
  onBascule: () => void;
}) {
  const { date, epreuves, resultats, tcn } = groupDerived(groupe);
  return (
    <>
      <LigneCarte
        onSelect={onBascule}
        ouvert={ouvert}
        surtitre={date}
        titre={groupe.prefix}
        valeur={<span aria-hidden style={{ color: "var(--tcn-text-muted)" }}>{ouvert ? "▾" : "▸"}</span>}
        meta={
          <>
            <span>{epreuves}</span>
            <span>{resultats}</span>
            {tcn}
          </>
        }
      />
      {ouvert && (
        // Retrait : la même hiérarchie que le `indent` de la grille, portée
        // ici par la marge du bloc plutôt que par le padding d'une cellule.
        <div style={{ marginLeft: 16 }}>
          {groupe.events.map((ev) => (
            <CarteEpreuve key={ev.id} event={ev} label={eventSuffix(ev.event_name, groupe.prefix)} />
          ))}
        </div>
      )}
    </>
  );
}

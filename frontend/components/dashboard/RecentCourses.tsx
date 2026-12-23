import Link from "next/link";
import { Card, FormatChip } from "@/components/tcn";
import { EmptyState } from "@/components/ui/empty-state";
import { AddEventLink } from "./SeasonEmptyState";
import { formatDate } from "@/lib/utils/date";
import { formatEventName } from "@/lib/utils/event";
import { formatToken } from "@/lib/utils/format";
import { CLUB_NAME, CLUB_NAME_SHORT } from "@/lib/club";
import type { EventOut } from "@/lib/types";

// Sous-grille : en-tête et lignes partagent les pistes du tableau, là où des pistes
// `auto` calculées ligne par ligne désalignaient les colonnes et débordaient à 360 px.
const ROW_GRID = { display: "grid", gridColumn: "1 / -1", gridTemplateColumns: "subgrid" } as const;

/**
 * Les dernières épreuves du club, triées par date décroissante (#483,
 * NAV-7). Remplace l'ancienne carte "Épreuves préférées" (triée par volume
 * de dossards) : la seule liste de l'écran d'atterrissage doit répondre à
 * "qu'est-ce qui vient de se passer", pas à "que fait-on le plus souvent".
 *
 * Reçoit déjà la liste triée et tronquée — `sortEventsByDateDesc` vit dans
 * `lib/utils/event.ts`, appelé côté page (`(accueil)/page.tsx`). Ce
 * composant ne fait que rendre, dans l'ordre reçu.
 */
export function RecentCourses({ events, href = "/resultats" }: { events: EventOut[]; href?: string }) {
  return (
    <Card>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "4px 16px", marginBottom: 18 }}>
      <h2
        style={{
          fontFamily: "var(--tcn-font-display)",
          fontSize: 24,
          fontWeight: 400,
          color: "var(--tcn-ink)",
          margin: 0,
        }}
      >
        Dernières épreuves
      </h2>
      <Link
        href={href}
        prefetch={false}
        style={{ display: "inline-flex", alignItems: "center", minHeight: 44, fontWeight: 700, fontSize: 15, color: "var(--tcn-ink)", textDecoration: "underline" }}
      >
        Toutes les épreuves →
      </Link>
      </div>
      {events.length === 0 ? (
        <EmptyState
          bare
          className="py-6"
          title="Aucune épreuve récente à afficher"
          action={<AddEventLink />}
        />
      ) : (
        <table
          className="tcn-table"
          role="table"
          style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr) auto auto", columnGap: "clamp(8px, 2vw, 14px)" }}
        >
          <thead role="rowgroup" style={ROW_GRID}>
            <tr
              role="row"
              style={{
                ...ROW_GRID,
                fontSize: 12,
                fontWeight: 700,
                textTransform: "uppercase",
                letterSpacing: ".04em",
                color: "var(--tcn-text-faint)",
                paddingBottom: 10,
                borderBottom: "1px solid var(--tcn-border)",
              }}
            >
              <th role="columnheader" scope="col">Date</th>
              <th role="columnheader" scope="col">Épreuve</th>
              <th role="columnheader" scope="col">Format</th>
              <th role="columnheader" scope="col" title={CLUB_NAME} style={{ textAlign: "right" }}>{CLUB_NAME_SHORT}</th>
            </tr>
          </thead>
          <tbody role="rowgroup" style={ROW_GRID}>
            {events.map((e, i) => (
              <tr
                key={e.id}
                role="row"
                className="tcn-rowlink"
                style={{
                  ...ROW_GRID,
                  alignItems: "center",
                  padding: "12px 0",
                  borderBottom: i < events.length - 1 ? "1px solid var(--tcn-border-faint)" : "none",
                  fontSize: 15,
                }}
              >
                <td role="cell" style={{ fontFamily: "var(--tcn-font-display)", color: "var(--tcn-text-muted)" }}>
                  {formatDate(e.event_date) || "—"}
                </td>
                <td role="cell" style={{ color: "var(--tcn-ink)", fontWeight: 600, overflowWrap: "break-word" }}>
                  {/* prefetch={false} (#425) : jusqu'à 6 liens au-dessus de la
                      ligne de flottaison, next/link les prefetch tous par défaut
                      dès l'atterrissage sur l'accueil — un coût réseau pour des
                      épreuves au hasard, rarement celle que le visiteur ouvrira. */}
                  <Link href={`/courses/${e.id}`} prefetch={false} className="tcn-rowlink__cible">
                    {formatEventName(e.event_name, e.is_relay)}
                  </Link>
                </td>
                <td role="cell"><FormatChip>{formatToken(e.event_type, e.distance_km)}</FormatChip></td>
                {/* Une épreuve qui n'a que des résultats en attente le dit,
                    plutôt qu'un « 0 » qui la ferait paraître vide (#1273). En
                    forme courte : la piste `auto` ne doit pas écraser le nom à
                    360 px. */}
                {e.total === 0 && e.pending_count ? (
                  <td role="cell" style={{ textAlign: "right", fontSize: 13, color: "var(--tcn-text-muted)" }}>
                    {e.pending_count} en attente
                  </td>
                ) : (
                  <td role="cell" style={{ textAlign: "right", fontFamily: "var(--tcn-font-display)", color: "var(--tcn-ink)", fontWeight: 700 }}>
                    {e.total}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

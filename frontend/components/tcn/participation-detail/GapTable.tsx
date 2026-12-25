import type { Participation } from "@/lib/types";
import { splitColumnsFromKeys } from "@/lib/utils/splits";
import { comparableSeconds } from "@/lib/utils/time";
import { formatDeltaSeconds } from "./ComparisonTable";

/**
 * Deux résultats face à face, segment par segment (#1956, #1959). L'écart va du
 * résultat de la page vers l'autre : « + » dit qu'il est plus lent. Un segment
 * n'apparaît que si les deux l'ont publié, et aucun si l'une des épreuves n'a pas
 * ses temps intermédiaires complets. Classée aux tours, une épreuve ne donne pas d'écart.
 */
export function GapTable({
  mine,
  other,
  headings,
  ranks,
  namesAbove = false,
}: {
  mine: Participation;
  other: Participation;
  headings: [string, string];
  ranks: [string, string];
  /** Des noms trop longs pour une colonne à 360 px : ils passent au-dessus, les en-têtes disent « A » et « B ». */
  namesAbove?: boolean;
}) {
  const byLaps = mine.course.ranked_by_laps || other.course.ranked_by_laps;
  const reliable = mine.course.has_reliable_splits && other.course.has_reliable_splits;
  const keys = reliable ? (mine.stats?.segments ?? Object.keys(mine.splits ?? {})) : [];
  const lines = [
    ...splitColumnsFromKeys(mine.course.event_type, keys).map(({ key, label }) => ({
      label,
      times: [mine.splits?.[key], other.splits?.[key]],
    })),
    { label: "Temps total", times: [mine.total_time, other.total_time] },
  ].filter(({ label, times }) => label === "Temps total" || times.every((time) => comparableSeconds(time) != null));

  return (
    <>
      {namesAbove && (
        <ul style={{ listStyle: "none", margin: "14px 0 0", padding: 0, fontSize: 13, color: "var(--tcn-text-body)" }}>
          {headings.map((name, index) => (
            <li key={LETTERS[index]} aria-label={`${LETTERS[index]} : ${name}`} style={{ overflowWrap: "anywhere" }}>
              <strong>{LETTERS[index]}</strong> : {name}
            </li>
          ))}
        </ul>
      )}
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13, marginTop: 14 }}>
        <thead>
          <tr>
            <td style={cellStyle} />
            {headings.map((heading, index) => (
              <th key={index} scope="col" style={cellStyle}>
                {namesAbove ? (
                  <>
                    <span aria-hidden="true">{LETTERS[index]}</span>
                    <span className="sr-only">{`${LETTERS[index]} : ${heading}`}</span>
                  </>
                ) : (
                  heading
                )}
              </th>
            ))}
            {!byLaps && (
              <th scope="col" style={cellStyle}>
                Écart
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row" style={labelStyle}>Classement</th>
            <td style={cellStyle}>{ranks[0]}</td>
            <td style={cellStyle}>{ranks[1]}</td>
            {!byLaps && <td style={cellStyle} />}
          </tr>
          {lines.map(({ label, times }) => {
            const [a, b] = times.map(comparableSeconds);
            return (
              <tr key={label}>
                <th scope="row" style={labelStyle}>{label}</th>
                <td style={cellStyle}>{times[0] || "—"}</td>
                <td style={cellStyle}>{times[1] || "—"}</td>
                {!byLaps && (
                  <td style={{ ...cellStyle, fontWeight: 700, whiteSpace: "nowrap" }}>
                    {a != null && b != null ? formatDeltaSeconds(a - b) : "—"}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      <p style={{ marginTop: 10, fontSize: 13, color: "var(--tcn-text-faint)" }}>
        {byLaps ? (
          "Épreuve classée au nombre de tours : les temps ne se comparent pas."
        ) : (
          <>
            Écart : « + » quand ce résultat est plus lent, « − » quand il est plus rapide.
            {!reliable && " Les temps intermédiaires ne sont pas assez complets pour comparer les segments."}
          </>
        )}
      </p>
    </>
  );
}

const LETTERS = ["A", "B"];

const cellStyle = {
  padding: "8px 4px",
  textAlign: "right",
  fontFamily: "var(--tcn-font-cond)",
  color: "var(--tcn-text-body)",
  borderBottom: "1px solid var(--tcn-border-faint)",
} as const;

const labelStyle = { ...cellStyle, textAlign: "left", fontWeight: 700 } as const;

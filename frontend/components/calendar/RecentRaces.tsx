import Link from "next/link";
import { Card } from "@/components/tcn";
import { fetchRaces } from "@/lib/calendar/fetch-races";
import { parisDay, recentRaces, shiftDay, type Race } from "@/lib/calendar/races";
import { formatDate } from "@/lib/utils/date";
import { seasonOf, serializeSeasons } from "@/lib/utils/season";

/** Un jour de marge de chaque côté : la date enregistrée diffère parfois de celle du calendrier. */
function resultsAround({ date }: Race): string {
  const from = shiftDay(date, -1);
  const to = shiftDay(date, 1);
  const seasons = serializeSeasons([...new Set([seasonOf(from), seasonOf(to)])]);
  return `/resultats?${new URLSearchParams({ date_from: from, date_to: to, seasons })}`;
}

export async function RecentRaces() {
  const races = recentRaces((await fetchRaces()) ?? [], parisDay(new Date()));
  if (!races.length) return null;
  return (
    <Card style={{ marginBottom: 24 }}>
      <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0 }}>
        Courues récemment au calendrier
      </h2>
      <p style={{ margin: "6px 0 8px", fontSize: 14, color: "var(--tcn-text-muted)" }}>
        Si vous y étiez et qu&apos;elle manque, collez le lien des résultats ci-dessus.
      </p>
      <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {races.map((race) => (
          <li
            key={race.id}
            className="flex flex-wrap items-center justify-between gap-x-4"
            style={{ borderTop: "1px solid var(--tcn-border-faint)", paddingTop: 8, fontSize: 15 }}
          >
            <span className="min-w-0 break-words">
              <span style={{ color: "var(--tcn-text-muted)" }}>{formatDate(race.date)}</span>{" "}
              <strong style={{ color: "var(--tcn-ink)" }}>{race.name}</strong>
              {race.town && <span style={{ color: "var(--tcn-text-muted)" }}> · {race.town}</span>}
            </span>
            {/* prefetch={false} (#425) : six liens vers des listes filtrées, rarement toutes ouvertes. */}
            <Link
              href={resultsAround(race)}
              prefetch={false}
              aria-label={`Voir si elle est déjà là : ${race.name}`}
              className="text-accent-ink inline-flex min-h-11 items-center underline underline-offset-2"
            >
              Voir si elle est déjà là
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

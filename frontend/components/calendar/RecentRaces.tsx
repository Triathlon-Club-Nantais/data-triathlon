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
        Ouvrez une épreuve pour voir si elle est déjà enregistrée. Si elle manque, collez le lien des résultats ci-dessus.
      </p>
      <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {races.map((race) => (
          <li key={race.id} style={{ borderTop: "1px solid var(--tcn-border-faint)", fontSize: 15 }}>
            {/* prefetch={false} (#425) : six liens vers des listes filtrées, rarement toutes ouvertes. */}
            <Link
              href={resultsAround(race)}
              prefetch={false}
              className="flex min-h-11 flex-wrap items-center gap-x-2 break-words py-1"
              style={{ color: "var(--tcn-text-muted)" }}
            >
              {formatDate(race.date)}{" "}
              <strong className="text-accent-ink min-w-0 underline underline-offset-2">{race.name}</strong>{" "}
              {race.town}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

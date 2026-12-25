import Link from "next/link";
import { Card } from "@/components/tcn";
import type { ClubUpcomingRace } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";

/** « Ils préparent » (#1955) : seulement les adhérents qui l'ont accepté, objectif par objectif. */
export function ClubUpcomingRacesCard({ races }: { races: ClubUpcomingRace[] }) {
  if (races.length === 0) return null;

  return (
    <Card>
      <h2
        style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0 }}
      >
        Ils préparent
      </h2>
      <p style={{ margin: "6px 0 0", fontSize: 13, color: "var(--tcn-text-faint)" }}>
        Les épreuves à venir des adhérents qui ont choisi de le dire au club, quels que soient les filtres de la page.
      </p>
      <ul style={{ listStyle: "none", padding: 0, margin: "16px 0 0", display: "grid", gap: 16 }}>
        {races.map((race) => (
          <li key={`${race.race_date}|${race.race_name}`}>
            <div style={{ fontWeight: 700, color: "var(--tcn-ink)", overflowWrap: "anywhere" }}>{race.race_name}</div>
            <div style={{ fontSize: 13, color: "var(--tcn-text-faint)" }}>{formatDate(race.race_date)}</div>
            <ul style={{ listStyle: "none", padding: 0, margin: "4px 0 0", display: "flex", flexWrap: "wrap", columnGap: 16 }}>
              {race.athletes.map((athlete) => (
                <li key={athlete.id}>
                  <Link
                    href={`/athletes/${athlete.id}`}
                    className="tcn-cible-tactile inline-flex items-center text-sm text-accent-ink underline underline-offset-2"
                  >
                    {athlete.prenom} {athlete.nom}
                  </Link>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </Card>
  );
}

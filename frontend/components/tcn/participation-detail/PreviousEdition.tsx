import Link from "next/link";
import type { Participation } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";
import { ordinalFr } from "@/lib/utils/format";
import { Card } from "../Card";
import { Eyebrow } from "../Eyebrow";
import { GapTable } from "./GapTable";

const rankOf = ({ rank_overall, course_finishers }: Participation) => {
  if (rank_overall == null) return "—";
  return course_finishers && course_finishers >= rank_overall
    ? `${ordinalFr(rank_overall)} sur ${course_finishers}`
    : ordinalFr(rank_overall);
};

/** Le même athlète à l'édition précédente (#1956). */
export function PreviousEdition({
  current,
  previous,
}: {
  current: Participation;
  previous: Participation;
}) {
  return (
    <section aria-labelledby="titre-edition-precedente" style={{ marginBottom: 24 }}>
      <Card>
        <h2 id="titre-edition-precedente" style={{ margin: 0 }}>
          <Eyebrow>Édition précédente</Eyebrow>
        </h2>
        <ul style={{ listStyle: "none", margin: "12px 0 0", padding: 0, fontSize: 13, color: "var(--tcn-text-body)" }}>
          <li>
            {current.course.name}, le {formatDate(current.course.event_date)}
          </li>
          <li>
            <Link
              href={`/courses/${previous.course.id}/participations/${previous.id}`}
              className="tcn-cible-tactile inline-flex items-center underline underline-offset-2"
            >
              {previous.course.name}, le {formatDate(previous.course.event_date)}
            </Link>
          </li>
        </ul>
        <GapTable
          mine={current}
          other={previous}
          headings={[current.course.event_date!.slice(0, 4), previous.course.event_date!.slice(0, 4)]}
          ranks={[rankOf(current), rankOf(previous)]}
        />
        <p style={{ marginTop: 6, fontSize: 13, color: "var(--tcn-text-faint)" }}>
          Le parcours et les conditions peuvent différer d&apos;une édition à l&apos;autre.
        </p>
      </Card>
    </section>
  );
}

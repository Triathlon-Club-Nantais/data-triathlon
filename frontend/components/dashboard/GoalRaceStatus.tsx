"use client";

import Link from "next/link";
import { useRef } from "react";
import { AnnonceStatut, Badge, Button } from "@/components/tcn";
import { statusLabel } from "@/lib/calendar/races";
import { useUpdateGoalDate } from "@/lib/queries/auth";
import { useCalendarRaces } from "@/lib/queries/calendar";
import type { SeasonGoal } from "@/lib/types";
import { formatDate, localToday } from "@/lib/utils/date";
import { currentSeason, seasonOf } from "@/lib/utils/season";

/** Ce que l'adhérent peut faire pour son épreuve cible : s'inscrire avant, ajouter les résultats après (#2173). */
export function GoalRaceStatus({ goal }: { goal: SeasonGoal }) {
  if (goal.kind !== "race") return null;
  const awaiting = goal.outcome === "awaiting_results" && !goal.course_id && !goal.not_judged;
  if (goal.calendar_race_id && (awaiting || goal.outcome === "upcoming")) return <CalendarStatus goal={goal} />;
  return awaiting ? <AddResults date={goal.race_date!} /> : null;
}

function AddResults({ date }: { date: string }) {
  // Sans `scope` : la ligne cherchée peut être hors du club (fiche en double, nom mal orthographié).
  const races = `/resultats?${new URLSearchParams({ date_from: date, date_to: date, seasons: String(seasonOf(date)) })}`;
  return (
    <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>
      Cherchez-la parmi{" "}
      <Link href={races} className="text-accent-ink underline underline-offset-2">les épreuves du {formatDate(date)}</Link>.
      {" "}Si elle n&apos;y est pas, vous pouvez{" "}
      <Link href="/ajouter" className="text-accent-ink underline underline-offset-2">l&apos;ajouter</Link>.
    </p>
  );
}

/** Calendrier en panne ou épreuve retirée : l'objectif se lit sans lui. */
function CalendarStatus({ goal }: { goal: SeasonGoal }) {
  const race = useCalendarRaces(true).data?.find((r) => r.id === goal.calendar_race_id);
  const save = useUpdateGoalDate();
  const block = useRef<HTMLDivElement>(null);
  if (goal.outcome === "awaiting_results") {
    // Date de l'objectif passée : le calendrier ne compte que si l'épreuve n'a pas eu lieu.
    if (!race || (race.status !== "annule" && race.date < localToday())) return <AddResults date={race?.date ?? goal.race_date!} />;
  } else if (!race) return null;

  const moved = race.status !== "annule" && race.date !== goal.race_date;
  const sameSeason = seasonOf(race.date) === currentSeason();

  function updateDate(date: string) {
    if (save.isPending) return;
    // Le bouton quitte le DOM avec le focus, qui retomberait sur `<body>`.
    save.mutate({ goal, date }, { onSuccess: () => block.current?.focus() });
  }

  return (
    <div ref={block} tabIndex={-1} style={{ display: "grid", justifyItems: "start", gap: 8, marginTop: 8, fontSize: 13 }}>
      <AnnonceStatut texte={save.isSuccess ? "Date de l'objectif mise à jour." : ""} />
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
        <Badge variant={race.status === "ouvert" ? "orange" : "neutral"} style={{ borderRadius: "var(--tcn-radius-lg)" }}>
          {statusLabel(race)}
        </Badge>
        {race.registrationUrl && (
          <a
            href={race.registrationUrl}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`S'inscrire : ${goal.race_name}`}
            className="tcn-btn tcn-btn--sm tcn-btn--primary"
          >
            S&apos;inscrire
          </a>
        )}
      </div>
      {moved && (
        <p style={{ margin: 0 }}>
          Le calendrier annonce maintenant cette épreuve le {formatDate(race.date)}
          {sameSeason ? "." : ", hors de la saison en cours : l'objectif garde sa date."}
        </p>
      )}
      {moved && sameSeason && (
        <Button
          variant="secondary"
          size="sm"
          aria-label={`Mettre à jour la date de l'objectif : ${goal.race_name}`}
          aria-disabled={save.isPending || undefined}
          onClick={() => updateDate(race.date)}
        >
          Mettre à jour la date
        </Button>
      )}
      {save.error && <p role="alert" style={{ margin: 0, color: "var(--tcn-danger)" }}>{save.error.message}</p>}
    </div>
  );
}

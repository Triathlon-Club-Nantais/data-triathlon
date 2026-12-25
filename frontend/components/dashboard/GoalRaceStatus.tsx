"use client";

import Link from "next/link";
import { useRef } from "react";
import { AnnonceStatut, Badge, Button } from "@/components/tcn";
import { statusLabel } from "@/lib/calendar/races";
import { useSaveSeasonGoal } from "@/lib/queries/auth";
import { useCalendarRaces } from "@/lib/queries/calendar";
import type { SeasonGoal } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";
import { currentSeason, seasonOf } from "@/lib/utils/season";

/** Ce que l'adhérent peut faire pour son épreuve cible : s'inscrire avant, ajouter les résultats après (#2173). */
export function GoalRaceStatus({ goal }: { goal: SeasonGoal }) {
  if (goal.kind !== "race") return null;
  if (goal.outcome === "upcoming" && goal.calendar_race_id) return <CalendarStatus goal={goal} />;
  if (goal.outcome === "awaiting_results" && !goal.course_id && !goal.not_judged) {
    return (
      <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>
        Si l&apos;épreuve n&apos;est pas encore sur le site, vous pouvez{" "}
        <Link href="/ajouter" className="text-accent-ink underline underline-offset-2">l&apos;ajouter</Link>.
      </p>
    );
  }
  return null;
}

/** Calendrier en panne ou épreuve retirée : rien, l'objectif se lit sans lui. */
function CalendarStatus({ goal }: { goal: SeasonGoal }) {
  const race = useCalendarRaces(true).data?.find((r) => r.id === goal.calendar_race_id);
  const save = useSaveSeasonGoal();
  const block = useRef<HTMLDivElement>(null);
  if (!race) return null;

  const moved = race.status !== "annule" && race.date !== goal.race_date;
  const sameSeason = seasonOf(race.date) === currentSeason();

  function updateDate(date: string) {
    if (save.isPending) return;
    const { kind, event_type, target, major, public: isPublic, shared_with_club, calendar_race_id, race_name } = goal;
    save.mutate(
      { id: goal.id, body: { kind, event_type, target, major, public: isPublic, shared_with_club, calendar_race_id, race_name, race_date: date } },
      // Le bouton quitte le DOM avec le focus, qui retomberait sur `<body>`.
      { onSuccess: () => block.current?.focus() },
    );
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

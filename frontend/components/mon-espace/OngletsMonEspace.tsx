"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";
import { EventsTable } from "@/components/athletes/EventsTable";
import { AthleteChallenges } from "@/components/challenges/AthleteChallenges";
import { SeasonGoals } from "@/components/dashboard/SeasonGoals";
import { Card } from "@/components/tcn";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { messageDeRefus } from "@/lib/api/refus";
import { useMyVolunteerActions } from "@/lib/queries/auth";
import type { AthleteChallenge, Participation } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";
import { currentSeason } from "@/lib/utils/season";
import { OngletDisciplines } from "./OngletDisciplines";
import { OngletProgression } from "./OngletProgression";
import { OngletRecords } from "./OngletRecords";

const ONGLET_PARAM = "onglet";

const REFUS = {
  sujet: "vos actions de bénévolat",
  action: "consulter vos actions de bénévolat",
};

function MesActionsBenevolat() {
  const actions = useMyVolunteerActions(true);
  const lien = (
    <Link href="/benevolat" className="font-semibold text-accent-ink underline underline-offset-2">
      Déclarer une action
    </Link>
  );

  return (
    <Card>
      <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0 }}>
        Actions de bénévolat validées
      </h2>
      {actions.isPending ? (
        <Skeleton className="mt-4 h-16 w-full" />
      ) : actions.isError ? (
        <EmptyState bare {...messageDeRefus(actions.error, REFUS)} />
      ) : actions.data.length === 0 ? (
        <EmptyState bare title="Aucune action de bénévolat validée" description={<>{lien} pour qu&apos;elle apparaisse ici une fois acceptée.</>} />
      ) : (
        <>
          <ul style={{ listStyle: "none", padding: 0, margin: "12px 0 0" }}>
            {actions.data.map((action) => (
              <li key={action.id} style={{ marginTop: 10 }}>
                <strong>{action.title ?? "Action sans titre"}</strong>
                <span style={{ color: "var(--tcn-text-faint)" }}> (déclarée le {formatDate(action.created_at)}, saison {action.season})</span>
              </li>
            ))}
          </ul>
          <p style={{ marginTop: 16 }}>{lien}</p>
        </>
      )}
    </Card>
  );
}

/** Carte à onglets de Mon espace (#1696) : l'onglet vit dans `?onglet=`, écrit par `replaceState` (vue, pas navigation). */
export function OngletsMonEspace({
  athleteId,
  athleteName,
  participations,
  carriere,
  challenges,
  federalOnly,
  precedent,
  seasons,
}: {
  federalOnly: boolean;
  precedent: Participation[] | null;
  seasons: number[];
  athleteId: number;
  athleteName: string;
  participations: Participation[];
  carriere: Participation[];
  challenges: AthleteChallenge[];
}) {
  const pathname = usePathname();
  const sp = useSearchParams();
  const onglets = [
    { value: "epreuves", label: "Épreuves" },
    { value: "objectifs", label: "Objectifs" },
    { value: "progression", label: "Progression" },
    { value: "records", label: "Records" },
    { value: "disciplines", label: "Disciplines" },
    { value: "benevolat", label: "Bénévolat" },
  ];
  // Figé par sélection : une relecture en arrière-plan ne change pas d'onglet sous les yeux de l'adhérent.
  // Pas de `key` sur le composant : elle effacerait un objectif en cours de saisie.
  const selection = `${seasons.join()}-${federalOnly}`;
  const defaultTab = participations.length === 0 && seasons.length === 1 && seasons[0] === currentSeason() ? "objectifs" : "epreuves";
  const [frozen, setFrozen] = useState({ selection, defaultTab });
  if (frozen.selection !== selection) setFrozen({ selection, defaultTab });
  const courant = onglets.find((o) => o.value === sp.get(ONGLET_PARAM))?.value ?? frozen.defaultTab;

  function choisir(valeur: unknown) {
    const params = new URLSearchParams(sp.toString());
    params.set(ONGLET_PARAM, String(valeur));
    window.history.replaceState(null, "", `${pathname}?${params.toString()}`);
  }

  return (
    <Tabs value={courant} onValueChange={choisir}>
      {/* Bord droit estompé : la suite de la barre se devine. Le retrait de même largeur dégage le dernier onglet en fin de défilement. */}
      <TabsList variant="line" aria-label="Mon espace" activateOnFocus className="h-auto group-data-horizontal/tabs:h-auto max-w-full pb-2 justify-start overflow-x-auto overflow-y-hidden pr-7 scroll-pr-7 [mask-image:linear-gradient(to_right,#000_calc(100%-28px),transparent)]">
        {onglets.map((o) => (
          <TabsTrigger key={o.value} value={o.value} className="min-h-11">
            {o.label}
          </TabsTrigger>
        ))}
      </TabsList>
      <TabsContent value="progression">
        <OngletProgression courant={participations} precedent={precedent} seasons={seasons} />
      </TabsContent>
      <TabsContent value="records">
        <OngletRecords selection={participations} carriere={carriere} />
      </TabsContent>
      <TabsContent value="disciplines">
        <OngletDisciplines participations={participations} federalOnly={federalOnly} seasons={seasons} />
      </TabsContent>
      <TabsContent value="epreuves" className="space-y-6">
        {participations.length === 0 ? (
          <EmptyState title="Aucune épreuve sur cette sélection" />
        ) : (
          <EventsTable participations={participations} athleteId={athleteId} athleteName={athleteName} />
        )}
        <AthleteChallenges challenges={challenges} />
      </TabsContent>
      <TabsContent value="benevolat">
        <MesActionsBenevolat />
      </TabsContent>
      <TabsContent value="objectifs">
        <SeasonGoals seasons={seasons} />
      </TabsContent>
    </Tabs>
  );
}

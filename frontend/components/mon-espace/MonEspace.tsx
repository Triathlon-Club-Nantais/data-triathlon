"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { AddEventLink } from "@/components/dashboard/SeasonEmptyState";
import { IncludeOtherDisciplinesLink } from "@/components/layout/DisciplineToggle";
import { apiClient } from "@/lib/api/client";
import { messageDeRefus } from "@/lib/api/refus";
import { chiffresSaison, fenetreSaisonPrecedente } from "@/lib/mon-espace";
import { useHydratedSession } from "@/lib/queries/auth";
import { seasonAbsenceLabel, seasonOf, seasonPeriodLabel, serializeSeasons } from "@/lib/utils/season";
import { ColonneDroite } from "./ColonneDroite";
import { InvitationMonEspace } from "./InvitationMonEspace";
import { MesChiffres } from "./MesChiffres";
import { ObjectifMajeur } from "./ObjectifMajeur";
import { OngletsMonEspace } from "./OngletsMonEspace";
import { SqueletteMonEspace } from "./SqueletteMonEspace";

const REFUS = { sujet: "résultats", action: "consulter vos résultats" };

/** Grille de Mon espace : la navigation est le rail de l'application, à gauche. */
export function MonEspaceLayout({ centre, droite }: { centre: ReactNode; droite: ReactNode }) {
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div data-testid="mon-espace-centre" className="min-w-0 space-y-6">
        {centre}
      </div>
      <aside data-testid="mon-espace-droite" aria-label="En plus" className="min-w-0 space-y-6">
        {droite}
      </aside>
    </div>
  );
}

/** Sélection sans épreuve : le dire, avec la sortie vers la dernière saison remplie dès que la carrière est lue. */
function SaisonVide({ athleteId, seasons, federalOnly }: { athleteId: number; seasons: number[]; federalOnly: boolean }) {
  const pathname = usePathname();
  const params = new URLSearchParams(useSearchParams().toString());
  // Même requête que la colonne de droite : le cache la partage.
  const carriere = useQuery({
    queryKey: ["mon-espace", "carriere", athleteId, federalOnly],
    queryFn: () => apiClient.getAthlete(athleteId, { federal_only: federalOnly }),
    retry: false,
  });
  const remplies = (carriere.data?.participations ?? []).flatMap((p) => (p.course.event_date ? [seasonOf(p.course.event_date)] : []));
  const derniere = remplies.length > 0 ? Math.max(...remplies) : null;
  params.set("seasons", String(derniere));
  return (
    <div>
      <p>
        Pas d&apos;épreuve {seasonPeriodLabel(seasons)}
        {federalOnly && ", sans compter les autres disciplines"}.{" "}
        {derniere !== null && (
          <Link href={`${pathname}?${params.toString()}`} className="whitespace-nowrap font-semibold text-accent-ink underline underline-offset-2">
            Voir {seasonAbsenceLabel([derniere])}
          </Link>
        )}
      </p>
      <div className="flex flex-wrap items-center gap-x-4">
        {federalOnly && <IncludeOtherDisciplinesLink />}
        {carriere.data?.participations.length === 0 && <AddEventLink />}
      </div>
    </div>
  );
}

/** Mon espace du membre dont le compte est rattaché à une fiche (#1695). */
export function MonEspace({ seasons, federalOnly }: { seasons: number[]; federalOnly: boolean }) {
  const session = useHydratedSession();
  const athlete = session.data?.athlete ?? null;
  const filters = { federal_only: federalOnly };

  const courant = useQuery({
    queryKey: ["mon-espace", "chiffres", athlete?.id, serializeSeasons(seasons), federalOnly],
    queryFn: () => apiClient.getAthlete(athlete!.id, { seasons: serializeSeasons(seasons), ...filters }),
    enabled: athlete !== null,
    retry: false,
  });

  // Écart seulement sur une saison : comparer à date égale n'a pas de sens sur plusieurs.
  const saison = seasons.length === 1 ? seasons[0] : null;
  const precedent = useQuery({
    queryKey: ["mon-espace", "precedent", athlete?.id, saison, federalOnly],
    queryFn: async () => {
      const { start, end } = fenetreSaisonPrecedente(saison!, new Date());
      const { participations } = await apiClient.getAthlete(athlete!.id, { seasons: String(saison! - 1), ...filters });
      return participations.filter((p) => p.course.event_date !== null && p.course.event_date >= start && p.course.event_date <= end);
    },
    enabled: athlete !== null && saison !== null,
    retry: false,
  });

  if (session.data === undefined) {
    return session.error ? <p role="alert">{session.error.message}</p> : <SqueletteMonEspace />;
  }
  if (athlete === null) return <InvitationMonEspace session={session.data} />;
  if (courant.error) {
    const { description } = messageDeRefus(courant.error, REFUS);
    return <p role="alert">{description}</p>;
  }
  if (courant.isPending) return <SqueletteMonEspace />;

  return (
    <MonEspaceLayout
      centre={
        <>
          {courant.data.participations.length === 0 && <SaisonVide athleteId={athlete.id} seasons={seasons} federalOnly={federalOnly} />}
          <ObjectifMajeur />
          <MesChiffres courant={chiffresSaison(courant.data.participations)} precedent={precedent.data ? chiffresSaison(precedent.data) : null} />
          <OngletsMonEspace
            athleteId={athlete.id}
            athleteName={`${athlete.prenom} ${athlete.nom}`}
            participations={courant.data.participations}
            challenges={courant.data.challenges}
            federalOnly={federalOnly}
            precedent={precedent.data ?? null}
            seasons={seasons}
          />
        </>
      }
      droite={<ColonneDroite athleteId={athlete.id} selection={courant.data.participations} seasons={seasons} federalOnly={federalOnly} />}
    />
  );
}

"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { ReadFailure, readFailed } from "@/components/dashboard/ReadFailure";
import { AddEventLink, LINK_CLASS } from "@/components/dashboard/SeasonEmptyState";
import { IncludeOtherDisciplinesLink } from "@/components/layout/DisciplineToggle";
import { messageDeRefus } from "@/lib/api/refus";
import { chiffresSaison, fenetreSaisonPrecedente, participationsDesSaisons } from "@/lib/mon-espace";
import { useHydratedSession } from "@/lib/queries/auth";
import type { Participation } from "@/lib/types";
import { currentSeason, seasonAbsenceLabel, seasonOf, seasonPeriodLabel } from "@/lib/utils/season";
import { ColonneDroite } from "./ColonneDroite";
import { InvitationMonEspace } from "./InvitationMonEspace";
import { MesChiffres } from "./MesChiffres";
import { ObjectifMajeur } from "./ObjectifMajeur";
import { OngletsMonEspace } from "./OngletsMonEspace";
import { SqueletteMonEspace } from "./SqueletteMonEspace";
import { useCarriere } from "./useCarriere";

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

/** Sélection sans épreuve : le dire, avec la sortie vers la dernière saison remplie. */
function SaisonVide({ carriere, seasons, federalOnly }: { carriere: Participation[]; seasons: number[]; federalOnly: boolean }) {
  const pathname = usePathname();
  const params = new URLSearchParams(useSearchParams().toString());
  const remplies = carriere.flatMap((p) => (p.course.event_date ? [seasonOf(p.course.event_date)] : []));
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
        {seasons.length === 1 && seasons[0] === currentSeason() && (
          <Link href="/calendrier" className={LINK_CLASS}>
            <span>
              Voir le calendrier <span aria-hidden="true">→</span>
            </span>
          </Link>
        )}
        <AddEventLink label="Ajouter un résultat" />
      </div>
    </div>
  );
}

/** Mon espace du membre dont le compte est rattaché à une fiche (#1695). */
export function MonEspace({ seasons, federalOnly }: { seasons: number[]; federalOnly: boolean }) {
  const session = useHydratedSession();
  const athlete = session.data?.athlete ?? null;
  const carriere = useCarriere(athlete?.id, federalOnly);
  const selection = carriere.data && participationsDesSaisons(carriere.data.participations, seasons);

  // Écart seulement sur une saison : comparer à date égale n'a pas de sens sur plusieurs.
  let precedent: Participation[] | null = null;
  if (carriere.data && seasons.length === 1) {
    const { start, end } = fenetreSaisonPrecedente(seasons[0], new Date());
    precedent = carriere.data.participations.filter(
      (p) => p.course.event_date !== null && p.course.event_date >= start && p.course.event_date <= end,
    );
  }

  if (session.data === undefined) {
    return readFailed(session) ? (
      <ReadFailure key="session" query={session} message={(error) => error.message} pending={<SqueletteMonEspace />} />
    ) : (
      <SqueletteMonEspace />
    );
  }
  if (athlete === null) return <InvitationMonEspace session={session.data} />;
  // Une relance en échec garde les données déjà lues : l'écran d'erreur ne vaut que sans elles.
  if (!carriere.data || !selection) {
    return readFailed(carriere) ? (
      <ReadFailure
        key="carriere"
        query={carriere}
        message={(error) => messageDeRefus(error, REFUS).description}
        pending={<SqueletteMonEspace />}
      />
    ) : (
      <SqueletteMonEspace />
    );
  }
  const toutes = carriere.data.participations;

  return (
    <MonEspaceLayout
      centre={
        <>
          <ObjectifMajeur />
          <MesChiffres courant={chiffresSaison(selection)} precedent={precedent ? chiffresSaison(precedent) : null} />
          {selection.length === 0 && <SaisonVide carriere={toutes} seasons={seasons} federalOnly={federalOnly} />}
          <OngletsMonEspace
            athleteId={athlete.id}
            athleteName={`${athlete.prenom} ${athlete.nom}`}
            participations={selection}
            carriere={toutes}
            challenges={carriere.data.challenges}
            federalOnly={federalOnly}
            precedent={precedent}
            seasons={seasons}
          />
        </>
      }
      droite={<ColonneDroite athleteId={athlete.id} carriere={toutes} selection={selection} seasons={seasons} federalOnly={federalOnly} />}
    />
  );
}

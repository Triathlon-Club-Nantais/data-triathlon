"use client";

import { DisciplineToggle } from "@/components/layout/DisciplineToggle";
import { FieldLabel } from "@/components/layout/FieldLabel";
import { SeasonSelector, SeasonTags } from "@/components/dashboard/SeasonSelector";
import { Eyebrow } from "@/components/tcn";
import { useHydratedSession } from "@/lib/queries/auth";
import { seasonSelectionLabel } from "@/lib/utils/season";
import type { Season } from "@/lib/types";

/**
 * En-tête de Mon espace : les filtres n'agissent que sur la fiche rattachée (#2285). Session
 * pas encore lue : leur place est réservée, masquée, pour que rien ne bouge chez l'adhérent
 * rattaché. Lecture en échec : la place est rendue (#2304).
 */
export function EnTeteMonEspace({ seasons, selected }: { seasons: Season[]; selected: number[] }) {
  const { data: session, errorUpdateCount } = useHydratedSession();
  const linked = Boolean(session?.athlete);
  const filtres = linked || (session === undefined && !errorUpdateCount);
  const masque = linked ? undefined : ({ visibility: "hidden" } as const);
  return (
    // En-tête en colonne : titre + barre d'outils sur une ligne, tags sur la
    // suivante (#445). L'empilement est déclaré au palier `lg` plutôt que
    // laissé à un `flex-wrap` : la barre basculait alors sous le titre à une
    // largeur qui dépendait du `max-content` de la description, donc à un
    // point que rien ne pouvait suivre — et les tags, eux, restaient à
    // droite. Même palier ici et sur `SeasonTags`, les deux bougent
    // ensemble.
    <div className="space-y-3" style={{ marginBottom: 26 }}>
      <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div>
          {filtres && (
            <div style={masque}>
              <Eyebrow>Mon espace</Eyebrow>
            </div>
          )}
          <h1 style={{ fontFamily: "var(--tcn-font-display)", fontSize: "clamp(28px, 5vw, 40px)", fontWeight: 400, color: "var(--tcn-ink)", lineHeight: 1, margin: 0, marginTop: filtres ? 6 : 0 }}>
            {linked ? seasonSelectionLabel(selected) : "Mon espace"}
          </h1>
        </div>
        {filtres && (
          <div data-testid="dashboard-toolbar" style={{ display: "flex", alignItems: "flex-end", gap: 12, flexWrap: "wrap", ...masque }}>
            <div>
              <FieldLabel>Disciplines</FieldLabel>
              <DisciplineToggle />
            </div>
            <div>
              <FieldLabel>Saisons</FieldLabel>
              <SeasonSelector seasons={seasons} />
            </div>
          </div>
        )}
      </div>
      {/* Hors de la barre d'outils, à dessein (#445) : les tags y élargissaient
          la barre jusqu'à la faire basculer sous le titre, tout à gauche. */}
      {filtres && (
        <div style={masque}>
          <SeasonTags seasons={seasons} className="justify-start lg:justify-end" />
        </div>
      )}
    </div>
  );
}

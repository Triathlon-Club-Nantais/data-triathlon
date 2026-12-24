"use client";
import { useState } from "react";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import type { TrainingParticipant, Profile } from "@/lib/types";
import { motCompte, plural } from "@/lib/utils/format";

/**
 * L'appel de fin (#869, US2) — reboucle sur les jeunes marqués présents à
 * l'appel de début pour vérifier qu'aucun n'est manquant.
 *
 * **Aucune écriture** (FR-007, research.md D2) : la liste de présents vient des
 * `participants` de l'écran parent (`AppelPresence`, qui la relit à chaque
 * passage sur cet onglet), et l'état des cases cochées ne vit que dans ce
 * composant, il n'existe nulle part côté serveur. Le démonter (sortie de
 * l'écran) réinitialise l'appel de fin, ce qui **est** le comportement voulu.
 */
export function AppelFin({
  participants,
  profils,
  nonConfirmes = [],
  aJour = true,
  motif = "La liste n'est pas encore actualisée : rien n'est confirmé.",
}: {
  participants: TrainingParticipant[];
  profils: Profile[];
  /** Noms des jeunes dont le pointage n'est pas confirmé par le serveur. */
  nonConfirmes?: string[];
  /** Faux tant que la liste affichée n'est pas confirmée par une lecture récente. */
  aJour?: boolean;
  /** Pourquoi elle ne l'est pas, affiché quand `aJour` est faux. */
  motif?: string;
}) {
  const profilsParId = new Map(profils.map((profil) => [profil.id, profil]));
  const presents = participants.filter((participant) => participant.present === true);
  const [retrouves, setRetrouves] = useState<Set<number>>(new Set());

  function basculer(profileId: number) {
    setRetrouves((precedent) => {
      const suivant = new Set(precedent);
      if (suivant.has(profileId)) {
        suivant.delete(profileId);
      } else {
        suivant.add(profileId);
      }
      return suivant;
    });
  }

  // Un jeune sorti de la liste des présents puis revenu est à revérifier.
  const idsPresents = new Set(presents.map((participant) => participant.profile_id));
  if ([...retrouves].some((id) => !idsPresents.has(id))) {
    setRetrouves(new Set([...retrouves].filter((id) => idsPresents.has(id))));
  }

  const alerte = [
    nonConfirmes.length > 0 &&
      `${plural(nonConfirmes.length, "Pointage")} non ${plural(nonConfirmes.length, "confirmé")} : ${nonConfirmes.join(", ")}.`,
    !aJour && motif,
  ]
    .filter(Boolean)
    .join(" ");

  if (presents.length === 0) {
    if (alerte) return <p aria-live="polite" className="text-lg font-medium">{alerte}</p>;
    return (
      <EmptyState
        title="Rien à vérifier"
        description="Aucun jeune n'a encore été pointé présent à l'appel de début."
      />
    );
  }

  const manquants = presents.filter((participant) => !retrouves.has(participant.profile_id)).length;

  return (
    <div className="space-y-4">
      <p aria-live="polite" className="text-lg font-medium">
        {manquants > 0
          ? `${motCompte(manquants, "jeune")} ${plural(manquants, "restant")} à vérifier.`
          : !alerte && "Tous les jeunes présents à l'appel de début ont été retrouvés."}
        {alerte && <span className="block">{alerte}</span>}
      </p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {presents.map((participant) => {
          const profil = profilsParId.get(participant.profile_id);
          const nom = profil
            ? `${profil.first_name} ${profil.last_name}`
            : `Jeune n° ${participant.profile_id}`;
          const retrouve = retrouves.has(participant.profile_id);
          return (
            <Card key={participant.profile_id} className="p-0">
              <label className="flex min-h-11 cursor-pointer items-center gap-3 p-4">
                <input
                  type="checkbox"
                  className="size-5 shrink-0 accent-[var(--tcn-orange)]"
                  checked={retrouve}
                  onChange={() => basculer(participant.profile_id)}
                  aria-label={nom}
                />
                <span className={retrouve ? "text-[var(--tcn-text-faint)]" : "font-medium"}>
                  {nom}
                </span>
              </label>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

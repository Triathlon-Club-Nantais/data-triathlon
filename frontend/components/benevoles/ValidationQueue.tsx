"use client";

import { useState } from "react";
import { Card, SegmentedControl } from "@/components/tcn";
import { EmptyState } from "@/components/ui/empty-state";
import { eventTypeLabel } from "@/lib/constants";
import type { Participation, PublishedMatch } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";
import { formatEventName } from "@/lib/utils/event";
import { motCompte } from "@/lib/utils/format";

/** File des résultats en attente de validation (#271, US1), avec un second
 *  onglet pour les entrées signalées non conformes (#437) — tous clubs
 *  confondus. */
export function ValidationQueue({
  participations,
  rejected = [],
  publishedMatches = [],
  selectedId,
  onSelect,
  traitees = 0,
}: {
  participations: Participation[];
  rejected?: Participation[];
  publishedMatches?: PublishedMatch[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  /** Entrées traitées depuis l'ouverture de l'écran (#490, PROF-9). Non
   *  persisté : c'est un encouragement, pas une donnée. */
  traitees?: number;
}) {
  const [onglet, setOnglet] = useState<"file" | "non-conformes">("file");
  const liste = onglet === "file" ? participations : rejected;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        <div role="group" aria-label="Résultats affichés">
          <SegmentedControl
            options={[
              { value: "file", label: `File (${participations.length})` },
              { value: "non-conformes", label: `Non conformes (${rejected.length})` },
            ]}
            value={onglet}
            onChange={(valeur) => setOnglet(valeur as typeof onglet)}
          />
        </div>
        {traitees > 0 && (
          <span style={{ marginLeft: "auto", alignSelf: "center", fontSize: 13, color: "var(--tcn-text-faint)" }}>
            {motCompte(traitees, "traité")}
          </span>
        )}
      </div>

      {liste.length === 0 ? (
        <Card padding={24}>
          {/* « File vide, merci ! » remercie un bénévole qui vient de traiter
              la dernière entrée — pas celui qui arrive sur une file déjà vide
              sans avoir rien fait (`traitees === 0`), pour qui la formule
              sonnait faux (#490, revue UI/UX, P2). */}
          <EmptyState
            bare
            title={
              onglet === "file"
                ? traitees > 0
                  ? "File vide, merci !"
                  : "Aucune entrée en attente de validation"
                : "Aucun résultat signalé non conforme"
            }
            description={
              onglet === "file" && traitees > 0 ? "Tous les résultats déclarés ont été relus." : undefined
            }
          />
        </Card>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {liste.map((participation) => {
            const selectionnee = participation.id === selectedId;
            return (
              <button
                key={participation.id}
                type="button"
                className="tcn-rowlink tcn-rowlink--file"
                aria-current={selectionnee ? "true" : undefined}
                onClick={() => onSelect(participation.id)}
                style={{
                  textAlign: "left",
                  padding: "14px 16px",
                  borderRadius: "var(--tcn-radius-lg)",
                  border: `1.5px solid ${selectionnee ? "var(--tcn-orange)" : "var(--tcn-border)"}`,
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                  width: "100%",
                }}
              >
                <span style={{ fontWeight: 700, color: "var(--tcn-ink)" }}>
                  {participation.athlete.prenom} {participation.athlete.nom}
                </span>
                <span style={{ fontSize: 13, color: "var(--tcn-text-faint)" }}>
                  {formatEventName(participation.course.name, participation.course.is_relay)}
                </span>
                {/* Sans la date ni le format, deux éditions d'une épreuve se confondent. */}
                <span style={{ fontSize: 13, color: "var(--tcn-text-faint)" }}>
                  {[
                    formatDate(participation.course.event_date) || "Date inconnue",
                    eventTypeLabel(participation.course.event_type),
                    participation.course.format_label,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {participation.team_name && (
                  <span style={{ fontSize: 12, color: "var(--tcn-text-body)" }}>
                    Équipe : <strong>{participation.team_name}</strong>
                  </span>
                )}
                {publishedMatches.some((match) => match.participation_id === participation.id) && (
                  <span style={{ fontSize: 13, fontWeight: 700, color: "var(--tcn-warning-text)" }}>
                    Résultat peut-être déjà publié
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

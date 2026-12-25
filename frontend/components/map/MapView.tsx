"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import { MapContainer, TileLayer, CircleMarker, Popup } from "react-leaflet";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import "leaflet/dist/leaflet.css";
import { Alert, Button, SegmentedControl } from "@/components/tcn";
import { Skeleton } from "@/components/ui/skeleton";
import { apiClient } from "@/lib/api/client";
import { messageDeRefus } from "@/lib/api/refus";
import { eventTypeLabel } from "@/lib/constants";
import { CLUB_NAME_SHORT } from "@/lib/club";
import { formatMonth } from "@/lib/utils/date";
import { motCompte } from "@/lib/utils/format";
import { framingPoints, sortByDistance } from "@/lib/utils/map-filters";
import { seasonAbsenceLabel } from "@/lib/utils/season";
import { queryKeys } from "@/lib/queries/keys";
import { COULEURS_CARTE } from "./carte";
import { ListeEpreuves } from "./ListeEpreuves";
import { FitBounds, pointeurGrossier, RecouvrementTuiles, TUILES_OSM, VerrouGlisse, VoileVerrou } from "./touch-lock";

/**
 * Rayon (px) d'un cercle de la carte, proportionnel au nombre de
 * participants. Le plancher est le rayon d'une cible tactile de 24 px de
 * diamètre (WCAG 2.2 2.5.8) — sous ce seuil, un cercle représentant une
 * épreuve à faible effectif devenait un point cliquable de 20 px (#479).
 */
export function rayonCercle(count: number, maxCount: number): number {
  return Math.max(12, Math.min(40, 10 + (count / maxCount) * 30));
}

export function MapView({ scope, seasons }: { scope?: string; seasons: number[] }) {
  const queryClient = useQueryClient();
  const { data, error, isPending, refetch } = useQuery({
    queryKey: queryKeys.eventsGeo(scope, seasons),
    queryFn: () => apiClient.getEventsGeo({ scope, seasons }),
  });
  // `MapView` est chargé en `next/dynamic({ ssr: false })` (app/(public_restricted)/carte/page.tsx) :
  // toujours monté côté client, `window` y existe donc dès ce premier rendu.
  const [verrouillee, setVerrouillee] = useState(pointeurGrossier);
  const [tri, setTri] = useState<"defaut" | "distance">("defaut");

  const eventsAffiches = useMemo(
    () => (tri === "distance" ? sortByDistance(data ?? []) : (data ?? [])),
    [data, tri],
  );
  // Sur `data` et non sur la liste triée : changer de tri ne recadre pas la carte.
  const points = useMemo(() => framingPoints(data ?? []), [data]);

  if (isPending) return <Skeleton className="h-[320px] w-full rounded-md sm:h-[480px]" />;

  if (!data) {
    // Le message disait « Impossible de charger la carte » — ni la cause, ni quoi
    // faire. `messageDeRefus` distingue déjà la session expirée du refus et de la
    // panne, sur les quatre autres écrans qui l'utilisent.
    const { title, description } = messageDeRefus(error, {
      sujet: "lieux des épreuves",
      action: "consulter la carte",
    });
    return (
      <Alert
        status="error"
        title={title}
        action={
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void refetch();
              // Le sélecteur de saison est tombé avec la même panne.
              void queryClient.refetchQueries({ queryKey: queryKeys.seasons(scope) });
            }}
          >
            Réessayer
          </Button>
        }
      >
        {description}
      </Alert>
    );
  }

  if (data.length === 0) {
    // L'état vide ne proposait rien, alors que /ajouter est le chemin qui
    // remplit la carte.
    return (
      <Alert status="warning" title="Aucune épreuve géolocalisée">
        La carte n&apos;en compte aucune sur {seasonAbsenceLabel(seasons)}. Vous pouvez choisir une autre saison ou{" "}
        <Link href="/ajouter" className="font-semibold underline">
          ajouter une épreuve
        </Link>
        .
      </Alert>
    );
  }

  const maxCount = Math.max(...data.map((e) => e.count), 1);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3" role="group" aria-label="Trier les épreuves de la carte">
        <SegmentedControl
          options={[
            { value: "defaut", label: "Tri par défaut" },
            { value: "distance", label: `Plus proches de ${CLUB_NAME_SHORT}` },
          ]}
          value={tri}
          onChange={(v) => setTri(v as "defaut" | "distance")}
        />
      </div>
      {/* `isolate` : les calques de Leaflet (z-index jusqu'à 1000) couvraient menus, recherche et en-tête. */}
      <div className="relative isolate">
        {verrouillee && <VoileVerrou onActiver={() => setVerrouillee(false)} />}
        {/* Zoom fractionnaire : au cran entier inférieur, une carte cadrée sur la France montrait toute l'Europe. */}
        <MapContainer center={[47.2, -1.5]} zoom={7} zoomSnap={0.25} scrollWheelZoom={false} className="h-[320px] w-full rounded-md sm:h-[480px]">
          <TileLayer {...TUILES_OSM} />
          {eventsAffiches.map((ev, i) => {
            const radius = rayonCercle(ev.count, maxCount);
            const teinte = ev.tcn_count > 0 ? COULEURS_CARTE.avecTcn : COULEURS_CARTE.sansTcn;
            return (
              <CircleMarker
                key={`${ev.event_name}-${i}`}
                center={[ev.lat, ev.lon]}
                radius={radius}
                pathOptions={{
                  fillColor: teinte.remplissage,
                  color: teinte.trait,
                  weight: teinte.epaisseur,
                  dashArray: teinte.pointilles,
                  fillOpacity: 0.55,
                }}
              >
                <Popup>
                  <div className="min-w-[180px]">
                    <b>
                      <Link
                        href={`/courses/${ev.course_id}`}
                        className="underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--tcn-orange)]"
                      >
                        {ev.event_name}
                      </Link>
                    </b>
                    {ev.event_type && <div className="text-[var(--tcn-text-body)]">{eventTypeLabel(ev.event_type)}</div>}
                    {ev.event_date && <div className="text-xs">{formatMonth(ev.event_date.slice(0, 7))}</div>}
                    <div>
                      {motCompte(ev.count, "participant")}
                    </div>
                    {ev.tcn_count > 0 && (
                      <div className="font-semibold text-[var(--tcn-danger-text)]">
                        {motCompte(ev.tcn_count, "membre")} {CLUB_NAME_SHORT}
                      </div>
                    )}
                  </div>
                </Popup>
              </CircleMarker>
            );
          })}
          <FitBounds points={points} />
          <RecouvrementTuiles />
          <VerrouGlisse verrouillee={verrouillee} />
        </MapContainer>
      </div>
      <ListeEpreuves events={eventsAffiches} />
    </div>
  );
}

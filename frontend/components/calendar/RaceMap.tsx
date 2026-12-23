"use client";
import { useEffect, useMemo, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Popup, TileLayer, useMap } from "react-leaflet";
import { COULEURS_CARTE } from "@/components/map/carte";
import { pointeurGrossier, TUILES_OSM, VerrouGlisse, VoileVerrou } from "@/components/map/touch-lock";
import { statusLabel, type Race } from "@/lib/calendar/races";
import { formatDate } from "@/lib/utils/date";

function FitBounds({ points }: { points: [number, number][] }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], maxZoom: 9 });
  }, [points, map]);
  return null;
}

export function RaceMap({ races }: { races: Race[] }) {
  // Chargé avec `ssr: false` : `window` existe dès le premier rendu.
  const [locked, setLocked] = useState(pointeurGrossier);
  // Les coordonnées sont des centres de commune : un repère par point, pas par épreuve,
  // sinon les épreuves d'une même commune se cachent les unes les autres.
  const places = useMemo(() => {
    const byPoint = new Map<string, { point: [number, number]; races: Race[] }>();
    for (const race of races) {
      if (!race.coords) continue;
      const key = race.coords.join(",");
      const place = byPoint.get(key) ?? { point: race.coords, races: [] };
      place.races.push(race);
      byPoint.set(key, place);
    }
    return [...byPoint.entries()];
  }, [races]);
  const points = useMemo(() => places.map(([, place]) => place.point), [places]);
  const colors = COULEURS_CARTE.avecTcn;

  return (
    <div className="relative">
      {locked && <VoileVerrou onActiver={() => setLocked(false)} />}
      <MapContainer center={[47.3, -0.9]} zoom={8} scrollWheelZoom={false} className="h-[320px] w-full rounded-md sm:h-[480px]">
        <TileLayer {...TUILES_OSM} />
        {places.map(([key, place]) => (
          <CircleMarker
            key={key}
            center={place.point}
            radius={12}
            pathOptions={{ fillColor: colors.remplissage, color: colors.trait, weight: colors.epaisseur, fillOpacity: 0.55 }}
          >
            <Popup minWidth={240} maxHeight={220}>
              <ul className="space-y-2">
                {place.races.map((race) => (
                  <li key={race.id}>
                    <a href={race.pageUrl} target="_blank" rel="noopener noreferrer" className="font-bold underline">
                      {race.name}
                    </a>
                    <div>
                      {formatDate(race.date)}
                      {race.town && ` · ${race.town}`}
                    </div>
                    <div>{statusLabel(race)}</div>
                  </li>
                ))}
              </ul>
            </Popup>
          </CircleMarker>
        ))}
        <FitBounds points={points} />
        <VerrouGlisse verrouillee={locked} />
      </MapContainer>
    </div>
  );
}

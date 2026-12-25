"use client";
// Partagé par les deux cartes Leaflet (épreuves importées et calendrier).
import { useEffect } from "react";
import L from "leaflet";
import { useMap } from "react-leaflet";

export function FitBounds({ points }: { points: [number, number][] }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], maxZoom: 9 });
  }, [points, map]);
  return null;
}

/**
 * Au zoom fractionnaire, les tuiles mises à l'échelle laissent voir des joints : la classe les fait se
 * recouvrir (globals.css). Pas au zoom entier, où les étirer les rendrait floues.
 */
export function RecouvrementTuiles() {
  const map = useMap();
  useEffect(() => {
    const ajuster = () =>
      map.getContainer().classList.toggle("tcn-zoom-fractionnaire", !Number.isInteger(map.getZoom()));
    ajuster();
    map.on("zoomend", ajuster);
    return () => {
      map.off("zoomend", ajuster);
    };
  }, [map]);
  return null;
}

export const TUILES_OSM = {
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
  maxZoom: 13,
};

/**
 * Un doigt posé pour faire défiler la page glissait la carte à la place
 * (piège de défilement, WCAG 2.2 2.5.7) : `dragging` suit `deverrouillee` au
 * lieu de rester à sa valeur par défaut. Le pincement (`touchZoom`) exige déjà
 * deux doigts, donc n'entre jamais en conflit avec un défilement à un doigt —
 * seul le glisser-déposer à un doigt est le vrai piège.
 */
export function VerrouGlisse({ verrouillee }: { verrouillee: boolean }) {
  const map = useMap();
  useEffect(() => {
    if (verrouillee) map.dragging.disable();
    else map.dragging.enable();
  }, [verrouillee, map]);
  return null;
}

export function pointeurGrossier(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
}

/** Voile posé sur une carte verrouillée : un toucher l'active. */
export function VoileVerrou({ onActiver }: { onActiver: () => void }) {
  return (
    // Avant `MapContainer` dans le DOM (et non seulement au-dessus par
    // z-index) : tant que la carte est verrouillée, ses contrôles de zoom
    // internes à Leaflet ne doivent pas être le premier arrêt clavier —
    // leur anneau de focus se peindrait sous ce voile opaque, invisible.
    <button
      type="button"
      onClick={onActiver}
      className="absolute inset-0 z-[1000] flex items-center justify-center rounded-md text-center focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--tcn-orange)]"
      // `--tcn-overlay` (45 %) est calibré pour un scrim de modale, sous un
      // panneau opaque — ici le texte lui est posé dessus, directement sur
      // des tuiles parfois claires : il faut son propre contraste garanti,
      // d'où `--tcn-ink` à 85 % plutôt que le token de scrim.
      style={{ background: "rgba(28, 30, 34, 0.85)" }}
    >
      <span className="rounded-full border border-white/70 px-4 py-2 font-semibold text-white">
        Toucher pour activer la carte
      </span>
    </button>
  );
}

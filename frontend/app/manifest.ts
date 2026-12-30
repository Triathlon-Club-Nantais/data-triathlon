import type { MetadataRoute } from "next";
import { CLUB_NAME, CLUB_NAME_SHORT } from "@/lib/club";

// Un manifeste ne lit pas les variables CSS : `--tcn-orange` et `--tcn-paper` sont recopiés.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: CLUB_NAME,
    short_name: CLUB_NAME_SHORT,
    description: `Résultats de compétition des membres du ${CLUB_NAME}`,
    lang: "fr",
    start_url: "/",
    display: "standalone",
    theme_color: "#E9530E",
    background_color: "#f4f3f0",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
